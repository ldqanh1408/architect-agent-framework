"""Deterministic checks on a reviewer's skill ranking (task M2-02, decision D-17).

A reviewer's verdict is accepted only if its evidence can be found in the project: every quote must appear
verbatim in the file it names, and every skill the reviewer selects (the choice and each ranked entry) must be
supported by quotes from at least ``minimum_evidence_kinds`` kinds of evidence: the kinds of file the quotes lie in
(for example a manifest and a document) and the run's goal, quoted with the reserved path ``goal``. The kind of a
file comes from ``fact_vocabulary`` in ``contracts/dp/DP-01.yml``, not from the reviewer.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import ntpath
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.domain.errors import SecurityError
from architect_framework.domain.utils.source_encoding import normalize_line_endings, read_source_file


@dataclass(frozen=True, slots=True)
class PassportUnknown:
    """Unresolved or explicitly resolved load-bearing unknown in the Stage 0 passport (S03.0)."""

    id: str
    subject: str
    question: str
    reason: str
    load_bearing: bool = True
    resolved: bool = False
    searched: tuple[str, ...] = ()
    provenance: dict[str, Any] = field(default_factory=dict)
    resolution_assumption_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize unknown entry with provenance."""
        payload: dict[str, Any] = {
            "id": self.id,
            "subject": self.subject,
            "question": self.question,
            "reason": self.reason,
            "load_bearing": self.load_bearing,
            "resolved": self.resolved,
            "searched": list(self.searched),
            "provenance": dict(self.provenance),
        }
        if self.resolution_assumption_id is not None:
            payload["resolution_assumption_id"] = self.resolution_assumption_id
        return payload


@dataclass(frozen=True, slots=True)
class PassportAssumption:
    """Explicit assumption recorded only by human answer or declared variant fallback (S03.0)."""

    id: str
    unknown_id: str
    summary: str
    value: str
    recorded_by: str
    reason: str
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize explicit assumption entry with provenance."""
        return {
            "id": self.id,
            "unknown_id": self.unknown_id,
            "summary": self.summary,
            "value": self.value,
            "recorded_by": self.recorded_by,
            "reason": self.reason,
            "provenance": dict(self.provenance),
        }


@dataclass(frozen=True, slots=True)
class PassportDecisionRecord:
    """Recorded Stage 0 decision entry with evidence provenance (S03.0)."""

    decision_point: str
    choice: str
    verified: bool
    origin: str
    confidence: float
    rail: str
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize decision record with provenance."""
        return {
            "decision_point": self.decision_point,
            "choice": self.choice,
            "verified": self.verified,
            "origin": self.origin,
            "confidence": self.confidence,
            "rail": self.rail,
            "provenance": dict(self.provenance),
        }


GOAL_PATH = "goal"
STRUCTURAL_FACT_KINDS = frozenset(
    {"dependency", "infra_resource", "schema_object", "module", "heading", "section"}
)


def _extract_doc_path(item: Mapping[str, Any], path_keys: Sequence[str], default_doc_path: str) -> str:
    for key in path_keys:
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return default_doc_path.strip()


