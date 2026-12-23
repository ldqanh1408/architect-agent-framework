"""Structured interaction requests: raise, store, validate and record an answer (SPEC_06 S06.1-S06.4, DF-05).

The runtime raises a request when the run needs the person; the model shows it in the harness chat and relays the person's choice
through `architect_ask_user` (or the CLI). This service owns the one validation order, so the two bindings cannot differ:

    request exists -> not answered differently -> OPEN and not expired -> subject still current -> options belong to the request
    -> text only where the request takes it

The first failing check stops and names its code. Requests and answers are append-only JSON lines under the layout keys
`interaction_requests` and `interaction_answers`; what is open, answered, expired or superseded is derived from them, never edited.
The expiry default is a constant of this module (D-29), not a contract value.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from architect_framework.application.interaction_helpers import extract_plan_rejections, resolve_question_id, resolve_subject_kind, stable_question_id
from architect_framework.application.kernel.atomic_commit import write_error
from architect_framework.application.kernel.state_repair import corrupt_error
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.domain.models import interaction as model

DEFAULT_TTL = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def digest_of(value: Any) -> str:
    """sha256 over the canonical JSON of `value`: the subject digest of a question or decision (a plan uses its own digest)."""
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


APPROVE_TREE = "approve_tree"
CLARIFY = "clarify"
_PROMPT_MAX = 400
_DETAIL_MAX = 600


def spec_for_question(
    question: Mapping[str, Any] | None, *, plan_digest: str | None = None, run_id: str | None = None
) -> dict[str, Any]:
    """Turn a stage's question mapping into a typed interaction request spec (SPEC_06 S06.3)."""
    raw = dict(question or {})
    raw_type = raw.get("type")
    fallback_id = str(raw.get("id") or raw_type or CLARIFY)
    prompt = str(raw.get("prompt") or raw.get("prompt_intent") or raw.get("question") or "").strip() or f"Answer {fallback_id}."
    intent = prompt[:_PROMPT_MAX]
    if fallback_id == APPROVE_TREE or raw_type == "APPROVAL":
        sk = resolve_subject_kind(raw, "plan")
        qid = resolve_question_id(raw, sk, intent, run_id=run_id)
        return {"type": "APPROVAL", "question_id": qid, "prompt_intent": intent, "subject_kind": sk, "subject_digest": plan_digest or digest_of(raw), "options": model.approval_options()}
    if raw_type == "INFORMATION":
        sk = resolve_subject_kind(raw, "info")
        qid = resolve_question_id(raw, sk, intent, run_id=run_id)
        return {"type": "INFORMATION", "question_id": qid, "prompt_intent": intent, "subject_kind": sk, "subject_digest": digest_of(raw), "options": model.information_options(), "select_many": False, "allow_text": False}
    options = []
    for item in raw.get("options") or []:
        if not isinstance(item, Mapping):
            continue
        option_id = str(item.get("option_id") or item.get("key") or item.get("id") or "")
        if not option_id:
            continue
        detail = str(item.get("detail") or "") or ", ".join(str(sig) for sig in item.get("matched_signals") or ())
        options.append(model.option(option_id, str(item.get("label") or option_id)[:120], detail[:_DETAIL_MAX]))
    if raw_type == "SELECTION" or (options and raw_type != "CLARIFICATION"):
        sk = resolve_subject_kind(raw, "decision")
        qid = resolve_question_id(raw, sk, intent, run_id=run_id)
        return {"type": "SELECTION", "question_id": qid, "prompt_intent": intent, "subject_kind": sk, "subject_digest": digest_of(raw), "options": options, "select_many": bool(raw.get("select_many", False)), "allow_text": False}
    sk = resolve_subject_kind(raw, "question")
    qid = resolve_question_id(raw, sk, intent, run_id=run_id)
    return {"type": "CLARIFICATION", "question_id": qid, "prompt_intent": intent, "subject_kind": sk, "subject_digest": digest_of(raw), "options": options, "select_many": False, "allow_text": not bool(options)}


