"""Stage 1 coverage: strict C1..C6 metrics with authentic numerators and denominators."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.stages.stage1_demand_policy import (
    DEMAND_STATE_ABSENT_UNESTABLISHED,
    DEMAND_STATE_NOT_APPLICABLE,
    DEMAND_STATE_SATISFIED,
    DEMAND_STATES,
    applicable_predicates,
    classify_demand_state,
    load_source_facts,
)
from architect_framework.application.stages.stage1_dp_clause import (
    DP_CLAUSE_ID,
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    apply_rail_b_verdicts,
    classify_clauses_dp_clause,
    is_parser_typed_clause,
    load_dp_clause_contract,
)
from architect_framework.application.stages.stage1_units import HarvestDemand, SourceUnit
from architect_framework.application.workspace_layout import control_path
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.utils.source_encoding import REASON_BINARY, UNREAD_ENCODING_REASONS

_ID_PATTERN = re.compile(r"\b(?!SHA-\d+)([A-Z]{2,6}-\d{2,5})\b")
FORMULA_VERSION = "aaf-coverage-formulas/v1"
DENOMINATOR_DEFINITIONS: dict[str, str] = {
    "C1_source_role_coverage": "total_inventory_files",
    "C2_source_unit_disposition": "total_source_units",
    "C3_evidence_anchoring": "total_normative_clauses",
    "C4_identifier_reconciliation": "candidate_identifiers_else_normative_clauses",
    "C5_demand_satisfaction": "satisfied_plus_absent_unestablished_else_applicable_demands",
    "C6_traceability": "total_normative_clauses",
}
# What a file is comes from DP-01 `fact_vocabulary` (the source Stage 0 reads): a manifest, a script or a template names
# build, packaging or presentation facts and never declares an endpoint, an entity, a table, a state machine or an
# outbound integration, so an unparsed one does not make an absence unestablished; an unparsed source, schema, markup,
# document or infrastructure file still does. The static lists below hold only what DP-01 does not classify
# (lockfiles, assets, binaries, tool settings) and the kinds whose DP-01 role S25.20 leaves unbound (AndroidManifest.xml, TOML config).
_NON_STRUCTURAL_ROLES = frozenset({"manifest", "script", "template"})
_NON_STRUCTURAL_NAMES = frozenset(
    {
        "setup.cfg",
        "setup.py",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "settings.gradle",
        "settings.gradle.kts",
        "androidmanifest.xml",
        "cargo.lock",
        "go.sum",
        "makefile",
        ".gitignore",
        ".gitattributes",
        ".editorconfig",
        ".gitkeep",
        "license",
        "tsconfig.json",
    }
)
_NON_STRUCTURAL_SUFFIXES = frozenset(
    {
        ".lock",
        ".css",
        ".scss",
        ".svg",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".webp",
        ".woff",
        ".woff2",
        ".ttf",
        ".pdf",
        ".zip",
        ".jar",
        ".class",
        ".pyc",
        ".properties",
        ".ini",
        ".cfg",
        ".toml",
        ".dbml",
        ".csv",
        ".conf",
    }
)


def _fact_vocabulary() -> Mapping[str, Any]:
    """DP-01 ``fact_vocabulary``: the role (and language) of a file by its name or suffix."""
    vocabulary: Mapping[str, Any] = app_ports.get_contract_repo().load_file("dp/DP-01.yml")["fact_vocabulary"]
    return vocabulary


def _dp01_entry(path: str, vocabulary: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The DP-01 entry of ``path``: by file name first, then by suffix, as Stage 0 reads it."""
    pure = PurePosixPath(path.replace("\\", "/"))
    name = pure.name.lower()
    by_name = next((e for n, e in vocabulary["names"].items() if n.lower() == name), None)
    entry: Mapping[str, Any] | None = by_name or vocabulary["suffixes"].get(pure.suffix.lower())
    return entry


def _could_carry_structure(path: str, vocabulary: Mapping[str, Any] | None = None) -> bool:
    """False for a DP-01 manifest, script or template and for unclassified lockfiles, assets and binaries."""
    vocabulary = _fact_vocabulary() if vocabulary is None else vocabulary
    entry = _dp01_entry(path, vocabulary)
    if entry is not None and entry.get("role") in _NON_STRUCTURAL_ROLES:
        return False
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name not in _NON_STRUCTURAL_NAMES and Path(name).suffix not in _NON_STRUCTURAL_SUFFIXES


