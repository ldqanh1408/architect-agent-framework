"""11-State Declarative Run FSM Engine (KRN-004, E2E-21).

Reads dynamically from contracts/pipeline-fsm.yml; zero hardcoded state transitions in Python.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import time
from typing import Any, Iterator, Mapping

from filelock import FileLock, Timeout

from architect_framework.application import ports as app_ports
from architect_framework.application.fsm.blocked_resolution import validate_blocked_exit
from architect_framework.application.fsm.run_fsm_events import (
    ADVANCE_EVENT_PAYLOADS,
    is_interrupted_projection,
    resolve_event_target,
)
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.state_repair import (
    canonical_quarantined_path,
    corrupt_error,
    read_state_json,
)
from architect_framework.application.observability import new_trace_id, redact_log_text
from architect_framework.application.observability_store import run_trace_id_for
from architect_framework.application.run_identity import RunIndex, RunJournal, new_run_id
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError, TamperError


class RunFSM:
    """Finite State Machine governing the architecture run lifecycle.

    AAF-C1/A4: ``.aaf/pipeline-state.json`` is the canonical persisted run state
    (schema ``aaf-pipeline-state/v1`` with ``state``/``state_revision``/
    ``transition_log``). ``.aaf/run_fsm_state.json`` remains a read-only
    backward-compatible projection written by the same single writer (this class);
    no other component writes either file.
    """

    RECONCILIATION_STATE = "BLOCKED_NEEDS_RECONCILIATION"
    # C06 (MASTER_PLAN s1.4 #8 / L656): V14 persisted states map to at most the
    # nearest current state; the mapping is blocked-but-resumable and never rewrites
    # the user's state file. Unknown states still surface BLOCKED_NEEDS_RECONCILIATION.
    LEGACY_STATE_MAP: Mapping[str, str] = {
        "WAVE_BATCHES_IN_PROGRESS": "STAGE3_WAVE_AUTHORING",
        "WAITING_FOR_SUBAGENT_TASKS": "STAGE3_WAVE_AUTHORING",
        "HEALING": "STAGE4_VERIFICATION_AND_JEV",
        "HARVEST_CONTRACT_LOCKED": "STAGE1_HARVESTING",
        "INITIALIZED": "STAGE0_PROBING",
    }

    def __init__(self, contracts_dir: Path | str, workspace_root: Path | str) -> None:
        self.contracts_dir = Path(contracts_dir).resolve()
        self.workspace_root = Path(workspace_root).resolve()
        layout = layout_for(self.workspace_root)
        self.layout = layout
        self.state_file = layout.path("run_fsm_state")
        self.pipeline_state_file = layout.path("pipeline_state")
        self.reconciliation_required = False
        self.reconciliation_reason = ""
        # C06: explicit legacy-state mapping provenance (read-only; nothing is rewritten).
        self.legacy_state: str | None = None
        self.legacy_mapped_to: str | None = None
        self.legacy_resumable = False

        # Load contract dynamically
        fsm_path = self.contracts_dir / "pipeline-fsm.yml"
        if not fsm_path.exists():
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Missing FSM contract: {fsm_path}")

        try:
            fsm_doc = app_ports.get_yaml_parser().safe_load(fsm_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, app_ports.YamlParseError) as e:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Failed to load FSM contract: {e}") from e

        self.contract: Mapping[str, Any] = fsm_doc
        self.transition_log_limit = int(fsm_doc.get("transition_log_max_entries") or 100)
        self.allowed_states: set[str] = set(fsm_doc.get("states") or [])
        self.allowed_transitions: Mapping[str, list[str]] = dict(fsm_doc.get("allowed_transitions") or {})

        self.current_state = "UNINITIALIZED"
        self.state_version = 1
        self.run_id: str | None = None
        self.trace_id: str | None = None
        self._projection_stale = False
        self._load_persisted_state()

    def _set_reconciliation_required(self, reason: str) -> None:
        """Surface an unsupported/unknown persisted state instead of resetting it.

        C06: legacy or unknown states (e.g. WAVE_BATCHES_IN_PROGRESS, HEALING) must
        never be silently mapped to UNINITIALIZED. The run is blocked until a person
        reconciles the workspace; nothing is rewritten.
        """
        self.reconciliation_required = True
        self.reconciliation_reason = reason
        self.current_state = self.RECONCILIATION_STATE

    def _load_persisted_state(self) -> None:
        # AAF-C1/A4: pipeline-state.json is the canonical state file; the
        # run_fsm_state.json projection must still be readable and must agree with
        # it (corruption/inconsistency is blocked, never silently swallowed).
        projection = read_state_json(self.state_file, "run_state")
        data = read_state_json(self.pipeline_state_file, "run_state")
        if data is None:
            quarantined = canonical_quarantined_path(self.layout)
            if quarantined is not None:
                self._set_reconciliation_required(
                    f"canonical run state pipeline-state.json was quarantined at {quarantined} and cannot be rebuilt; run remains blocked"
                )
                return
            if projection is None:
                return
            st = str(projection.get("current_state", "UNINITIALIZED"))
            self.state_version = int(projection.get("state_version", 1))
            if st in self.allowed_states:
                self.current_state = st
            else:
                # A4/CB-04: a legacy projection is an explicit legacy input; unknown
                # states block for reconciliation (canonical pipeline-state mapping
                # is handled only for the canonical file below).
                self._set_reconciliation_required(
                    f"persisted state {st!r} is not one of the {len(self.allowed_states)} declared RunFSM states"
                )
            return
        st = str(data.get("state") or data.get("current_state") or "UNINITIALIZED")
        self.state_version = int(data.get("state_revision") or data.get("state_version") or 1)
        if isinstance(data.get("trace_id"), str) and data["trace_id"]:
            self.trace_id = str(data["trace_id"])
        if projection is not None:
            projected_state = str(projection.get("current_state", "UNINITIALIZED"))
            if projected_state != st:
                if not is_interrupted_projection(projection, data, self.state_version, self.pipeline_state_file.name):
                    raise TamperError(
                        "ERR-STATE-TAMPERED",
                        f"run_fsm_state.json projection ({projected_state!r}) disagrees with canonical "
                        f"pipeline-state.json ({st!r}); refusing to pick one silently",
                    )
                self._projection_stale = True
        if st in self.allowed_states:
            self.current_state = st
        elif st in self.LEGACY_STATE_MAP:
            # C06 legacy mapping: report the nearest current state as blocked-but-
            # resumable; the persisted document is NOT rewritten (no migration write
            # is performed on a workspace we did not create).
            mapped = self.LEGACY_STATE_MAP[st]
            self.legacy_state = st
            self.legacy_mapped_to = mapped
            self.legacy_resumable = True
            self.current_state = mapped
        else:
            self._set_reconciliation_required(
                f"persisted pipeline state {st!r} (schema {data.get('schema_version')!r}) is not a current "
                "RunFSM state; BLOCKED_NEEDS_RECONCILIATION until a person maps it"
            )

    def read_persisted_version(self) -> int | None:
        """Re-read the on-disk canonical state revision (CAS basis for concurrent writers)."""
        data = read_state_json(self.pipeline_state_file, "run_state")
        if data is not None:
            try:
                return int(data.get("state_revision") or data.get("state_version") or 1)
            except (ValueError, TypeError) as e:
                raise corrupt_error(self.pipeline_state_file, "run_state", str(e)) from e
        proj = read_state_json(self.state_file, "run_state")
        if proj is None:
            return None
        try:
            return int(proj.get("state_version", 1))
        except (ValueError, TypeError) as e:
            raise corrupt_error(self.state_file, "run_state", str(e)) from e

    _CAS_LOCK_WAIT_S = 5.0

    @contextmanager
    def _cas_lock(self) -> Iterator[None]:
        """Acquire an exclusive cross-process lock around CAS check and persist (S02.6).

        An OS lock (``filelock``): a holder is never broken however long it holds, and a holder that dies frees it at once.
        """
        from architect_framework.application.kernel.state_seal import lock_file_path

        lock = lock_file_path(self.layout, "fsm-cas.lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            held = FileLock(lock, timeout=self._CAS_LOCK_WAIT_S)
            held.acquire()
        except Timeout as e:
            raise PipelineError("ERR-RUN-BLOCKED", f"Timed out waiting for FSM CAS lock: {lock}") from e
        except OSError as e:
            raise PipelineError("ERR-RUN-BLOCKED", f"Failed taking FSM CAS lock {lock}: {e}") from e
        try:
            yield
        finally:
            held.release()

    def transition_to(
        self, next_state: str, reason: str = "", *, expected_version: int, actor: str = "runtime", fsm_event: str = "state_transition", **payload: Any
    ) -> str:
        if isinstance(expected_version, bool) or not isinstance(expected_version, int):
            raise PipelineError("ERR-CAS-MISMATCH", f"CAS mismatch: expected_version must be an int, got {expected_version!r}.")
        if next_state not in self.allowed_states:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Unknown target state: {next_state}")

        with self._cas_lock():
            # KRN-003/005, S02.1/S02.6: compare-and-swap under exclusive lock — a concurrent
            # writer bumping state_version between load and persist fails instead of lost-updating.
            on_disk = self.read_persisted_version()
            effective_version = 1 if on_disk is None else on_disk
            if effective_version != expected_version:
                raise PipelineError(
                    "ERR-CAS-MISMATCH",
                    f"CAS mismatch: expected state_version {expected_version}, on-disk {effective_version}.",
                )

            if next_state == self.current_state:
                return self.current_state  # Idempotent self-transition

            valid_next = self.allowed_transitions.get(self.current_state, [])
            if next_state not in valid_next:
                if self.current_state == "STOPPED_BY_USER":
                    raise PipelineError(
                        "ERR-STAGE-PRECONDITION-FAILED",
                        f"Invalid FSM transition: cannot move while in STOPPED_BY_USER to {next_state}. Must resume first. Allowed: {valid_next}",
                    )
                if self.current_state == "STAGE2_TREE_PROPOSED" and next_state == "STAGE3_WAVE_AUTHORING":
                    raise SecurityError(
                        "ERR-TREE-NOT-APPROVED",
                        "Invalid FSM transition: cannot skip STAGE2_AWAITING_TREE_APPROVAL to STAGE3_WAVE_AUTHORING without explicit tree approval.",
                    )
                raise PipelineError(
                    "ERR-STAGE-PRECONDITION-FAILED",
                    f"Invalid FSM transition: cannot move from {self.current_state} to {next_state}. Allowed: {valid_next}",
                )
            validate_blocked_exit(self.current_state, next_state, fsm_event=fsm_event, reason=reason, payload=payload)

            prev_state = self.current_state
            self.current_state = next_state
            self.state_version += 1
            self._persist(prev_state, reason, actor=actor, fsm_event=fsm_event, payload=payload)
            return self.current_state

    def _resolve_event_target(self, event: str, reason: str, payload: dict[str, Any]) -> str:
        return resolve_event_target(
            self.current_state,
            self.contract,
            self.allowed_transitions,
            self.layout,
            self._pipeline_transition_log,
            event,
            reason,
            payload,
        )

    def apply_event(
        self, event: str, reason: str = "", *, expected_version: int, actor: str = "runtime", target_state: str | None = None, **payload: Any
    ) -> str:
        """Apply a named S02.4 FSM event, enforcing source/target states and logging run_id, state_version, actor."""
        allowed_fields = ADVANCE_EVENT_PAYLOADS.get(event)
        if allowed_fields is None:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Unknown FSM event: {event!r}")
        filtered = {k: v for k, v in payload.items() if k in allowed_fields and v is not None}
        target = self._resolve_event_target(event, reason, filtered)
        if target_state is not None and target_state != target:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Event {event!r} cannot target {target_state!r} (expected {target!r})")
        if event == "DEFERRED":
            if isinstance(expected_version, bool) or not isinstance(expected_version, int):
                raise PipelineError("ERR-CAS-MISMATCH", f"CAS mismatch: expected_version must be an int, got {expected_version!r}.")
            with self._cas_lock():
                on_disk = self.read_persisted_version()
                effective_version = 1 if on_disk is None else on_disk
                if effective_version != expected_version:
                    raise PipelineError("ERR-CAS-MISMATCH", f"CAS mismatch: expected state_version {expected_version}, on-disk {effective_version}.")
                self._append_journal_event(self.current_state, self.current_state, self.state_version, reason, actor=actor, fsm_event=event, payload=filtered)
                return self.current_state
        return self.transition_to(target, reason, expected_version=expected_version, actor=actor, fsm_event=event, **filtered)

    def active_state_version(self, request_version: int) -> int:
        """Return ``request_version`` when only stop/block-and-resume moves separate it from the current awaiting state."""
        if request_version == self.state_version:
            return self.state_version
        if request_version > self.state_version or self.current_state in ("STOPPED_BY_USER", "BLOCKED_NEEDS_HUMAN"):
            return self.state_version
        entries = [e for e in self._pipeline_transition_log() if int(e.get("revision") or 0) > request_version]
        if [int(e.get("revision") or 0) for e in entries] != list(range(request_version + 1, self.state_version + 1)):
            return self.state_version
        allowed = {self.current_state, "STOPPED_BY_USER", "BLOCKED_NEEDS_HUMAN"}
        if entries[-1].get("to") == self.current_state and all(
            e.get("from") in allowed and e.get("to") in allowed for e in entries
        ):
            return request_version
        return self.state_version

    def ensure_run_id(self) -> str:
        """The identifier of this run: read from the state file, or made the first time it is needed."""
        if self.run_id is None:
            self.run_id = self._persisted_run_id() or new_run_id()
        return self.run_id

    def ensure_trace_id(self) -> str:
        """The trace identifier of this run: read from state/index/events, or minted once per run (S12.1 #13)."""
        if self.trace_id is None:
            self.trace_id = run_trace_id_for(self.workspace_root, self._persisted_run_id() or self.run_id, layout=self.layout) or new_trace_id()
        return self.trace_id

    def _persisted_run_id(self) -> str | None:
        try:
            data = json.loads(self.pipeline_state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        run_id = data.get("run_id") if isinstance(data, dict) else None
        return str(run_id) if run_id else None

    def _append_journal_event(
        self,
        prev_state: str,
        next_state: str,
        state_version: int,
        reason: str,
        *,
        actor: str = "runtime",
        fsm_event: str = "state_transition",
        payload: Mapping[str, Any] | None = None,
    ) -> None:
        reserved = {"schema_version", "event", "run_id", "timestamp", "from", "to", "revision", "state_version", "actor", "fsm_event", "reason"}
        extra = {k: v for k, v in (payload or {}).items() if v is not None and k not in reserved}
        RunJournal.for_layout(self.layout).append_state_transition_once(
            self.ensure_run_id(),
            prev_state=prev_state,
            next_state=next_state,
            state_version=state_version,
            reason=reason,
            actor=actor,
            fsm_event=fsm_event,
            trace_id=self.ensure_trace_id(),
            extra=extra,
        )

    def _persist(
        self,
        prev_state: str,
        reason: str,
        *,
        actor: str = "runtime",
        fsm_event: str = "state_transition",
        payload: Mapping[str, Any] | None = None,
    ) -> None:
        now = time.time()
        trace_id = self.ensure_trace_id()
        # Canonical pipeline-state.json is persisted first so a crash never records an
        # unpersisted state_transition event or leaves run_fsm_state ahead of canonical state.
        self._persist_pipeline_state(prev_state, reason, now=now, actor=actor, fsm_event=fsm_event)
        doc = {
            "current_state": self.current_state,
            "previous_state": prev_state,
            "state_version": self.state_version,
            "reason": reason,
            "timestamp": now,
            "projection_of": self.pipeline_state_file.name,
        }
        atomic_write(self.state_file, json.dumps(doc, indent=2))
        self._projection_stale = False
        RunIndex.for_workspace(self.workspace_root).upsert(self.ensure_run_id(), self.current_state, trace_id=trace_id)
        self._append_journal_event(
            prev_state, self.current_state, self.state_version, reason, actor=actor, fsm_event=fsm_event, payload=payload
        )

    def _persist_pipeline_state(
        self, prev_state: str, reason: str, *, now: float | None = None, actor: str = "runtime", fsm_event: str = "state_transition"
    ) -> None:
        ts = time.time() if now is None else now
        clean_reason = redact_log_text(reason)
        transition_log = self._pipeline_transition_log()
        entry: dict[str, Any] = {"from": prev_state, "to": self.current_state, "revision": self.state_version, "reason": clean_reason, "timestamp": ts}
        if fsm_event != "state_transition":
            entry["fsm_event"] = fsm_event
        if actor != "runtime":
            entry["actor"] = actor
        transition_log.append(entry)
        doc = {
            "schema_version": "aaf-pipeline-state/v1",
            "authority": "RunFSM",
            "run_id": self.ensure_run_id(),
            "trace_id": self.ensure_trace_id(),
            "state": self.current_state,
            "current_state": self.current_state,
            "previous_state": prev_state,
            "state_revision": self.state_version,
            "updated_at": ts,
            "last_reason": clean_reason,
            "transition_log": transition_log[-self.transition_log_limit :],
        }
        atomic_write(self.pipeline_state_file, json.dumps(doc, indent=2))

    def reconcile_persisted(self) -> None:
        """Complete projection, run_index, and event journal writes left unfinished by a mid-_persist crash."""
        if not self.pipeline_state_file.is_file() or self.current_state == self.RECONCILIATION_STATE:
            return
        if self._projection_stale or not self.state_file.is_file():
            rebuild_run_fsm_state(self.workspace_root)
            self._projection_stale = False
        run_id = self.ensure_run_id()
        trace_id = self.ensure_trace_id()
        idx = RunIndex.for_layout(self.layout)
        entry = idx.entry(run_id)
        if entry is None or entry.get("state") != self.current_state or not entry.get("trace_id"):
            idx.upsert(run_id, self.current_state, trace_id=trace_id)
        journal = RunJournal.for_layout(self.layout)
        for row in self._pipeline_transition_log():
            rev = int(row.get("revision") or 0)
            if rev >= 2 and row.get("from") and row.get("to"):
                journal.append_state_transition_once(
                    run_id,
                    prev_state=str(row["from"]),
                    next_state=str(row["to"]),
                    state_version=rev,
                    reason=str(row.get("reason") or ""),
                    actor=str(row.get("actor") or "runtime"),
                    fsm_event=str(row.get("fsm_event") or "state_transition"),
                    trace_id=trace_id,
                )

    def _pipeline_transition_log(self) -> list[dict[str, Any]]:
        if not self.pipeline_state_file.exists():
            return []
        try:
            data = json.loads(self.pipeline_state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, dict):
            return []
        log = data.get("transition_log")
        if not isinstance(log, list):
            log = data.get("history")
        return [entry for entry in log if isinstance(entry, dict)] if isinstance(log, list) else []

    def ensure_persisted(self, reason: str = "workspace bootstrap") -> None:
        """Persist the initial UNINITIALIZED state once (idempotent, no transition)."""
        if self.state_file.exists() or self.pipeline_state_file.exists():
            return
        self._persist("UNINITIALIZED", reason)


def rebuild_run_fsm_state(workspace_root: Path | str) -> dict[str, Any] | None:
    """Rebuild ``run_fsm_state.json`` from canonical ``pipeline-state.json`` (S02.1 single writer)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    pipeline_path = layout.path("pipeline_state")
    data = read_state_json(pipeline_path, "run_state")
    if data is None:
        return None
    rev = data.get("state_revision")
    if rev is None:
        rev = data.get("state_version")
    reason = data.get("last_reason") if data.get("last_reason") is not None else data.get("reason")
    doc = {
        "current_state": str(data.get("state") or data.get("current_state") or "UNINITIALIZED"),
        "previous_state": str(data.get("previous_state") or "UNINITIALIZED"),
        "state_version": int(rev if rev is not None else 1),
        "reason": str(reason or ""),
        "timestamp": data.get("updated_at"),
        "projection_of": pipeline_path.name,
    }
    atomic_write(layout.path("run_fsm_state"), json.dumps(doc, indent=2))
    return doc


__all__ = ["ADVANCE_EVENT_PAYLOADS", "RunFSM", "rebuild_run_fsm_state"]