class InteractionService:
    def __init__(
        self,
        workspace_root: Path | str,
        *,
        clock: Callable[[], datetime] = _now,
        ttl: timedelta = DEFAULT_TTL,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        layout = layout_for(self.workspace_root)
        self.requests_path = layout.path("interaction_requests")
        self.answers_path = layout.path("interaction_answers")
        self.preview_path = layout.path("tree_preview")
        self.facts_path = layout.path("source_facts")
        self.clock = clock
        self.ttl = ttl

    # ------------------------------------------------------------------ storage
    @staticmethod
    def _read(path: Path) -> list[dict[str, Any]]:
        if not path.is_file():
            return []
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise corrupt_error(path, "interaction", str(exc)) from exc
        rows: list[dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
        return rows

    @staticmethod
    def _append(path: Path, row: Mapping[str, Any]) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        except OSError as exc:
            raise write_error(exc, path) from exc

    def _views(self) -> dict[str, dict[str, Any]]:
        """request_id -> the request with its derived status (the file is never edited)."""
        views: dict[str, dict[str, Any]] = {}
        for row in self._read(self.requests_path):
            if row.get("schema_version") == model.STATUS_VERSION:
                target = views.get(str(row.get("request_id")))
                if target is not None and target["status"] == "OPEN":
                    target["status"] = str(row.get("status"))
            elif row.get("schema_version") == model.REQUEST_VERSION:
                views[str(row["request_id"])] = dict(row)
        answered = {str(a.get("request_id")) for a in self._read(self.answers_path)}
        now = self.clock()
        for request_id, view in views.items():
            if request_id in answered:
                view["status"] = "ANSWERED"
            elif view["status"] == "OPEN" and datetime.fromisoformat(str(view["expires_at"])) <= now:
                view["status"] = "EXPIRED"
        return views

    # ------------------------------------------------------------------ reading
    def get(self, request_id: str) -> dict[str, Any] | None:
        view = self._views().get(request_id)
        return dict(view) if view is not None else None

    def open_requests(self) -> list[dict[str, Any]]:
        return [dict(v) for v in self._views().values() if v["status"] == "OPEN"]

    def answer_of(self, request_id: str) -> dict[str, Any] | None:
        """The first answer recorded for the request: it stands."""
        for row in self._read(self.answers_path):
            if row.get("request_id") == request_id:
                return row
        return None

    # ------------------------------------------------------------------ raising
    def raise_request(
        self,
        *,
        run_id: str,
        workspace_id: str,
        state_version: int,
        subject_digest: str,
        type: str,
        question_id: str,
        prompt_intent: str,
        subject_kind: str,
        options: Sequence[Mapping[str, str]],
        select_many: bool = False,
        allow_text: bool = False,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Open a request, or return the open one that already asks this question about this subject in this state.

        A step that only repeats a question must not pile up requests: the same question, subject and state version is one request.
        An open request for the same question that is bound to another subject or state version is superseded.
        """
        views = self._views()
        superseded: list[str] = []
        for view in views.values():
            if view["status"] != "OPEN" or view["run_id"] != run_id or view["question_id"] != question_id:
                continue
            if view["subject_digest"] == subject_digest and view["state_version"] == state_version:
                return dict(view)
            superseded.append(view["request_id"])
        now = self.clock()
        number = len([v for v in views.values() if v["run_id"] == run_id]) + 1
        request_id = f"req-{run_id}-{number}"
        request = {
            "schema_version": model.REQUEST_VERSION,
            "request_id": request_id,
            "type": type,
            "question_id": question_id,
            "prompt_intent": prompt_intent,
            "options": [dict(o) for o in options],
            "select_many": select_many,
            "allow_text": allow_text,
            "subject_kind": subject_kind,
            "subject_digest": subject_digest,
            "workspace_id": workspace_id,
            "run_id": run_id,
            "state_version": int(state_version),
            "created_at": _iso(now),
            "expires_at": _iso(now + self.ttl),
            "idempotency_key": idempotency_key or f"{request_id}:{subject_digest[:12]}",
            "status": "OPEN",
        }
        for old in superseded:
            self._append(
                self.requests_path,
                {"schema_version": model.STATUS_VERSION, "request_id": old, "status": "SUPERSEDED", "at": _iso(now)},
            )
        self._append(self.requests_path, request)
        return request

    def expire_stale_approvals(self, current_digest: str) -> list[str]:
        """Expire open APPROVAL requests whose subject_digest no longer matches `current_digest` (SPEC_03 S03.2, S06.4)."""
        if not current_digest or not self.requests_path.is_file():
            return []
        now = _iso(self.clock())
        expired: list[str] = []
        for view in self._views().values():
            if view["status"] == "OPEN" and view.get("type") == "APPROVAL" and view.get("subject_digest") != current_digest:
                self._append(
                    self.requests_path,
                    {"schema_version": model.STATUS_VERSION, "request_id": view["request_id"], "status": "EXPIRED", "reason": "plan_digest_changed", "at": now},
                )
                expired.append(str(view["request_id"]))
        return expired

    def current_plan_digest(self) -> str | None:
        """The digest of the plan preview the person would approve now, or None when there is no preview."""
        try:
            data = json.loads(self.preview_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        digest = data.get("digest") if isinstance(data, dict) else None
        return str(digest) if digest else None

    def raise_for_question(
        self,
        question: Mapping[str, Any] | None,
        *,
        run_id: str,
        workspace_id: str,
        state_version: int,
        plan_digest: str | None = None,
    ) -> dict[str, Any]:
        """Open the request a stage's question stands for (see `spec_for_question`)."""
        spec = spec_for_question(question, plan_digest=plan_digest or self.current_plan_digest(), run_id=run_id)
        return self.raise_request(run_id=run_id, workspace_id=workspace_id, state_version=state_version, **spec)

    def raise_frame_interactions(
        self,
        leaves: Iterable[Mapping[str, Any]],
        *,
        selected_leaves: Iterable[str] | Iterable[Mapping[str, Any]],
        facts: Any = None,
        run_id: str,
        workspace_id: str,
        state_version: int,
    ) -> list[dict[str, Any]]:
        """Raise declared interactions for selected leaves when condition `when` holds (SPEC_10 S10.10, SPEC_06 S06.3)."""
        from architect_framework.domain.conditions import evaluate_condition

        selected_set: set[str] = {
            str(item[k]) for item in selected_leaves if isinstance(item, Mapping) for k in ("skill_id", "id", "key") if item.get(k)
        } | {item for item in selected_leaves if isinstance(item, str)}

        for s in selected_set:
            matching_by_id = [l for l in leaves if str(l.get("skill_id") or l.get("id") or "") == s]
            if len(matching_by_id) > 1:
                keys = sorted(str(l.get("key") or "") for l in matching_by_id)
                raise SchemaError("ERR-FRAME-INVALID", f"the leaf name {s!r} appears multiple times ({', '.join(keys)}); ambiguous lookup")

        raised: list[dict[str, Any]] = []
        for leaf in leaves:
            leaf_id = str(leaf.get("skill_id") or leaf.get("id") or "")
            leaf_key = str(leaf.get("key") or "")
            if not ((bool(leaf_id) and leaf_id in selected_set) or (bool(leaf_key) and leaf_key in selected_set)):
                continue

            contract = leaf.get("contract") if isinstance(leaf.get("contract"), Mapping) else leaf
            interactions = list(contract.get("interactions") or leaf.get("interactions") or [])
            for interaction in interactions:
                if not isinstance(interaction, Mapping):
                    continue
                itype = interaction.get("type")
                if itype == "APPROVAL":
                    raise SchemaError("ERR-FRAME-INVALID", f"frame interaction cannot declare APPROVAL ({leaf_id})")
                when = interaction.get("when")
                if when is not None and not evaluate_condition(str(when), facts):
                    continue
                spec = spec_for_question(interaction, run_id=run_id)
                req = self.raise_request(
                    run_id=run_id,
                    workspace_id=workspace_id,
                    state_version=state_version,
                    **spec,
                )
                raised.append(req)
        return raised

    # ------------------------------------------------------------------ answering
    def answer(
        self,
        request_id: str,
        *,
        option_ids: Sequence[str] = (),
        text: str | None = None,
        idempotency_key: str = "",
        assurance: str = "model_relayed",
        harness: str = "unknown",
        state_version: int | None = None,
        current_subject_digest: str | None = None,
    ) -> dict[str, Any]:
        """Validate (S06.4 step 4) and record one answer. Returns `{request, answer, replayed}`; raises with the failing check's code."""
        checked = self.check(
            request_id,
            option_ids=option_ids,
            text=text,
            state_version=state_version,
            current_subject_digest=current_subject_digest,
        )
        if checked["replayed"]:
            return checked
        return self.record(checked, idempotency_key=idempotency_key, assurance=assurance, harness=harness)

    def check(
        self,
        request_id: str,
        *,
        option_ids: Sequence[str] = (),
        text: str | None = None,
        state_version: int | None = None,
        current_subject_digest: str | None = None,
    ) -> dict[str, Any]:
        """Run the validation of S06.4 step 4 and write nothing. Returns `{request, answer, replayed, chosen, text}`.

        `answer` is the first answer when this one repeats it (`replayed`), else None. A caller that must do something that can fail
        before the answer counts (verify an approval) checks first, acts, then `record`s: a failed action leaves the request open.

        `state_version` and `current_subject_digest` are what the run is bound to now; a request raised for another state or another
        plan is stale. A None for either says the caller has nothing to compare for it.
        """
        raw_chosen: list[str] = []
        for o in option_ids:
            if isinstance(o, (list, tuple)):
                raw_chosen.extend(str(x) for x in o)
            elif o is not None:
                raw_chosen.append(str(o))
        chosen = list(dict.fromkeys(raw_chosen))
        text = text.strip() if isinstance(text, str) and text.strip() else None

        request = self._views().get(request_id)
        if request is None:
            raise self._refusal("ERR-INTERACTION-UNKNOWN", request_id, "no request with this id was raised for the run")
        first = self.answer_of(request_id)
        if first is not None:
            if sorted(first.get("option_ids") or []) == sorted(chosen) and (first.get("text") or None) == text:
                return {"request": request, "answer": first, "replayed": True, "chosen": chosen, "text": text}
            raise self._refusal(
                "ERR-INTERACTION-ALREADY-ANSWERED", request_id, "the request was answered; the first answer stands"
            )
        if request["status"] != "OPEN":
            raise self._refusal(
                "ERR-INTERACTION-EXPIRED", request_id, f"the request is {request['status']}, not open"
            )
        if (state_version is not None and int(state_version) != int(request["state_version"])) or (
            current_subject_digest is not None and current_subject_digest != request["subject_digest"]
        ):
            raise self._refusal(
                "ERR-INTERACTION-STALE", request_id, "the plan or decision the request asked about has changed since it was raised"
            )
        known = {o["option_id"] for o in request["options"]}
        if not chosen and text is None:
            raise self._refusal("ERR-INTERACTION-OPTION-UNKNOWN", request_id, "the answer names no option and carries no text")
        if chosen and not set(chosen) <= known:
            raise self._refusal("ERR-INTERACTION-OPTION-UNKNOWN", request_id, "an option id does not belong to the request")
        if len(chosen) > 1 and not request["select_many"]:
            raise self._refusal("ERR-INTERACTION-OPTION-UNKNOWN", request_id, "the request takes one option, several were sent")
        if text is not None and not model.text_allowed(request, chosen):
            raise self._refusal("ERR-INTERACTION-TEXT-NOT-ALLOWED", request_id, "this request does not take text with that option")

        return {"request": request, "answer": None, "replayed": False, "chosen": chosen, "text": text}

    def record(
        self, checked: Mapping[str, Any], *, idempotency_key: str = "", assurance: str = "model_relayed", harness: str = "unknown"
    ) -> dict[str, Any]:
        """Append the answer a `check` accepted. The answer record is append-only; the first one stands."""
        request = dict(checked["request"])
        answer: dict[str, Any] = {
            "schema_version": model.ANSWER_VERSION,
            "request_id": request["request_id"],
            "request_type": request["type"],
            "option_ids": list(checked["chosen"]),
            "answered_at": _iso(self.clock()),
            "assurance": assurance,
            "harness": harness or "unknown",
            "idempotency_key": idempotency_key or f"{request['request_id']}:answer",
        }
        if checked["text"] is not None:
            answer["text"] = checked["text"]
        self._append(self.answers_path, answer)
        self._record_fact_for_answer(request, answer, provenance="person")
        return {"request": {**request, "status": "ANSWERED"}, "answer": answer, "replayed": False}

    def _record_fact_for_answer(
        self,
        request: Mapping[str, Any],
        answer: Mapping[str, Any],
        provenance: str = "person",
    ) -> dict[str, Any]:
        val = answer.get("text")
        if val is None and answer.get("option_ids"):
            val = ",".join(answer["option_ids"])
        fact = {
            "id": f"F-{answer.get('request_id', 'unknown')}",
            "kind": "interaction_answer",
            "question_id": request.get("question_id", ""),
            "value": str(val or ""),
            "provenance": provenance,
            "path": str(self.answers_path.name),
            "line": 0,
        }
        from architect_framework.application.stages.stage0_probe import append_source_fact  # noqa: PLC0415

        append_source_fact(self.workspace_root, fact)
        return fact

    def answers_as_facts(self) -> list[dict[str, Any]]:
        """Return all answered interaction requests as facts with provenance person (SPEC_10 S10.10)."""
        views = self._views()
        facts: list[dict[str, Any]] = []
        for answer in self._read(self.answers_path):
            req_id = answer.get("request_id")
            req = views.get(str(req_id)) or {}
            val = answer.get("text")
            if val is None and answer.get("option_ids"):
                val = ",".join(answer["option_ids"])
            facts.append(
                {
                    "id": f"F-{req_id}",
                    "kind": "interaction_answer",
                    "question_id": req.get("question_id", ""),
                    "value": str(val or ""),
                    "provenance": "person",
                    "path": str(self.answers_path.name),
                    "line": 0,
                    "option_ids": list(answer.get("option_ids") or []),
                    "text": answer.get("text"),
                }
            )
        return facts

    def facts_for_leaf(self, leaf_id_or_key: str, catalog: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """Return the answered interaction facts relevant to a specific leaf (SPEC_10 S10.10)."""
        facts = self.answers_as_facts()
        if catalog is not None:
            matching: list[dict[str, Any]] = []
            for gk in ("domains", "task_families"):
                for group in catalog.get(gk) or []:
                    for leaf in group.get("leaves") or []:
                        lid = str(leaf.get("skill_id") or leaf.get("id") or "")
                        lkey = str(leaf.get("key") or "")
                        if leaf_id_or_key and (leaf_id_or_key == lid or leaf_id_or_key == lkey):
                            matching.append(leaf)
            if len(matching) > 1:
                keys = [str(l.get("key") or "") for l in matching]
                raise SchemaError("ERR-FRAME-INVALID", f"the leaf name {leaf_id_or_key!r} appears multiple times ({', '.join(sorted(keys))}); ambiguous lookup")
            if matching:
                qids = {str(i["id"]) for i in matching[0].get("interactions") or [] if isinstance(i, Mapping) and i.get("id")}
                return [f for f in facts if f.get("question_id") in qids]
            return []
        return list(facts)

    def plan_rejections(self, question_id: str = APPROVE_TREE) -> list[dict[str, Any]]:
        """Return recorded APPROVAL reject answers in order with rejected digest and reason (SPEC_03 S03.2, S06.2)."""
        return extract_plan_rejections(self._views(), self._read(self.answers_path), question_id=question_id)

    @staticmethod
    def _refusal(code: str, request_id: str, why: str) -> PipelineError:
        # The diagnostic names the check and the request, never the answer text.
        return PipelineError(code, f"{why} ({request_id})", {"request_id": request_id})


__all__ = ["APPROVE_TREE", "DEFAULT_TTL", "InteractionService", "digest_of", "spec_for_question", "stable_question_id"]