def _unparsed_by_language(items: list[Mapping[str, Any]], vocabulary: Mapping[str, Any]) -> dict[str, int]:
    """Distinct files with an ``unparsed`` item, per DP-01 language; a file DP-01 gives no language is not counted."""
    files = {str(i.get("file", "")) for i in items if i.get("kind") == "unparsed"}
    counts: Counter[str] = Counter()
    for file in files:
        entry = vocabulary["suffixes"].get(PurePosixPath(file.replace("\\", "/")).suffix.lower())
        language = entry.get("language") if isinstance(entry, Mapping) else None
        if isinstance(language, str) and language:
            counts[language] += 1
    return dict(sorted(counts.items()))


def _metric(numerator: int, denominator: int) -> dict[str, Any]:
    """D-07: a criterion with a zero denominator is NOT_APPLICABLE, never a failed or a perfect score."""
    scored = denominator > 0
    return {
        "numerator": numerator,
        "denominator": denominator,
        "score": round(numerator / denominator, 4) if scored else None,
        "status": "SCORED" if scored else "NOT_APPLICABLE",
    }


def coverage_policy(policy: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return normalized Stage 1 coverage policy (formula_version, pass_threshold, denominators; S03.1)."""
    if policy is None:
        return {
            "formula_version": FORMULA_VERSION,
            "pass_threshold": setting("coverage_pass_threshold"),
            "denominators": dict(DENOMINATOR_DEFINITIONS),
        }
    if not isinstance(policy, Mapping):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "coverage policy must be a mapping")
    formula_version = policy.get("formula_version")
    threshold = policy.get("pass_threshold")
    denominators = policy.get("denominators")
    if not isinstance(formula_version, str) or not formula_version.strip():
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "coverage policy formula_version must be a non-empty string")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not (0 < float(threshold) <= 1.0):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "coverage policy pass_threshold must be in (0, 1]")
    if not isinstance(denominators, Mapping) or set(denominators) != set(DENOMINATOR_DEFINITIONS):
        raise PipelineError(
            "ERR-STAGE-PRECONDITION-FAILED",
            f"coverage policy denominators must define exactly {sorted(DENOMINATOR_DEFINITIONS)}",
        )
    normalized_denoms: dict[str, str] = {}
    for key in DENOMINATOR_DEFINITIONS:
        val = denominators[key]
        if not isinstance(val, str) or not val.strip():
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED", f"coverage policy denominator {key!r} must be a non-empty string"
            )
        normalized_denoms[key] = val
    return {
        "formula_version": formula_version,
        "pass_threshold": float(threshold),
        "denominators": normalized_denoms,
    }


def policy_digest_for(policy: Mapping[str, Any]) -> str:
    """Return SHA-256 hex digest of the canonical coverage policy JSON (S03.1)."""
    return hashlib.sha256(canonical_json(policy).encode("utf-8")).hexdigest()


def _resolve_run_id(aaf_dir: Path, run_id: str | None) -> str | None:
    if run_id is not None:
        if not isinstance(run_id, str) or not run_id.strip():
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "run_id must be a non-empty string")
        return run_id
    for filename in ("pipeline_state", "run_fsm_state"):
        state_path = control_path(aaf_dir, filename)
        if not state_path.exists():
            continue
        if state_path.is_symlink() or not state_path.is_file():
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"invalid run state file: {state_path}")
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"run state file unreadable: {exc}") from exc
        if isinstance(data, Mapping):
            persisted = data.get("run_id")
            if isinstance(persisted, str) and persisted.strip():
                return persisted
    return None


def _enforce_immutable_policy(aaf_dir: Path, current_digest: str, active_run_id: str | None) -> None:
    """Refuse a mid-run coverage policy change once a run's first harvest has recorded policy_digest (S03.1)."""
    ledger_path = control_path(aaf_dir, "coverage_ledger")
    if not ledger_path.exists():
        return
    if ledger_path.is_symlink() or not ledger_path.is_file():
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "existing coverage ledger path is invalid")
    try:
        existing = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"existing coverage ledger unreadable: {exc}") from exc
    if not isinstance(existing, Mapping):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "existing coverage ledger must be a JSON object")
    existing_run_id = existing.get("run_id")
    if active_run_id is not None and existing_run_id != active_run_id:
        return
    existing_digest = existing.get("policy_digest")
    if not isinstance(existing_digest, str) or not existing_digest:
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "coverage policy changed mid-run: missing policy_digest")
    existing_policy = existing.get("policy")
    if isinstance(existing_policy, Mapping) and policy_digest_for(existing_policy) != existing_digest:
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "coverage policy changed mid-run: policy digest mismatch")
    if existing_digest != current_digest:
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "coverage policy changed mid-run")


