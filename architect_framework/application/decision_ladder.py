"""Decision ladder (decision D-17): deterministic rule, Rail A judge, Rail B reviewer job, human gate.

A decision point is settled by the first rung that can settle it. This module owns the rungs after the
first two: it asks for a reviewer job (Rail B), checks the verdict that job returns, and, when the reviewer
abstains or returns something invalid, hands the question to the person. Nothing is ever defaulted to pass:
a record is ``DECIDED`` only by a verified rule or judge result, a verdict that passed every check, or a
human answer that names one of the candidates. State is kept in one JSON record per decision point, bound to
the hash of the subject, so a changed subject starts the ladder again.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from architect_framework.application.decision_rail import FALLBACK_REASONS
from architect_framework.application.jev_gate import (
    GATE_STATUS_UNMEASURED,
    LADDER_FALLBACK_REASONS,
    normalize_fallback_reason,
    prepare_rail_a_call,
)
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.jev_cassette import CassetteMissError

_LOG = logging.getLogger(__name__)
RECORD_SCHEMA = "aaf-decision-record/v1"
DECISION_SOURCES = ("deterministic", "rail_a", "rail_b", "person", "default")


def _candidate_evidence(cands: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for cand in cands:
        ev = list(cand.get("evidence") or cand.get("matched_signals") or [])
        if ev:
            items.append({"candidate": str(cand.get("key") or cand.get("option_id") or ""), "signals": ev})
    return items


def write_decision_record(
    workspace_root: Path | str, filename: str, record: Mapping[str, Any], *, overwrite: bool = False, trailing_newline: bool = False
) -> Path:
    """Single writer for decision records under ``decisions_dir`` (S02.1)."""
    dec_dir = layout_for(workspace_root).path("decisions_dir")
    dec_dir.mkdir(parents=True, exist_ok=True)
    rec_file = dec_dir / filename
    if overwrite or not rec_file.is_file():
        payload = dict(record)
        if not overwrite:
            for k, v in (("decision_source", ""), ("candidates", []), ("subject_sha256", ""), ("rail_fallback_reason", "")):
                payload.setdefault(k, v)
            payload.setdefault("evidence", _candidate_evidence(payload["candidates"]))
        atomic_write(rec_file, json.dumps(payload, indent=2, sort_keys=True) + ("\n" if trailing_newline else ""))
    return rec_file


def resolve_rail_a(
    workspace_root: Path | str,
    dp_id: str,
    subject_payload: Mapping[str, Any],
    *,
    min_confidence: float,
    pass_choice: str,
    valid_choices: Sequence[str] = (),
    evidence: Sequence[Any] = (),
    jev_gateway: Any = None,
    has_ranked_candidate: bool = True,
    eval_dir: Path | None = None,
    options: Sequence[str] | Sequence[Mapping[str, Any]] | None = None,
    multi_label: bool = False,
    dual_polarity: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    """Run Rung 2 (Rail A) when configured rail and S21.5 eval gate allow it (S04.1, S04.3, S21.5)."""
    gateway, is_cassette, preflight_reason = prepare_rail_a_call(
        workspace_root, dp_id, jev_gateway=jev_gateway, eval_dir=eval_dir
    )
    if gateway is None:
        return None, preflight_reason
    if not has_ranked_candidate and not options:
        return None, "abstain"
    try:
        call_kwargs: dict[str, Any] = {"min_confidence": min_confidence}
        if options is not None and not is_cassette:
            call_kwargs["options"] = options
        if multi_label and not is_cassette:
            call_kwargs["multi_label"] = True
        if dual_polarity and not is_cassette:
            call_kwargs["dual_polarity"] = True
        verdict = gateway.evaluate_decision(dp_id, subject_payload, **call_kwargs)
    except CassetteMissError:
        raise
    except (TimeoutError, OSError, ValueError, RuntimeError) as exc:
        _LOG.warning("Rail A evaluation failed for %s: %s", dp_id, exc)
        return None, normalize_fallback_reason(exc)
    if getattr(verdict, "verified", False) and getattr(verdict, "rail", "") == "rail_a":
        v_choice = str(getattr(verdict, "choice", ""))
        chosen = pass_choice if v_choice == "pass" and pass_choice else (v_choice if v_choice in valid_choices else "")
        if chosen:
            result: dict[str, Any] = {
                "choice": chosen,
                "rail": "rail_a",
                "confidence": float(getattr(verdict, "confidence", 0.0)),
                "evidence": list(evidence),
            }
            v_ranking = tuple(getattr(verdict, "ranking", ()) or ())
            if v_ranking:
                result["ranking"] = [k for k in v_ranking if not valid_choices or k in valid_choices]
            v_scores = tuple(getattr(verdict, "scores", ()) or ())
            if v_scores:
                result["scores"] = {str(k): float(v) for k, v in v_scores}
            return result, None
        if v_choice and v_choice != "abstain":
            return None, "malformed"
    raw_reason = str(getattr(verdict, "rail_fallback_reason", "") or "abstain")
    return None, (raw_reason if raw_reason in LADDER_FALLBACK_REASONS else "abstain")


@dataclass(frozen=True)
class DecisionPolicy:
    dp_id: str
    contract_hash: str
    min_confidence: float
    author_agent: str
    job_prefix: str = "decide"
    scope: str = ""

    @property
    def job_id(self) -> str:
        return f"{self.job_prefix}:{self.dp_id}:{self.scope}" if self.scope else f"{self.job_prefix}:{self.dp_id}"


@dataclass(frozen=True)
class Outcome:
    status: str  # DECIDED | NEEDS_REVIEWER | NEEDS_HUMAN
    dp_id: str
    choice: str | None = None
    rail: str | None = None
    job_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    question: dict[str, Any] | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    rail_fallback_reason: str = ""  # why Rail A did not settle it (S04.3); empty when it was not asked
    decision_source: str = ""
    evidence: list[Any] = field(default_factory=list)


class DecisionLadder:
    def __init__(
        self,
        decisions_dir: Path | str,
        policy: DecisionPolicy,
        *,
        reviewer_rail: bool,
        validate_verdict: Callable[[Mapping[str, Any]], list[str]],
    ) -> None:
        self.path = Path(decisions_dir) / (f"{policy.dp_id}--{policy.scope}.json" if policy.scope else f"{policy.dp_id}.json")
        self.policy = policy
        self.reviewer_rail = reviewer_rail
        self.validate_verdict = validate_verdict

    # -- persistence ------------------------------------------------------------------------
    def record(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            _LOG.warning("decision record %s is unreadable and is ignored: %s", self.path, exc)
            return None
        return data if isinstance(data, dict) and data.get("schema_version") == RECORD_SCHEMA else None

    def _save(self, record: dict[str, Any]) -> dict[str, Any]:
        record["schema_version"] = RECORD_SCHEMA
        record["dp_id"] = self.policy.dp_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True))
        return record

    # -- resolve ----------------------------------------------------------------------------
    def resolve(
        self,
        subject_sha256: str,
        candidates: Sequence[Mapping[str, Any]],
        verified: Mapping[str, Any] | None = None,
        rail_fallback_reason: str | None = None,
        evidence: Sequence[Any] | None = None,
    ) -> Outcome:
        """Return where the decision stands. ``verified`` is a rung 1 or 2 result: ``{"choice", "rail"}``.

        ``rail_fallback_reason`` is why Rail A could not settle it; it is kept on the record the reviewer or the person works from.
        """
        if rail_fallback_reason and rail_fallback_reason not in LADDER_FALLBACK_REASONS:
            raise ValueError(f"rail_fallback_reason {rail_fallback_reason!r} is not one of {', '.join(FALLBACK_REASONS)}")
        cands = [dict(c) for c in candidates]
        ev = list(evidence) if evidence is not None else _candidate_evidence(cands)
        if verified and verified.get("choice"):
            rail = str(verified.get("rail") or "deterministic")
            source = str(verified.get("decision_source") or rail)
            if source not in DECISION_SOURCES or (source == "default" and self.policy.dp_id != "DP-FORM"):
                raise ValueError(f"decision_source {source!r} is not allowed for {self.policy.dp_id}")
            ver_ev = verified.get("evidence")
            reason_val = str(verified.get("rail_fallback_reason") or rail_fallback_reason or "")
            saved: dict[str, Any] = {
                "subject_sha256": subject_sha256,
                "status": "DECIDED",
                "choice": str(verified["choice"]),
                "rail": rail,
                "decision_source": source,
                "candidates": cands,
                "evidence": list(ver_ev) if ver_ev is not None else ev,
                "rail_fallback_reason": reason_val,
            }
            if reason_val == GATE_STATUS_UNMEASURED:
                saved["rail_a"] = GATE_STATUS_UNMEASURED
            if verified.get("confidence") is not None:
                saved["confidence"] = float(verified["confidence"])
            if isinstance(verified.get("ranking"), Sequence) and not isinstance(verified.get("ranking"), (str, bytes)):
                ranked_items = [str(k) for k in verified["ranking"] if str(k).strip()]
                if ranked_items:
                    saved["ranking"] = ranked_items
            self._save(saved)
            return self._outcome(self.record() or {})
        record = self.record()
        if record is None or record.get("subject_sha256") != subject_sha256:
            record = self._open(subject_sha256, cands, rail_fallback_reason or "", ev)
        return self._outcome(record)

    def _open(
        self,
        subject_sha256: str,
        cands: list[dict[str, Any]],
        rail_fallback_reason: str = "",
        evidence: Sequence[Any] | None = None,
    ) -> dict[str, Any]:
        reasons: list[str] = []
        if not cands:
            reasons.append("no candidate has observed evidence; the person names the answer")
        elif not self.reviewer_rail:
            reasons.append("no reviewer can be dispatched from this entry point")
        status = "REVIEW_REQUESTED" if cands and self.reviewer_rail else "ESCALATED_TO_HUMAN"
        opened: dict[str, Any] = {
            "subject_sha256": subject_sha256,
            "status": status,
            "job_id": self.policy.job_id if status == "REVIEW_REQUESTED" else None,
            "decision_source": "",
            "candidates": cands,
            "evidence": list(evidence) if evidence is not None else _candidate_evidence(cands),
            "reasons": reasons,
            "rail_fallback_reason": rail_fallback_reason,
        }
        if rail_fallback_reason == GATE_STATUS_UNMEASURED:
            opened["rail_a"] = GATE_STATUS_UNMEASURED
        return self._save(opened)

    def _outcome(self, record: Mapping[str, Any]) -> Outcome:
        status = record.get("status")
        cands = list(record.get("candidates") or [])
        dp = self.policy.dp_id
        why = str(record.get("rail_fallback_reason") or "")
        source = str(record.get("decision_source") or "")
        ev = list(record.get("evidence") or [])
        if status == "DECIDED":
            return Outcome(
                "DECIDED",
                dp,
                str(record["choice"]),
                str(record["rail"]),
                record.get("job_id"),
                candidates=cands,
                rail_fallback_reason=why,
                decision_source=source,
                evidence=ev,
            )
        if status == "REVIEW_REQUESTED":
            return Outcome(
                "NEEDS_REVIEWER",
                dp,
                job_id=str(record["job_id"]),
                candidates=cands,
                rail_fallback_reason=why,
                decision_source=source,
                evidence=ev,
            )
        reasons = list(record.get("reasons") or [])
        return Outcome(
            "NEEDS_HUMAN",
            dp,
            reasons=reasons,
            question=self._question(cands, reasons),
            candidates=cands,
            rail_fallback_reason=why,
            decision_source=source,
            evidence=ev,
        )

    def _question(self, cands: Sequence[Mapping[str, Any]], reasons: Sequence[str]) -> dict[str, Any]:
        # S04.4 / AC1: when DP-01 candidates exceed schema limit (64), group by domain cluster
        if self.policy.dp_id == "DP-01" and len(cands) > 64:
            by_cluster: dict[str, list[dict[str, Any]]] = {}
            for c in cands:
                cid = str(c.get("cluster_id") or "other")
                by_cluster.setdefault(cid, []).append(dict(c))
            domain_options = [
                {
                    "key": cid,
                    "option_id": cid,
                    "label": cid,
                    "detail": f"{len(leaves)} archetypes",
                    "score": 0,
                    "matched_signals": [],
                    "evidence": [],
                }
                for cid, leaves in sorted(by_cluster.items())
            ]
            domain_options.append(
                {
                    "key": "none_of_these",
                    "option_id": "none_of_these",
                    "label": "none_of_these",
                    "detail": "domain not applicable",
                    "score": 0,
                    "matched_signals": [],
                    "evidence": [],
                }
            )
            return {
                "type": f"{self.policy.dp_id}-CLARIFICATION",
                "decision_point": self.policy.dp_id,
                "prompt": "The evidence does not settle this decision. Choose a domain for the project, or none of these to abstain.",
                "options": domain_options,
                "why_asked": list(reasons),
            }
        options = []
        for c in cands:
            key = str(c.get("key") or c.get("option_id") or c.get("skill_id") or "")
            label = str(c.get("label") or key)
            detail = str(c.get("detail") or c.get("role") or "")
            if not detail and c.get("matched_signals"):
                detail = ", ".join(str(sig) for sig in c["matched_signals"])
            options.append(
                {
                    "key": key,
                    "option_id": key,
                    "label": label,
                    "detail": detail,
                    "score": c.get("score"),
                    "matched_signals": list(c.get("matched_signals") or []),
                    "evidence": list(c.get("evidence") or c.get("matched_signals") or []),
                }
            )
        if self.policy.dp_id == "DP-01":
            if not any(opt.get("option_id") == "none_of_these" for opt in options):
                options.append(
                    {
                        "key": "none_of_these",
                        "option_id": "none_of_these",
                        "label": "none_of_these",
                        "detail": "domain not applicable",
                        "score": 0,
                        "matched_signals": [],
                        "evidence": [],
                    }
                )
        is_task = self.policy.dp_id == "DP-TASK"
        prompt = "Select the task skills to include in the plan, or none to omit." if is_task else "The evidence does not settle this decision. Choose one option, or add source evidence and rerun."
        record = self.record() or {}
        if self.policy.dp_id == "DP-01" and record.get("selected_domain"):
            prompt = f"Select an archetype in {record['selected_domain']}, or none of these to abstain."
        q: dict[str, Any] = {
            "type": f"{self.policy.dp_id}-CLARIFICATION",
            "decision_point": self.policy.dp_id,
            "prompt": prompt,
            "options": options,
            "why_asked": list(reasons),
        }
        if is_task:
            q["select_many"] = True
        return q

    def open_question(self) -> dict[str, Any] | None:
        """The question the person still owes while the ladder waits for a human; None otherwise."""
        record = self.record()
        if not record or record.get("status") != "ESCALATED_TO_HUMAN":
            return None
        return self._outcome(record).question

    def expects(self, job_id: str) -> bool:
        """True while the reviewer job ``job_id`` is the open request."""
        record = self.record()
        return bool(record and record.get("status") == "REVIEW_REQUESTED" and record.get("job_id") == job_id)

    # -- rung 3: the reviewer's verdict -----------------------------------------------------
    def accept_verdict(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> Outcome:
        record = self.record()
        if record is None or record.get("status") != "REVIEW_REQUESTED" or record.get("job_id") != job_id:
            raise ValueError(f"no reviewer job {job_id!r} is pending for {self.policy.dp_id}")
        cands = list(record.get("candidates") or [])
        keys = {c["key"] for c in cands}
        problems = self._verdict_problems(agent_id, payload, keys)
        if problems:
            entry = (payload.get("verdicts") or {}).get(self.policy.dp_id) if isinstance(payload, Mapping) else None
            sugg = str(entry.get("choice") or "") if isinstance(entry, Mapping) and entry.get("choice") in keys else ""
            extra = {"candidates": [c for c in cands if c["key"] == sugg] + [c for c in cands if c["key"] != sugg], "suggested": sugg} if sugg else {}
            record.update({"status": "ESCALATED_TO_HUMAN", "reasons": problems, "rejected_job_id": job_id, "reviewer": agent_id, **extra})
            self._save(record)
            return self._outcome(record)
        entry = payload["verdicts"][self.policy.dp_id]
        record.update(
            {
                "status": "DECIDED",
                "choice": entry["choice"],
                "rail": "rail_b",
                "decision_source": "rail_b",
                "reviewer": agent_id,
                "confidence": entry["confidence"],
                "evidence": list(entry["evidence_quotes"]),
                "evidence_quotes": entry["evidence_quotes"],
                "ranking": [item["choice"] for item in entry.get("ranking") or []],
                "reasons": [],
            }
        )
        self._save(record)
        return self._outcome(record)

    def _verdict_problems(self, agent_id: str, payload: Mapping[str, Any], keys: set[str]) -> list[str]:
        policy = self.policy
        problems = [f"schema: {error}" for error in self.validate_verdict(payload)]
        if agent_id == policy.author_agent:
            problems.append("the reviewer is the author of the subject")
        if payload.get("dp_id") != policy.dp_id or payload.get("contract_hash") != policy.contract_hash:
            problems.append("the verdict names another decision point or contract hash")
        entry = (payload.get("verdicts") or {}).get(policy.dp_id)
        if not isinstance(entry, Mapping):
            return problems + [f"the verdict has no entry for {policy.dp_id}"]
        if entry.get("abstained") or entry.get("choice") == "abstain":
            problems.append("the reviewer abstained")
        elif entry.get("choice") not in keys:
            problems.append(f"the choice {entry.get('choice')!r} is not a candidate")
        confidence = entry.get("confidence")
        if (
            entry.get("low_confidence")
            or not isinstance(confidence, (int, float))
            or confidence < policy.min_confidence
        ):
            problems.append("the confidence is below the decision point's minimum")
        if not entry.get("evidence_quotes"):
            problems.append("a choice needs at least one verbatim evidence quote")
        return problems

    # -- rung 4: the person -----------------------------------------------------------------
    def accept_human(self, answer: str | Sequence[str]) -> Outcome:
        record = self.record()
        if record is None or record.get("status") not in ("ESCALATED_TO_HUMAN", "REVIEW_REQUESTED"):
            raise ValueError(f"{self.policy.dp_id} has no open question")
        keys = [c["key"] for c in record.get("candidates") or []]
        if self.policy.dp_id == "DP-01" and "none_of_these" not in keys:
            keys.append("none_of_these")
        if self.policy.dp_id == "DP-TASK":
            if isinstance(answer, (list, tuple)):
                raw_choices = [str(a).strip() for a in answer if str(a).strip()]
            else:
                s = str(answer).strip()
                if s.startswith("[") and s.endswith("]"):
                    try:
                        raw_choices = [str(c).strip() for c in json.loads(s) if str(c).strip()]
                    except ValueError:
                        raw_choices = [c.strip() for c in s[1:-1].split(",") if c.strip()]
                elif "," in s:
                    raw_choices = [c.strip() for c in s.split(",") if c.strip()]
                elif s in ("", "none", "omit", "[]"):
                    raw_choices = []
                else:
                    raw_choices = [s]
            invalid = [c for c in raw_choices if c not in keys]
            if invalid:
                record["status"] = "ESCALATED_TO_HUMAN"
                record["reasons"] = [f"{', '.join(invalid)!r} not in options; valid answers: {', '.join(keys)}"]
                self._save(record)
                return self._outcome(record)
            record.update(
                {
                    "status": "DECIDED",
                    "choice": ",".join(raw_choices) if raw_choices else "none",
                    "choices": raw_choices,
                    "rail": "human_gate",
                    "decision_source": "person",
                    "reasons": [],
                }
            )
            self._save(record)
            return self._outcome(record)
        choice = answer.strip() if isinstance(answer, str) else str(answer)
        if self.policy.dp_id == "DP-01":
            if choice == "none_of_these":
                record.update(
                    {"status": "DECIDED", "choice": "none_of_these", "rail": "human_gate", "decision_source": "person", "reasons": []}
                )
                self._save(record)
                return self._outcome(record)
            # S04.4 / AC1: if the user selected a domain cluster, narrow candidates to that domain
            domain_leaves = [c for c in (record.get("candidates") or []) if c.get("cluster_id") == choice]
            if domain_leaves:
                record["selected_domain"] = choice
                record["candidates"] = domain_leaves
                record["status"] = "ESCALATED_TO_HUMAN"
                record["reasons"] = []
                self._save(record)
                return self._outcome(record)
        if choice not in keys:
            record["status"] = "ESCALATED_TO_HUMAN"
            record["reasons"] = [f"{choice!r} is not an option; valid answers: {', '.join(keys)}"]
            self._save(record)
            return self._outcome(record)
        record.update(
            {"status": "DECIDED", "choice": choice, "rail": "human_gate", "decision_source": "person", "reasons": []}
        )
        self._save(record)
        return self._outcome(record)


__all__ = ["DECISION_SOURCES", "DecisionLadder", "DecisionPolicy", "Outcome", "RECORD_SCHEMA", "resolve_rail_a", "write_decision_record"]
