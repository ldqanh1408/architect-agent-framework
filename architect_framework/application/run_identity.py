"""A run has its own identity, an index lists the runs of a workspace, and one journal records what each run did.

Decision D-26, task M12-05. The identifier is made once, when the run starts, and is written into the canonical state
file; nothing in the code names a run. The index (``runs/index.json``, schema ``run_index``) and the journal
(``events.jsonl``, schema ``journal_event``) live under the layout keys ``run_index`` and ``events``.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.atomic_commit import atomic_write, write_error
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.observability import (
    new_trace_id,
    redact_log_text,
    redact_value,
    resolve_catalog_code,
)
from architect_framework.application.observability_store import run_trace_id_for
from architect_framework.application.workspace_handshake import (
    EVENT_VERSION,
    HANDSHAKE_ERROR_CODE,
    HANDSHAKE_VERSION,
    INDEX_VERSION,
    bind_handshake,
    goal_digest_for,
    handshake_for,
    plugin_root_for,
    run_profile_state,
    schema_versions_for,
    verify_handshake,
)
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.utils.credential_patterns import (
    FORBIDDEN_CONTENT_PATTERNS,
    PRIVATE_KEY_BLOCK,
)

_REDACTION_MARKER = "[credential removed by the secret scanner]"
_SECRET_FIELD_KEY_RE = re.compile(
    r"^(?:api[_-]?key|jev_api_key|decision_api_key|access_token|refresh_token|client_secret|auth_token|bearer_token|secret_key|private_key)$",
    re.IGNORECASE,
)
_SECRET_FIELD_VALUE_RE = re.compile(r"^[A-Za-z0-9._+/=-]{20,}$")
Clock = Callable[[], float]


def _redact_string(text: str, marker: str) -> str:
    try:
        return app_ports.get_scanner().redact_text(text, marker)
    except RuntimeError:
        cleaned = PRIVATE_KEY_BLOCK.sub(marker, text)
        for _, pattern in FORBIDDEN_CONTENT_PATTERNS:
            cleaned = pattern.sub(marker, cleaned)
        return cleaned


def redact_mapping(value: Any, marker: str = _REDACTION_MARKER) -> Any:
    """Recursively redact secrets and tokens inside JSON-compatible journal/telemetry values (S12.1 #3)."""
    if isinstance(value, str):
        return _redact_string(value, marker)
    if isinstance(value, Mapping):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            rk = _redact_string(k, marker) if isinstance(k, str) else k
            if (
                isinstance(k, str)
                and _SECRET_FIELD_KEY_RE.fullmatch(k.strip())
                and isinstance(v, str)
                and _SECRET_FIELD_VALUE_RE.fullmatch(v.strip())
            ):
                out[rk] = marker
            else:
                out[rk] = redact_mapping(v, marker)
        return out
    if isinstance(value, list):
        return [redact_mapping(item, marker) for item in value]
    if isinstance(value, tuple):
        return [redact_mapping(item, marker) for item in value]
    return value


def new_run_id(now: float | None = None, token: str | None = None) -> str:
    """``run-<UTC time>-<8 hex>``: sorts by start time and cannot repeat on the same second."""
    stamp = datetime.fromtimestamp(time.time() if now is None else now, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run-{stamp}-{token or secrets.token_hex(4)}"


class RunIndex:
    """The list of runs of a workspace, newest last. One writer at a time; each write replaces the file atomically."""

    def __init__(self, path: Path, clock: Clock = time.time) -> None:
        self.path = path
        self._clock = clock

    @classmethod
    def for_layout(cls, layout: WorkspaceLayout, clock: Clock = time.time) -> RunIndex:
        return RunIndex(layout.path("run_index"), clock=clock)

    @classmethod
    def for_workspace(cls, workspace_root: Path | str, clock: Clock = time.time) -> RunIndex:
        return cls.for_layout(layout_for(workspace_root), clock=clock)

    def runs(self) -> list[dict[str, Any]]:
        doc = read_state_json(self.path, "run_index")
        if doc is None:
            return []
        runs = doc.get("runs")
        return [dict(r) for r in runs if isinstance(r, dict)] if isinstance(runs, list) else []

    def entry(self, run_id: str) -> dict[str, Any] | None:
        return next((r for r in self.runs() if r.get("run_id") == run_id), None)

    def upsert(
        self,
        run_id: str,
        state: str,
        *,
        ended_at: float | None = None,
        receipt_id: str | None = None,
        catalog_digest: str | None = None,
        handshake: Mapping[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        """Add the run when it is new (``started_at`` is now) or update its state, end time, receipt, catalog, handshake, and trace_id."""
        runs = self.runs()
        entry = next((r for r in runs if r.get("run_id") == run_id), None)
        if entry is None:
            entry = {
                "run_id": run_id,
                "started_at": self._clock(),
                "ended_at": None,
                "state": state,
                "receipt_id": None,
                "trace_id": trace_id or new_trace_id(),
            }
            runs.append(entry)
        entry["state"] = state
        if trace_id is not None:
            entry["trace_id"] = trace_id
        elif not entry.get("trace_id"):
            entry["trace_id"] = new_trace_id()
        if ended_at is not None:
            entry["ended_at"] = ended_at
        if receipt_id is not None:
            entry["receipt_id"] = receipt_id
        if catalog_digest is not None:
            entry["catalog_digest"] = catalog_digest
        if handshake is not None:
            entry["handshake"] = dict(handshake)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps({"schema_version": INDEX_VERSION, "runs": runs}, indent=2))
        return dict(entry)


class RunJournal:
    """Append-only events of the run, one JSON object per line."""

    def __init__(self, path: Path, clock: Clock = time.time, *, layout: WorkspaceLayout | None = None) -> None:
        self.path = path
        self._clock = clock
        self._layout = layout
        self._run_traces: dict[str, str] = {}

    @classmethod
    def for_layout(cls, layout: WorkspaceLayout, clock: Clock = time.time) -> RunJournal:
        return RunJournal(layout.path("events"), clock=clock, layout=layout)

    @classmethod
    def for_workspace(cls, workspace_root: Path | str, clock: Clock = time.time) -> RunJournal:
        return cls.for_layout(layout_for(workspace_root), clock=clock)

    def _resolve_trace_id(self, run_id: str | None = None) -> str:
        key = run_id or ""
        if key in self._run_traces:
            return self._run_traces[key]
        if self._layout is not None:
            found = run_trace_id_for(self._layout.workspace_root, run_id, layout=self._layout)
            if found:
                self._run_traces[key] = found
                return found
        for row in self._read_events():
            if run_id is not None and row.get("run_id") != run_id:
                continue
            if row.get("event") in ("job_dispatched", "job_completed") and isinstance(row.get("run_trace_id"), str) and row["run_trace_id"]:
                self._run_traces[key] = str(row["run_trace_id"])
                return self._run_traces[key]
            tid = row.get("trace_id")
            if row.get("event") not in ("job_dispatched", "job_completed") and isinstance(tid, str) and tid:
                self._run_traces[key] = tid
                return tid
        minted = new_trace_id()
        self._run_traces[key] = minted
        return minted

    def append(self, event: str, run_id: str | None = None, **fields: Any) -> dict[str, Any]:
        clean_fields = redact_value(dict(fields))
        schema_version = clean_fields.get("schema_version") or EVENT_VERSION
        trace_id = str(clean_fields.pop("trace_id", "") or "").strip() or self._resolve_trace_id(run_id)
        if (
            event == "error"
            or clean_fields.get("action") == "error"
            or clean_fields.get("outcome") == "BLOCKED"
            or clean_fields.get("fsm_event") == "BLOCKED"
            or clean_fields.get("to") in ("BLOCKED_NEEDS_HUMAN", "BLOCKED_NEEDS_RECONCILIATION")
            or clean_fields.get("status") in ("BLOCKED", "ERROR", "FAILED")
        ):
            clean_fields["code"] = resolve_catalog_code(clean_fields.get("code"), default="ERR-STAGE-EVIDENCE-BLOCKED")
        record: dict[str, Any] = {
            "schema_version": schema_version,
            "event": event,
            "timestamp": self._clock(),
            "trace_id": trace_id,
            **clean_fields,
        }
        if run_id or schema_version == EVENT_VERSION:
            record["run_id"] = run_id or ""
        safe_record = redact_mapping(record)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(safe_record, ensure_ascii=False) + "\n")
                handle.flush()
        except OSError as exc:
            raise write_error(exc, self.path) from exc
        return dict(safe_record)

    def _read_events(self) -> list[dict[str, Any]]:
        if self.path.is_symlink() or getattr(self.path, "is_junction", lambda: False)():
            raise corrupt_error(self.path, "events", "symlink or junction is not allowed")
        if not self.path.exists():
            return []
        if not self.path.is_file():
            raise corrupt_error(self.path, "events", "not a regular file")
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            raise corrupt_error(self.path, "events", str(exc)) from exc
        rows: list[dict[str, Any]] = []
        for raw in lines:
            if not raw.strip():
                continue
            try:
                item = json.loads(raw)
            except ValueError as exc:
                raise corrupt_error(self.path, "events", str(exc)) from exc
            if not isinstance(item, dict):
                raise corrupt_error(self.path, "events", "event line is not a JSON object")
            rows.append(item)
        return rows

    def has_event(self, run_id: str, event: str, **match: Any) -> bool:
        """Return True if an event matching ``run_id``, ``event``, and ``match`` fields is already recorded."""
        for row in self._read_events():
            if row.get("run_id") != run_id or row.get("event") != event:
                continue
            if all(row.get(k) == v for k, v in match.items()):
                return True
        return False

    def append_state_transition_once(
        self,
        run_id: str,
        *,
        prev_state: str,
        next_state: str,
        state_version: int,
        reason: str,
        actor: str = "runtime",
        fsm_event: str = "state_transition",
        trace_id: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append ``state_transition`` unless this ``(run_id, revision)`` transition is already journaled."""
        if fsm_event != "DEFERRED":
            for row in self._read_events():
                if row.get("run_id") == run_id and row.get("event") == "state_transition":
                    rev = row.get("revision") if row.get("revision") is not None else row.get("state_version")
                    if rev == state_version:
                        return row
        payload: dict[str, Any] = {
            "from": prev_state,
            "to": next_state,
            "revision": state_version,
            "state_version": state_version,
            "actor": actor,
            "fsm_event": fsm_event,
            "reason": redact_log_text(reason),
            **(dict(extra) if extra else {}),
        }
        if trace_id:
            payload["trace_id"] = trace_id
        return self.append("state_transition", run_id, schema_version="aaf-run-event/v1", **payload)

    def record_error(
        self,
        run_id: str | None,
        *,
        code: str,
        reason: str,
        stage: str | None = None,
        job_id: str | None = None,
        trace_id: str | None = None,
        source: str | None = None,
        status: str = "ERROR",
    ) -> dict[str, Any]:
        """Append a schema-valid redacted error event with catalog code and trace_id."""
        fields: dict[str, Any] = {
            "action": "error",
            "status": status,
            "code": resolve_catalog_code(code),
            "reason": redact_log_text(reason),
        }
        if trace_id:
            fields["trace_id"] = trace_id
        if stage:
            fields["stage"] = stage
        if job_id:
            fields["job_id"] = job_id
        if source:
            fields["source"] = source
        return self.append("control", run_id, **fields)

    def stage_execution_state(self, run_id: str, stage: str, fsm_state: str) -> dict[str, Any]:
        """Inspect journaled stage events since the latest ``state_transition`` for crash recovery."""
        events = [row for row in self._read_events() if row.get("run_id") == run_id]
        start_idx = 0
        for idx, row in enumerate(events):
            if row.get("event") == "state_transition":
                start_idx = idx + 1
        open_started: dict[str, Any] | None = None
        completed_ended: dict[str, Any] | None = None
        awaiting_ended: dict[str, Any] | None = None
        progress_after_awaiting = False
        for row in events[start_idx:]:
            ev = row.get("event")
            if ev == "stage_started" and row.get("stage") == stage:
                open_started = row
            elif ev == "stage_ended" and row.get("stage") == stage:
                open_started = None
                if row.get("fsm_state") == fsm_state:
                    if row.get("outcome") == "AWAITING":
                        awaiting_ended = row
                        progress_after_awaiting = False
                    elif row.get("advance_allowed"):
                        completed_ended = row
            elif ev in ("revision", "source_change") and awaiting_ended is not None:
                progress_after_awaiting = True
        return {
            "open_started": open_started,
            "completed_ended": completed_ended,
            "awaiting_recorded": awaiting_ended is not None and not progress_after_awaiting,
        }


def duration_ms(started: float, ended: float) -> int:
    return max(0, int(round((ended - started) * 1000)))


__all__ = [
    "EVENT_VERSION",
    "HANDSHAKE_ERROR_CODE",
    "HANDSHAKE_VERSION",
    "INDEX_VERSION",
    "RunIndex",
    "RunJournal",
    "bind_handshake",
    "duration_ms",
    "goal_digest_for",
    "handshake_for",
    "new_run_id",
    "plugin_root_for",
    "redact_mapping",
    "run_profile_state",
    "schema_versions_for",
    "verify_handshake",
]