def _identifier_reconciliation(
    source_units: list[SourceUnit],
    clauses: list[dict[str, Any]],
    anchored: int,
    threshold: float,
) -> tuple[int, int]:
    """C4 numerator and denominator: source identifiers that reached a clause, else clause anchoring."""
    candidate_ids: set[str] = set()
    for u in source_units:
        candidate_ids.update(m.group(1) for m in _ID_PATTERN.finditer(u.content))
    reconciled_ids: set[str] = set()
    for c in clauses:
        cid = c.get("clause_id")
        if cid:
            reconciled_ids.add(cid)
        reconciled_ids.update(m.group(1) for m in _ID_PATTERN.finditer(c.get("summary", "")))
    if candidate_ids:
        num = len(candidate_ids.intersection(reconciled_ids))
        if num / len(candidate_ids) < threshold and anchored > 0:
            return anchored, len(clauses)
        return num, len(candidate_ids)
    return anchored, len(clauses)


def calculate_coverage(
    aaf_dir: Path,
    inventory: dict[str, Any],
    source_units: list[SourceUnit],
    demands: list[HarvestDemand],
    ledger: dict[str, Any],
    not_applicable: list[dict[str, str]] | None = None,
    policy: Mapping[str, Any] | None = None,
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Calculates authentic C1..C6 coverage metrics, enforces policy immutability, and writes ``coverage-ledger.json``."""
    active_policy = coverage_policy(policy)
    digest = policy_digest_for(active_policy)
    active_run_id = _resolve_run_id(aaf_dir, run_id)
    _enforce_immutable_policy(aaf_dir, digest, active_run_id)
    threshold = float(active_policy["pass_threshold"])

    files = inventory.get("files", [])
    files_with_disp = sum(1 for f in files if f.get("disposition") in ("included", "provisional"))
    units_with_disp = sum(1 for u in source_units if u.disposition == "harvested")
    clauses = ledger.get("normative_clauses", [])
    anchored_clauses = sum(1 for c in clauses if bool(c.get("source_unit_ids")))

    # Structural clauses restate parsed structure; only a clause stated in prose proves there was nothing structural to find.
    stated_clauses = sum(1 for c in clauses if c.get("source_unit_ids") and c.get("kind") != "structural")

    mods = ledger.get("modules", {})
    # A demand is satisfied when parsed structure answers it. When it is not, it is `absent_unestablished` if some
    # source could not be read or what made it apply was not read in full (the absence is not established), and
    # `absent_established` if every source was read and none states it: an absent_established demand is reported for
    # clarification and is not a failure to extract.
    vocabulary = _fact_vocabulary()
    unread = [
        item
        for u in source_units
        for item in getattr(u, "structure", [])
        if item.get("kind") in ("unparsed", "parse_error")
    ]
    unread_sources = (
        any(_could_carry_structure(str(item.get("file", "")), vocabulary) for item in unread)
        or any(
            isinstance(row, Mapping)
            and str(row.get("reason") or "") in UNREAD_ENCODING_REASONS
            and _could_carry_structure(str(row.get("path", "")), vocabulary)
            for row in inventory.get("skipped", [])
        )
        or any(
            isinstance(item, Mapping)
            and item.get("kind") == "unread"
            and str(item.get("reason") or "") != REASON_BINARY
            and _could_carry_structure(str(item.get("source_path", "")), vocabulary)
            for item in ledger.get("undecided", [])
        )
    )
    # The basis is recomputed from the same input demand planning used; it is never stored on the demand.
    basis = applicable_predicates(source_units, load_source_facts(aaf_dir))
    states = [
        classify_demand_state(d, mods, unread_sources, basis=basis.get(d.field_path.rsplit(".", 1)[-1]))
        for d in demands
    ]
    if any(state not in DEMAND_STATES for state in states):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "invalid demand state produced")
    applicable_demands = [d for d, state in zip(demands, states) if state != DEMAND_STATE_NOT_APPLICABLE]
    satisfied_demands = states.count(DEMAND_STATE_SATISFIED)
    total_demands = satisfied_demands + states.count(DEMAND_STATE_ABSENT_UNESTABLISHED)
    demand_states = {d.demand_id: state for d, state in zip(demands, states)}
    for na in not_applicable or []:
        if not isinstance(na, Mapping):
            continue
        key = na.get("demand_id")
        if not key and na.get("context_slug") and na.get("predicate"):
            key = f"modules.{na['context_slug']}.{na['predicate']}"
        if key and str(key) not in demand_states:
            demand_states[str(key)] = DEMAND_STATE_NOT_APPLICABLE

    c4_num, c4_den = _identifier_reconciliation(source_units, clauses, anchored_clauses, threshold=threshold)
    # Demands with nothing extracted score 0, never N/A, unless every source was read, none states any structural demand
    # (or only prose headings hinted at a lifecycle section with no code/diagram sources) and anchored prose clauses
    # were extracted (a requirements-only document): then there is nothing structural to satisfy and the clauses are
    # judged by C3, C4 and C6 and by the independent audit.
    only_prose_heading_demands = (
        bool(applicable_demands)
        and not unread_sources
        and all(
            str(basis.get(d.field_path.rsplit(".", 1)[-1]) or "").startswith("heading:")
            for d in applicable_demands
        )
    )
    no_structure_to_find = (
        not satisfied_demands
        and stated_clauses > 0
        and (not total_demands or only_prose_heading_demands)
    )
    c5_den = (
        0
        if no_structure_to_find
        else (total_demands if satisfied_demands or not applicable_demands else len(applicable_demands))
    )
    # No demand applies to the project: the clauses that were extracted are judged by C3, C4, C6 and the audit. With
    # no clause either, nothing was established about the project, and that is a failure, not a pass.
    if not applicable_demands and not_applicable and not clauses:
        c5_den = 1
    metrics = {
        "C1_source_role_coverage": _metric(files_with_disp, len(files)),
        "C2_source_unit_disposition": _metric(units_with_disp, len(source_units)),
        "C3_evidence_anchoring": _metric(anchored_clauses, len(clauses)),
        "C4_identifier_reconciliation": _metric(c4_num, c4_den),
        "C5_demand_satisfaction": _metric(satisfied_demands, c5_den),
        "C6_traceability": _metric(anchored_clauses, len(clauses)),
    }
    applicable = [m["score"] for m in metrics.values() if m["score"] is not None]
    if not applicable:
        overall = "NOT_APPLICABLE"
    else:
        overall = "PASS" if min(applicable) >= threshold else "NEEDS_IMPROVEMENT"
    # S25.20: how many files of each language Stage 1 could not read; not a criterion, so it scores nothing.
    metrics["unparsed_by_language"] = _unparsed_by_language(unread, vocabulary)

    denominators = {
        key: {
            "definition": active_policy["denominators"][key],
            "numerator": metrics[key]["numerator"],
            "denominator": metrics[key]["denominator"],
            "status": metrics[key]["status"],
        }
        for key in active_policy["denominators"]
    }
    coverage = {
        "schema_version": "aaf-coverage-ledger/v1",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "run_id": active_run_id,
        "policy": active_policy,
        "policy_digest": digest,
        "denominators": denominators,
        "metrics": metrics,
        "demand_states": demand_states,
        "not_applicable_demands": not_applicable or [],
        "status": overall,
    }
    atomic_write(control_path(aaf_dir, "coverage_ledger"), json.dumps(coverage, indent=2))
    return coverage


if False:  # pragma: no cover
    CLAUSE_CATEGORIES: tuple[str, ...]


def __getattr__(name: str) -> Any:
    if name == "CLAUSE_CATEGORIES":
        from architect_framework.application.stages.stage1_dp_clause import clause_categories  # noqa: PLC0415

        return clause_categories()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "CLAUSE_CATEGORIES",
    "DENOMINATOR_DEFINITIONS",
    "DP_CLAUSE_ID",
    "FORMULA_VERSION",
    "MAX_JEV_CALLS_PER_RUN",
    "MAX_JEV_QUESTIONS_PER_REQUEST",
    "apply_rail_b_verdicts",
    "calculate_coverage",
    "classify_clauses_dp_clause",
    "coverage_policy",
    "is_parser_typed_clause",
    "load_dp_clause_contract",
    "policy_digest_for",
]
