"""CLI verify and change-loop helpers (S08.3, S08.6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from architect_framework.application.documents.disk_sync import inspect_disk_vs_head
from architect_framework.application.read_models.user_view import build_user_view
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import AafError
from architect_framework.interfaces.bootstrap import contract_repo_for, install_run_key_if_present, run_key_store_for, verify_gate


def verify_command(
    workspace: Path,
    *,
    receipt_id: str | None = None,
    emit: Callable[[Any], None],
    failure: Callable[[AafError], dict[str, Any]],
) -> int:
    """`verify`: run the Stage 4 gate and check the active or superseded completion receipt, writing nothing (S08.3, S08.6)."""
    if not workspace.is_dir():
        emit(failure(AafError("ERR-WORKSPACE-NOT-A-PROJECT", f"{workspace} is not a folder")))
        return 2
    try:
        install_run_key_if_present(run_key_store_for(workspace))
        if receipt_id is None or not layout_for(workspace).aaf_dir.is_dir():
            report = verify_gate(workspace, None)
        else:
            report = verify_gate(workspace, None, receipt_id=receipt_id)
    except AafError as exc:
        emit(failure(exc))
        return 2
    receipt = dict(report["receipt"])
    disk_sync = inspect_disk_vs_head(workspace)
    if receipt.get("status") == "MISSING" and "verdict" not in receipt:
        receipt["verdict"] = "NO_RECEIPT"
    verified = report["status"] == "PASS" and receipt.get("status") == "VERIFIED" and not disk_sync.has_differences
    verdict = "VERIFIED" if verified else ("STALE" if disk_sync.has_differences else str(receipt.get("verdict") or "NOT_VERIFIED"))
    gate = {key: value for key, value in report.items() if key != "receipt"}
    plugin_root = Path(__file__).resolve().parents[3]
    payload: dict[str, Any] = {
        "status": "VERIFIED" if verified else "NOT_VERIFIED",
        "verdict": verdict,
        "verified": verified,
        "gate": gate,
        "receipt": receipt,
        "head_vs_disk": disk_sync.to_dict(),
        "user_view": build_user_view(workspace, plugin_root),
    }
    for extra in ("field", "tampered_fields", "changed_paths"):
        if receipt.get(extra):
            payload[extra] = receipt[extra]
    if disk_sync.has_differences:
        payload["changed_paths"] = sorted(set(payload.get("changed_paths") or ()) | set(disk_sync.changed_paths))
    emit(payload)
    return 0 if verified else 1


def repair_command(
    workspace: Path,
    *,
    emit: Callable[[Any], None],
    idempotency_key: str | None = None,
    control_mode: bool = False,
) -> int:
    """Run offline state repair without constructing a server; supports both `repair` and `control repair` (S07.3)."""
    from architect_framework.application.kernel.idempotency import run_idempotent
    from architect_framework.application.kernel.state_repair import read_state_json, repair_with_ports
    from architect_framework.application.orchestrator import ActionEnvelope

    contract_repo = contract_repo_for(Path(__file__).resolve().parents[3])

    def _run() -> dict[str, Any]:
        repaired = repair_with_ports(workspace, contract_repo)
        if not control_mode:
            return {"status": "SUCCESS", "action": "repair", **repaired}
        state_doc = read_state_json(layout_for(workspace).path("pipeline_state"), "pipeline_state") or {}
        state = str(state_doc.get("current_state") or "UNINITIALIZED")
        return {
            "status": "SUCCESS",
            "control_action": "repair",
            "state": state,
            "state_version": int(state_doc.get("state_revision") or 0),
            "run_id": state_doc.get("run_id"),
            "action": ActionEnvelope(action="WAIT", stage=state, details={"control_action": "repair"}).to_dict(),
            **repaired,
        }

    op = "cli:control:repair" if control_mode else "cli:repair"
    payload = run_idempotent(workspace, op, {"action": "repair"}, idempotency_key, _run)
    if "user_view" not in payload:
        payload = {**payload, "user_view": build_user_view(workspace, Path(__file__).resolve().parents[3])}
    emit(payload)
    return 0
