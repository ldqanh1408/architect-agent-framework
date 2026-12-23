"""One gate per stage, recomputed from the files on disk (decision D-26, task M12-04).

``stage_gate`` never trusts a cached result or anything a caller says: it reads the artifacts the stage must leave
behind and answers whether the run may advance. A refusal carries an error-catalog code, so the person is shown what
to do next (``recovery_for``). ``gate_verdict`` is the typed form of the same answer.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from architect_framework.application.stages.repair_impact import pending_pages
from architect_framework.application.stages.stage3_wave import authored_pages
from architect_framework.application.stages.stage4_lineage import BLOCKING
from architect_framework.domain.models.stage_outcome import GateVerdict

if TYPE_CHECKING:
    from architect_framework.application.stages.stage_runner import StageExecutionService

PRECONDITION = "ERR-STAGE-PRECONDITION-FAILED"
EVIDENCE = "ERR-STAGE-EVIDENCE-BLOCKED"
CRITIC_MISSING = "ERR-CRITIC-RESULT-MISSING"


def _answer(stage: str, allowed: bool, code: str, passing: str, failing: str, **extra: Any) -> dict[str, Any]:
    return {
        "allowed": allowed,
        "stage": stage,
        "code": None if allowed else code,
        "reason": passing if allowed else failing,
        **extra,
    }


def _stage0(runner: StageExecutionService) -> dict[str, Any]:
    inventory = runner._read_json(runner.layout.rel("source_inventory"))
    snapshot = runner._read_json(runner.layout.rel("source_snapshot"))
    if not inventory or not snapshot:
        return _answer(
            "stage0", False, PRECONDITION, "persisted Stage 0 inventory/snapshot exist", "Stage 0 artifacts are missing"
        )
    passport = runner._read_json(runner.layout.rel("project_passport"))
    if isinstance(passport, Mapping):
        unresolved = [
            u.get("id")
            for u in (passport.get("unknowns") or [])
            if isinstance(u, Mapping) and u.get("load_bearing", True) and not u.get("resolved")
        ]
        if unresolved:
            return _answer(
                "stage0",
                False,
                PRECONDITION,
                "",
                f"unresolved load-bearing unknown(s) remain without an explicit assumption: {', '.join(str(x) for x in unresolved)}",
            )
    return _answer(
        "stage0", True, PRECONDITION, "persisted Stage 0 inventory/snapshot exist", "Stage 0 artifacts are missing"
    )


def _stage1(runner: StageExecutionService) -> dict[str, Any]:
    inventory = runner._read_json(runner.layout.rel("source_inventory"))
    if inventory is None:
        return _answer(
            "stage1", False, PRECONDITION, "", "source-inventory.json is missing; Stage 1 cannot run or advance"
        )
    coverage = runner._read_json(runner.layout.rel("coverage_ledger")) or {}
    units = runner._read_json(runner.layout.rel("source_units"))
    source_count = int(inventory.get("source_count") or len(inventory.get("files") or []))
    unit_count = len(units) if isinstance(units, list) else 0
    audit_passed = runner.audit.state()["status"] == "ACCEPTED"
    allowed = audit_passed and coverage.get("status") == "PASS" and unit_count > 0
    return _answer(
        "stage1",
        allowed,
        EVIDENCE,
        "persisted Stage 1 evidence is audited and covered",
        f"persisted Stage 1 evidence is not accepted: audit_passed={audit_passed}, "
        f"coverage_status={coverage.get('status')}, source_unit_count={unit_count}, source_count={source_count}",
        audit_passed=audit_passed,
        coverage_status=coverage.get("status"),
        source_unit_count=unit_count,
    )


def _stage2(runner: StageExecutionService) -> dict[str, Any]:
    preview = runner._read_json(runner.layout.rel("tree_preview"))
    nodes = preview.get("nodes") if isinstance(preview, dict) else None
    allowed = isinstance(nodes, list) and bool(nodes)
    return _answer(
        "stage2",
        allowed,
        PRECONDITION,
        "the tree preview exists and plans pages",
        "the tree preview is missing or plans no page",
    )


def planned_pages_missing(runner: StageExecutionService) -> list[str]:
    preview = runner._read_json(runner.layout.rel("tree_preview")) or {}
    planned = [str(n["path"]) for n in preview.get("nodes") or [] if isinstance(n, Mapping) and n.get("path")]
    done = authored_pages(runner.workspace_root, planned)
    missing = [path for path in planned if path not in done]
    # Pages a repair or the critic reopened are authored again, and only those (M4-05, M4-06).
    return missing + [path for path in pending_pages(runner.workspace_root) if path not in missing]


def _stage3(runner: StageExecutionService) -> dict[str, Any]:
    if runner._read_json(runner.layout.rel("tree_preview")) is None:
        return _answer("stage3", False, PRECONDITION, "", "the tree preview is missing; no page is planned")
    missing = planned_pages_missing(runner)
    return _answer(
        "stage3",
        not missing,
        EVIDENCE,
        "every planned page is authored",
        f"{len(missing)} planned page(s) are not authored: {', '.join(missing[:5])}",
        missing_pages=missing,
    )


def _stage4(runner: StageExecutionService) -> dict[str, Any]:
    state = str(runner.critic.status().get("state"))
    if state in BLOCKING:
        code, reason = BLOCKING[state]
        return _answer("stage4", False, code, "", reason, critic_state=state)
    allowed = state not in ("NEEDS_CRITIC",)
    return _answer(
        "stage4",
        allowed,
        CRITIC_MISSING,
        "the critic has no open finding",
        "the critic has not judged the pages yet",
        critic_state=state,
    )


_GATES = {"stage0": _stage0, "stage1": _stage1, "stage2": _stage2, "stage3": _stage3, "stage4": _stage4}


def stage_gate(runner: StageExecutionService, stage: str) -> dict[str, Any]:
    """The gate of ``stage`` as a dictionary (``allowed``, ``stage``, ``code``, ``reason`` and stage facts)."""
    gate = _GATES.get(stage)
    if gate is None:
        return {"allowed": False, "stage": stage, "code": PRECONDITION, "reason": f"no gate is defined for {stage}"}
    return gate(runner)


def gate_verdict(answer: dict[str, Any]) -> GateVerdict:
    """The typed form of a ``stage_gate`` answer."""
    if answer["allowed"]:
        return GateVerdict(True)
    return GateVerdict(False, (str(answer["reason"]),), answer.get("code"))