def verify_evidence_quotes(
    root: Path,
    quotes: Any,
    *,
    role_of: Callable[[str], str | None] | None = None,
    goal: str = "",
    default_doc_path: str = "",
    path_keys: Sequence[str] = ("doc_path",),
    require_non_empty: bool = False,
) -> tuple[list[str], set[str]]:
    """Verify LF-normalized evidence quotes verbatim against project files or goal (S09.7, RS-05, P13)."""
    if quotes is None or isinstance(quotes, (str, bytes, bytearray, Mapping)) or not isinstance(quotes, Iterable):
        return ["evidence_quotes must be a sequence of quote mappings"], set()
    items = list(quotes)
    if not items:
        return (["rubber-stamp verdict has no evidence quotes"] if require_non_empty else []), set()
    problems: list[str] = []
    roles: set[str] = set()
    norm_goal = normalize_line_endings(goal) if goal else ""
    root_resolved = Path(root).resolve()
    for item in items:
        if not isinstance(item, Mapping):
            problems.append("evidence quote entry must be a mapping")
            continue
        rel = _extract_doc_path(item, path_keys, default_doc_path)
        raw_quote = item.get("quote")
        if not isinstance(raw_quote, str):
            problems.append("evidence quote must be a string")
            continue
        quote = normalize_line_endings(raw_quote)
        if not quote.strip():
            problems.append("empty evidence quote is not allowed")
            continue
        if not any(ch.isalnum() for ch in quote):
            problems.append("non-content markup/punctuation quote is not valid evidence")
            continue
        if rel == GOAL_PATH:
            if quote in norm_goal:
                roles.add(GOAL_PATH)
            else:
                problems.append("the goal quote does not appear in the run's goal")
            continue
        if not rel or Path(rel).is_absolute() or bool(ntpath.splitdrive(rel.replace("/", "\\"))[0]):
            problems.append(f"the quoted file {rel!r} is not a project file")
            continue
        try:
            path = PathGuard.assert_within_root(root_resolved / rel, root_resolved, allow_symlinks=False)
        except SecurityError:
            problems.append(f"the quoted file {rel!r} is not a project file")
            continue
        if root_resolved not in path.parents or not path.is_file():
            problems.append(f"the quoted file {rel!r} is not a project file")
            continue
        decoded = read_source_file(path)
        if not decoded.ok or decoded.text is None or quote not in decoded.text:
            problems.append(f"the quote from {rel!r} does not appear in the file")
            continue
        start, end = item.get("start"), item.get("end")
        if start is not None or end is not None:
            valid_span = (
                isinstance(start, int)
                and isinstance(end, int)
                and not isinstance(start, bool)
                and not isinstance(end, bool)
                and 0 <= start < end <= len(decoded.text)
                and decoded.text[start:end] == quote
            )
            if not valid_span:
                problems.append(f"the quote span in {rel!r} does not match the file text")
                continue
        if role_of is not None:
            role = role_of(rel)
            if role:
                roles.add(role)
    return problems, roles


def _quote_problems(
    root: Path, quotes: Any, role_of: Callable[[str], str | None], goal: str
) -> tuple[list[str], set[str]]:
    return verify_evidence_quotes(root, quotes, role_of=role_of, goal=goal, require_non_empty=True)


def ranking_problems(
    root: Path,
    entry: Mapping[str, Any],
    *,
    minimum_kinds: int,
    skills: Collection[str],
    role_of: Callable[[str], str | None],
    goal: str = "",
) -> list[str]:
    """Problems with the evidence of the chosen skill and of every ranked skill; empty when the verdict holds."""
    problems: list[str] = []
    if entry.get("abstained") or str(entry.get("choice") or "").strip().lower() == "abstain":
        problems.append("abstained verdict cannot pass")
    selected: list[dict[str, Any]] = [
        {"choice": entry.get("choice"), "evidence_quotes": entry.get("evidence_quotes")}
    ]
    for ranked_item in entry.get("ranking") or []:
        if not isinstance(ranked_item, Mapping):
            problems.append("ranked entry must be a mapping")
            continue
        selected.append(dict(ranked_item))
    for item in selected:
        choice = str(item.get("choice") or "")
        if choice not in skills:
            problems.append(f"{choice!r} is not a skill frame")
            continue
        raw_quotes = item.get("evidence_quotes")
        if raw_quotes is None:
            problems.append(f"{choice}: rubber-stamp verdict has no evidence quotes")
            continue
        found, roles = _quote_problems(root, raw_quotes, role_of, goal)
        problems += [f"{choice}: {text}" for text in found]
        if len(roles) < minimum_kinds:
            problems.append(f"{choice}: evidence covers {len(roles)} kind(s) of file, {minimum_kinds} are required")
    return problems


