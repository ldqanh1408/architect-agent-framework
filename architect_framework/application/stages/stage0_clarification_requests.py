"""Stage 0 clarification request stability, dependency invalidation, and partial passport re-derivation (SPEC_03 S03.0, SPEC_06 S06.3)."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.stages.stage0_evidence import (
    build_decision_record,
    resolve_unknown_as_assumption,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

DEFAULT_QUESTION_DEPENDENTS: dict[str, tuple[str, ...]] = {
    "DP-01-CLARIFICATION": ("variants", "UNK-DP01-PRIMARY"),
    "contexts": ("UNK-STAGE0-CONTEXTS",),
}
PASSPORT_SCHEMA_REF = "schemas/policy.schema.json#/$defs/project-passport"


def collect_dependents(
    question_id: str,
    records: Sequence[Mapping[str, Any]],
    *,
    extra_dependencies: Mapping[str, Sequence[str]] | None = None,
) -> list[str]:
    """Return ordered transitive dependents of ``question_id`` from built-in and logged dependencies."""
    graph: dict[str, list[str]] = {k: list(v) for k, v in DEFAULT_QUESTION_DEPENDENTS.items()}
    for parent, children in (extra_dependencies or {}).items():
        bucket = graph.setdefault(str(parent), [])
        for child in children:
            if str(child) not in bucket:
                bucket.append(str(child))
    for row in records:
        if row.get("record") not in ("question", "answer"):
            continue
        qid = str(row.get("question_id") or "")
        deps = row.get("depends_on") or ()
        if not qid or not isinstance(deps, Sequence) or isinstance(deps, (str, bytes)):
            continue
        for parent in deps:
            bucket = graph.setdefault(str(parent), [])
            if qid not in bucket:
                bucket.append(qid)

    ordered: list[str] = []
    seen = {question_id}
    queue = deque(graph.get(question_id, ()))
    while queue:
        dep = queue.popleft()
        if dep in seen:
            continue
        seen.add(dep)
        ordered.append(dep)
        for nxt in graph.get(dep, ()):
            if nxt not in seen:
                queue.append(nxt)
    return ordered


def _next_assumption_id(existing: Sequence[Mapping[str, Any]]) -> str:
    max_num = 0
    for item in existing:
        aid = str(item.get("id") or "")
        if aid.startswith("ASM-") and aid[4:].isdigit():
            max_num = max(max_num, int(aid[4:]))
    return f"ASM-{max_num + 1:03d}"


def _append_resolved_assumption(
    unknowns: Sequence[Mapping[str, Any]],
    assumptions: Sequence[Mapping[str, Any]],
    *,
    unknown_id: str,
    value: str,
    reason: str,
    subject_sha256: str,
    question_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    next_id = _next_assumption_id(assumptions)
    updated_u, updated_a = resolve_unknown_as_assumption(
        unknowns,
        assumptions,
        unknown_id=unknown_id,
        value=value,
        recorded_by="human",
        reason=reason,
        subject_sha256=subject_sha256,
        question_id=question_id,
    )
    if updated_a and updated_a[-1]["id"] != next_id:
        updated_a[-1]["id"] = next_id
        for u in updated_u:
            if u.get("id") == unknown_id:
                u["resolution_assumption_id"] = next_id
    return updated_u, updated_a


def validate_dp01_choice(new_answer: str, frame_catalog: Any | None = None) -> dict[str, str]:
    """Validate a DP-01 skill answer and return known skill->cluster mapping (empty for none_of_these)."""
    choice = new_answer.strip()
    if not choice:
        raise ValueError("DP-01 answer must not be blank")
    if choice == "none_of_these":
        return {}
    catalog = frame_catalog or app_ports.get_frame_catalog()
    clusters = {
        str(a["skill_id"]): str(a.get("cluster_id") or "")
        for a in catalog.load_domain_archetypes()["archetypes"]
    }
    if choice not in clusters:
        raise ValueError(f"{choice!r} is not a known domain skill")
    return clusters


def write_re_derived_passport(workspace_root: Path, passport: Mapping[str, Any]) -> None:
    """Persist a validated re-derived passport through the single `project_passport` writer (S02.1)."""
    from architect_framework.application.stages.stage0_probe import write_project_passport

    write_project_passport(workspace_root, passport)


def _re_derive_dp01_fields(
    passport: dict[str, Any],
    *,
    new_answer: str,
    unknowns: list[dict[str, Any]],
    assumptions: list[dict[str, Any]],
    subject_sha256: str,
    frame_catalog: Any | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    choice = new_answer.strip()
    clusters = validate_dp01_choice(new_answer, frame_catalog)
    decisions = list(passport.get("decisions") or [])
    if choice == "none_of_these":
        passport["primary"] = None
        passport["skills"] = []
        passport["decision"] = {
            "choice": "abstain",
            "verified": True,
            "origin": "human",
            "confidence": 1.0,
            "rail": "human_gate",
        }
        decisions.append(
            build_decision_record(
                decision_point="DP-01",
                choice="abstain",
                verified=True,
                origin="human",
                confidence=1.0,
                rail="human_gate",
                catalog_sha256=str((passport.get("catalog") or {}).get("sha256") or ""),
                source_snapshot_sha256=str(passport.get("source_snapshot_sha256") or ""),
                recorded_by="human",
            )
        )
        passport["decisions"] = decisions
        if any(u.get("id") == "UNK-DP01-PRIMARY" for u in unknowns):
            return _append_resolved_assumption(
                unknowns,
                assumptions,
                unknown_id="UNK-DP01-PRIMARY",
                value="abstain",
                reason="Explicit none_of_these choice on DP-01",
                subject_sha256=subject_sha256,
                question_id="DP-01-CLARIFICATION",
            )
        return unknowns, assumptions

    prior = {str(s["skill_id"]): s for s in passport.get("skills") or [] if isinstance(s, Mapping)}
    ordered = [choice] + [k for k in prior if k != choice][:4]
    passport["primary"] = choice
    passport["skills"] = [
        {
            "skill_id": key,
            "rank": pos,
            "role": "primary" if pos == 1 else "supporting",
            "cluster": clusters.get(key, str((prior.get(key) or {}).get("cluster") or "")),
            "origin": "human",
            "evidence": list((prior.get(key) or {}).get("evidence") or []),
        }
        for pos, key in enumerate(ordered, start=1)
    ]
    passport["decision"] = {
        "choice": "pass",
        "verified": True,
        "origin": "human",
        "confidence": 1.0,
        "rail": "human_gate",
    }
    decisions.append(
        build_decision_record(
            decision_point="DP-01",
            choice=choice,
            verified=True,
            origin="human",
            confidence=1.0,
            rail="human_gate",
            catalog_sha256=str((passport.get("catalog") or {}).get("sha256") or ""),
            source_snapshot_sha256=str(passport.get("source_snapshot_sha256") or ""),
            recorded_by="human",
        )
    )
    passport["decisions"] = decisions
    for u in unknowns:
        if u.get("id") == "UNK-DP01-PRIMARY":
            u["resolved"] = True
    return unknowns, assumptions


def re_derive_dependent_passport_fields(
    workspace_root: Path,
    *,
    question_id: str,
    new_answer: str,
    invalidated_ids: Sequence[str] = (),
    subject_sha256: str = "",
    contracts_repo: Any | None = None,
    frame_catalog: Any | None = None,
    write: bool = True,
) -> dict[str, Any] | None:
    """Re-derive only the passport fields dependent on ``question_id`` and ``invalidated_ids`` (S03.0, AC2)."""
    passport_path = layout_for(workspace_root).path("project_passport")
    if not passport_path.is_file():
        if question_id == "DP-01-CLARIFICATION":
            validate_dp01_choice(new_answer, frame_catalog)
        return None
    try:
        loaded = json.loads(passport_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-STAGE-PRECONDITION-FAILED", f"project passport unreadable: {exc}") from exc
    if not isinstance(loaded, dict):
        raise SchemaError("ERR-STAGE-PRECONDITION-FAILED", "project passport must be a JSON object")

    passport = dict(loaded)
    affected_qids = {question_id, *(str(i) for i in invalidated_ids)}
    affected_unknown_ids = {qid for qid in affected_qids if qid.startswith("UNK-")}
    if "contexts" in affected_qids:
        affected_unknown_ids.add("UNK-STAGE0-CONTEXTS")
    if "DP-01-CLARIFICATION" in affected_qids:
        affected_unknown_ids.add("UNK-DP01-PRIMARY")
    for item in passport.get("assumptions") or ():
        if isinstance(item, Mapping) and (item.get("provenance") or {}).get("question_id") in affected_qids:
            if item.get("unknown_id"):
                affected_unknown_ids.add(str(item["unknown_id"]))

    kept_assumptions = [
        dict(a)
        for a in (passport.get("assumptions") or ())
        if isinstance(a, Mapping)
        and str(a.get("unknown_id") or "") not in affected_unknown_ids
        and (a.get("provenance") or {}).get("question_id") not in affected_qids
    ]
    updated_unknowns: list[dict[str, Any]] = []
    for item in passport.get("unknowns") or ():
        if not isinstance(item, Mapping):
            continue
        entry = dict(item)
        if str(entry.get("id") or "") in affected_unknown_ids:
            entry["resolved"] = False
            entry.pop("resolution_assumption_id", None)
        updated_unknowns.append(entry)

    if question_id == "contexts":
        if new_answer.strip() and any(u.get("id") == "UNK-STAGE0-CONTEXTS" for u in updated_unknowns):
            updated_unknowns, kept_assumptions = _append_resolved_assumption(
                updated_unknowns,
                kept_assumptions,
                unknown_id="UNK-STAGE0-CONTEXTS",
                value=new_answer,
                reason="Explicit bounded contexts clarification",
                subject_sha256=subject_sha256,
                question_id="contexts",
            )
    elif question_id == "DP-01-CLARIFICATION":
        if new_answer.strip():
            updated_unknowns, kept_assumptions = _re_derive_dp01_fields(
                passport,
                new_answer=new_answer,
                unknowns=updated_unknowns,
                assumptions=kept_assumptions,
                subject_sha256=subject_sha256,
                frame_catalog=frame_catalog,
            )
    else:
        if new_answer.strip() and any(u.get("id") == question_id for u in updated_unknowns):
            updated_unknowns, kept_assumptions = _append_resolved_assumption(
                updated_unknowns,
                kept_assumptions,
                unknown_id=question_id,
                value=new_answer,
                reason="Explicit clarification of load-bearing unknown",
                subject_sha256=subject_sha256,
                question_id=question_id,
            )

    passport["unknowns"] = updated_unknowns
    passport["assumptions"] = kept_assumptions
    if contracts_repo is not None and hasattr(contracts_repo, "violations_against"):
        violations = list(contracts_repo.violations_against(PASSPORT_SCHEMA_REF, passport))
        if violations:
            raise SchemaError("ERR-STAGE-PRECONDITION-FAILED", f"re-derived passport invalid: {'; '.join(violations)}")
    if write:
        write_re_derived_passport(workspace_root, passport)
    return passport