def detect_load_bearing_unknowns(
    facts: Iterable[Any],
    *,
    primary: str | None,
    ranked: Sequence[Any],
    contexts: Sequence[Any],
    searched_paths: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Record unresolved load-bearing unknowns from missing Stage 0 evidence; never synthesize defaults (S03.0)."""
    fact_list = list(facts)
    searched = tuple(sorted({str(p) for p in searched_paths if p} | {getattr(f, "path", "") for f in fact_list if getattr(f, "path", "")}))
    unknowns: list[dict[str, Any]] = []

    if primary is None:
        matched_ids = sorted({fid for cand in ranked for fid in (getattr(cand, "fact_ids", ()) or ())})
        unknowns.append(
            PassportUnknown(
                id="UNK-DP01-PRIMARY",
                subject="primary_domain_skill",
                question=(
                    "No unique domain skill frame could be verified from the available evidence. "
                    "Clarify the primary architectural domain."
                ),
                reason="DP-01 abstained because source and goal facts did not uniquely identify one domain skill.",
                load_bearing=True,
                resolved=False,
                searched=searched,
                provenance={
                    "source": "stage0_evidence",
                    "searched": list(searched),
                    "candidate_count": len(ranked),
                    "fact_ids": matched_ids,
                },
            ).to_dict()
        )

    unconfirmed_contexts = [
        getattr(c, "name", str(c)) for c in contexts if getattr(c, "needs_confirmation", False)
    ]
    if not contexts or unconfirmed_contexts:
        unknowns.append(
            PassportUnknown(
                id="UNK-STAGE0-CONTEXTS",
                subject="bounded_contexts",
                question=(
                    "Confirm or provide the system's bounded contexts (none were confirmed from module "
                    "boundaries and document headings)."
                ),
                reason=(
                    "No bounded context candidates were derived from structural facts."
                    if not contexts
                    else f"Candidate bounded contexts require confirmation: {', '.join(unconfirmed_contexts)}."
                ),
                load_bearing=True,
                resolved=False,
                searched=searched,
                provenance={
                    "source": "stage0_evidence",
                    "searched": list(searched),
                    "candidate_contexts": [getattr(c, "name", str(c)) for c in contexts],
                    "unconfirmed_contexts": unconfirmed_contexts,
                },
            ).to_dict()
        )

    if not any(getattr(f, "kind", None) in STRUCTURAL_FACT_KINDS for f in fact_list):
        unknowns.append(
            PassportUnknown(
                id="UNK-STAGE0-STRUCTURE",
                subject="system_structure",
                question=(
                    "Sources lack structural facts (manifests, dependencies, modules, schemas, or headings). "
                    "Describe the system's components and technical responsibilities."
                ),
                reason="No dependency, infra_resource, schema_object, module, or heading facts were extracted.",
                load_bearing=True,
                resolved=False,
                searched=searched,
                provenance={
                    "source": "stage0_evidence",
                    "searched": list(searched),
                    "fact_ids": [getattr(f, "id", "") for f in fact_list if getattr(f, "id", "")],
                },
            ).to_dict()
        )

    return unknowns


def build_decision_record(
    *,
    decision_point: str,
    choice: str,
    verified: bool,
    origin: str,
    confidence: float,
    rail: str,
    fact_ids: Sequence[str] = (),
    catalog_sha256: str = "",
    source_snapshot_sha256: str = "",
    recorded_by: str | None = None,
) -> dict[str, Any]:
    """Create a provenance-carrying decision record separate from facts, unknowns, and assumptions."""
    provenance: dict[str, Any] = {
        "fact_ids": list(fact_ids),
        "catalog_sha256": catalog_sha256,
        "source_snapshot_sha256": source_snapshot_sha256,
    }
    if recorded_by:
        provenance["recorded_by"] = recorded_by
    return PassportDecisionRecord(
        decision_point=decision_point,
        choice=choice,
        verified=verified,
        origin=origin,
        confidence=confidence,
        rail=rail,
        provenance=provenance,
    ).to_dict()


def resolve_unknown_as_assumption(
    unknowns: Sequence[Mapping[str, Any]],
    assumptions: Sequence[Mapping[str, Any]],
    *,
    unknown_id: str,
    value: str,
    recorded_by: str,
    reason: str,
    subject_sha256: str = "",
    question_id: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Record an explicit assumption from an answer and mark its load-bearing unknown resolved."""
    existing_assumptions = [dict(a) for a in assumptions]
    asm_id = f"ASM-{len(existing_assumptions) + 1:03d}"
    asm = PassportAssumption(
        id=asm_id,
        unknown_id=unknown_id,
        summary=f"Resolved {unknown_id} via explicit {recorded_by} answer",
        value=value,
        recorded_by=recorded_by,
        reason=reason,
        provenance={
            "unknown_id": unknown_id,
            "question_id": question_id or unknown_id,
            "subject_sha256": subject_sha256,
            "recorded_by": recorded_by,
        },
    ).to_dict()
    existing_assumptions.append(asm)

    updated_unknowns: list[dict[str, Any]] = []
    for item in unknowns:
        entry = dict(item)
        if entry.get("id") == unknown_id:
            entry["resolved"] = True
            entry["resolution_assumption_id"] = asm_id
        updated_unknowns.append(entry)
    return updated_unknowns, existing_assumptions


def reconcile_clarified_unknowns(
    unknowns: Sequence[Mapping[str, Any]],
    assumptions: Sequence[Mapping[str, Any]],
    clarification: Any,
    *,
    contexts_question_id: str = "contexts",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Re-apply live non-stale clarification answers to unresolved load-bearing unknowns; stale answers stay open."""
    cur_unknowns = [dict(u) for u in unknowns]
    cur_assumptions = [dict(a) for a in assumptions]
    ctx_subj: str | None = None
    for item in unknowns:
        if not isinstance(item, Mapping):
            continue
        uid = str(item.get("id") or "")
        if not uid or item.get("resolved") or not item.get("load_bearing", True):
            continue
        if uid == "UNK-DP01-PRIMARY":
            continue
        if uid == "UNK-STAGE0-CONTEXTS":
            if ctx_subj is None:
                ctx_subj = clarification.contexts_subject(clarification.derive())
            clarification.sync_subject(contexts_question_id, ctx_subj)
            ans = clarification.answer_for(contexts_question_id, ctx_subj)
            if ans is not None:
                cur_unknowns, cur_assumptions = resolve_unknown_as_assumption(
                    cur_unknowns,
                    cur_assumptions,
                    unknown_id=uid,
                    value=str(ans.get("answer") or ""),
                    recorded_by="human",
                    reason="Explicit bounded contexts clarification",
                    subject_sha256=ctx_subj,
                    question_id=contexts_question_id,
                )
            continue
        u_subj = clarification.unknown_subject(item)
        clarification.sync_subject(uid, u_subj)
        ans = clarification.answer_for(uid, u_subj)
        if ans is not None:
            cur_unknowns, cur_assumptions = resolve_unknown_as_assumption(
                cur_unknowns,
                cur_assumptions,
                unknown_id=uid,
                value=str(ans.get("answer") or ""),
                recorded_by="human",
                reason="Explicit clarification of load-bearing unknown",
                subject_sha256=u_subj,
                question_id=uid,
            )
    return cur_unknowns, cur_assumptions


__all__ = [
    "GOAL_PATH",
    "PassportAssumption",
    "PassportDecisionRecord",
    "PassportUnknown",
    "STRUCTURAL_FACT_KINDS",
    "build_decision_record",
    "detect_load_bearing_unknowns",
    "ranking_problems",
    "reconcile_clarified_unknowns",
    "resolve_unknown_as_assumption",
    "verify_evidence_quotes",
]
