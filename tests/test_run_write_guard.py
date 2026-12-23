"""P06-41: Direct page write run guard, marker-none doctor warning, and editor-write resume (SPEC_05 S05.6, SPEC_18 S18.5, SPEC_22 S22.4)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.read_models import user_view as uv
from architect_framework.application.stages.stage3_wave import authored_pages
from architect_framework.application.stages.stage3_wave_audit import (
    WAVE_BLOCK_MARKER,
    audit_active_wave,
    capture_wave_audit_baseline,
    check_stage3_wave_audit,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.interfaces import harness_install
from architect_framework.interfaces import hook_protocol as hp
from architect_framework.interfaces import hooks
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.test_error_words import s185_violations
from tests.test_user_view import FIELDS, forbidden

ROOT = Path(__file__).resolve().parents[1]
JOB = "wave-1-job-0"
PLAIN_GUARD_MSG = "A run is writing these pages. Wait for it, or say *stop*."
RESUME_KEEP_PHRASE = "say resume to keep your edits; they are checked again before the run ends"


def _init_ws(tmp_path: Path, state: str | None = None) -> Path:
    (tmp_path / "architecture").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".aaf").mkdir(parents=True, exist_ok=True)
    if state is not None:
        (tmp_path / ".aaf" / "pipeline-state.json").write_text(
            json.dumps({"state": state, "current_state": state, "state_revision": 4, "run_id": "run-guard-1"}),
            encoding="utf-8",
        )
    return tmp_path


def _give_lease(ws: Path, scopes: list[str], *, expired: bool = False) -> None:
    expiry = time.time() - 60 if expired else time.time() + 3600
    (ws / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {JOB: {"status": "active", "expires_at": expiry, "signature": "sig-1"}}}),
        encoding="utf-8",
    )
    folder = ws / ".aaf" / "jobs" / JOB
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "task_envelope.json").write_text(json.dumps({"write_scopes": scopes}), encoding="utf-8")


def _hook_payload(harness: str, ws: Path, tool: str, tool_input: dict[str, Any], *, worker: bool = False) -> str:
    if harness == "dsh":
        agent: dict[str, Any] = {"id": "worker-1", "origin": "subagent", "delegationDepth": 1} if worker else {"id": "leader-1"}
        return json.dumps({"name": tool, "arguments": tool_input, "sessionId": "s-dsh", "cwd": str(ws), "agent": agent})
    payload: dict[str, Any] = {
        "session_id": "s-cc",
        "cwd": str(ws),
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input,
    }
    if worker:
        payload.update(agent_id="agent-1", agent_type="general-purpose")
    return json.dumps(payload)


def _extract_decision(harness: str, out: hp.Output) -> tuple[str, str, str]:
    doc = json.loads(out.stdout)
    if harness == "dsh":
        assert out.code == 0
        return str(doc.get("decision") or ""), str(doc.get("policy_id") or ""), str(doc.get("reason") or "")
    inner = doc.get("hookSpecificOutput") or {}
    if inner.get("permissionDecision") == "deny":
        assert out.code == 2
        reason = str(inner.get("permissionDecisionReason") or "")
        for candidate in ("POL-RUN-GUARD", "POL-RUN-STOPPED", "POL-JOB-SCOPE", "POL-HOOK-UNJUDGEABLE"):
            if candidate in reason:
                return "deny", candidate, reason
        return "deny", "", reason
    assert out.code == 0
    return "allow", "", ""


def _make_dir_link(link_path: Path, target_dir: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target_dir), str(link_path))
    else:
        link_path.symlink_to(target_dir, target_is_directory=True)


def _remove_dir_link(link_path: Path) -> None:
    if not link_path.exists() and not link_path.is_symlink():
        return
    if os.name == "nt":
        os.rmdir(link_path)
    else:
        link_path.unlink()


@pytest.mark.parametrize("harness,write_tool,path_key,shell_tool", [
    ("claude", "Write", "file_path", "Bash"),
    ("dsh", "write", "path", "bash"),
])
@pytest.mark.parametrize("state", ["STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV"])
def test_run_guard_denies_leader_and_leaseless_sessions_both_harnesses(
    tmp_path: Path, harness: str, write_tool: str, path_key: str, shell_tool: str, state: str
) -> None:
    """AC1: POL-RUN-GUARD denies leader & lease-less writes to architecture/** with the plain S05.6 message."""
    ws = _init_ws(tmp_path, state)
    page = ws / "architecture" / "00-overview.md"
    page.write_text("# Original\n", encoding="utf-8")

    # 1) Leader file write denied with POL-RUN-GUARD and plain S05.6 message, file untouched.
    out = hooks.run_hook("pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "architecture/00-overview.md"}), workspace=ws, root=ROOT, budget_s=30.0)
    decision, policy, reason = _extract_decision(harness, out)
    assert (decision, policy) == ("deny", "POL-RUN-GUARD"), (harness, state, out)
    assert PLAIN_GUARD_MSG in reason, reason
    assert page.read_text(encoding="utf-8") == "# Original\n"

    # 2) Leader shell redirect into architecture/** also denied with POL-RUN-GUARD.
    out_sh = hooks.run_hook("pre-tool-use", harness, _hook_payload(harness, ws, shell_tool, {"command": "echo bad > architecture/00-overview.md"}), workspace=ws, root=ROOT, budget_s=30.0)
    decision_sh, policy_sh, reason_sh = _extract_decision(harness, out_sh)
    assert (decision_sh, policy_sh) == ("deny", "POL-RUN-GUARD"), (harness, state, out_sh)
    assert PLAIN_GUARD_MSG in reason_sh

    # 3) A session marked as subagent but holding NO active lease for architecture/** is also denied with POL-RUN-GUARD.
    out_nolease = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "architecture/00-overview.md"}, worker=True), workspace=ws, root=ROOT, budget_s=30.0
    )
    decision_nl, policy_nl, reason_nl = _extract_decision(harness, out_nolease)
    assert (decision_nl, policy_nl) == ("deny", "POL-RUN-GUARD"), (harness, state, out_nolease)
    assert PLAIN_GUARD_MSG in reason_nl

    # 4) Once an active lease covers architecture/00-overview.md, a worker IS allowed while the leader is STILL denied.
    _give_lease(ws, ["architecture/00-overview.md", f".aaf/jobs/{JOB}/"])
    out_worker = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "architecture/00-overview.md"}, worker=True), workspace=ws, root=ROOT, budget_s=30.0
    )
    assert _extract_decision(harness, out_worker)[0] == "allow", out_worker

    out_leader_again = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "architecture/00-overview.md"}, worker=False), workspace=ws, root=ROOT, budget_s=30.0
    )
    assert _extract_decision(harness, out_leader_again)[:2] == ("deny", "POL-RUN-GUARD")

    # 5) Leader write outside architecture/** is not blocked by POL-RUN-GUARD.
    out_other = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "docs/notes.md"}, worker=False), workspace=ws, root=ROOT, budget_s=30.0
    )
    assert _extract_decision(harness, out_other)[0] == "allow", out_other

    # 6) Corrupt/non-finite lease expiry during active run fails closed as POL-HOOK-UNJUDGEABLE.
    (ws / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {JOB: {"status": "active", "expires_at": True, "signature": "sig-1"}}}),
        encoding="utf-8",
    )
    out_bad = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "architecture/00-overview.md"}, worker=True), workspace=ws, root=ROOT, budget_s=30.0
    )
    assert "POL-HOOK-UNJUDGEABLE" in out_bad.stdout, out_bad


@pytest.mark.parametrize("harness,write_tool,path_key,shell_tool", [
    ("claude", "Write", "file_path", "Bash"),
    ("dsh", "write", "path", "bash"),
])
def test_run_guard_denies_case_variant_and_traversal_when_output_dir_exists(
    tmp_path: Path, harness: str, write_tool: str, path_key: str, shell_tool: str
) -> None:
    """F1: when workspace/architecture exists on disk, case-variant, .. traversal, and link paths into architecture/** are denied."""
    ws = _init_ws(tmp_path, "STAGE3_WAVE_AUTHORING")
    page = ws / "architecture" / "00-overview.md"
    page.write_text("# Original\n", encoding="utf-8")
    (ws / "architecture" / "sub").mkdir(parents=True, exist_ok=True)
    (ws / "architecture" / "sub" / "page.md").write_text("# Sub\n", encoding="utf-8")

    targets = ["docs/../architecture/00-overview.md"]
    if os.name == "nt":
        targets.extend([
            "ARCHITECTURE\\00-overview.md",
            f"{ws}\\Architecture\\sub\\page.md",
            "docs/..\\Architecture\\sub\\page.md",
        ])

    for target in targets:
        for worker in (False, True):
            out = hooks.run_hook(
                "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: target}, worker=worker),
                workspace=ws, root=ROOT, budget_s=30.0,
            )
            decision, policy, reason = _extract_decision(harness, out)
            assert (decision, policy) == ("deny", "POL-RUN-GUARD"), (harness, worker, target, out)
            assert PLAIN_GUARD_MSG in reason, reason

    # Shell redirect with .. traversal into architecture/** is also denied.
    out_sh = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, shell_tool, {"command": "echo bad > docs/../architecture/00-overview.md"}),
        workspace=ws, root=ROOT, budget_s=30.0,
    )
    assert _extract_decision(harness, out_sh)[:2] == ("deny", "POL-RUN-GUARD"), out_sh

    # STOPPED_BY_USER also denies the same case-variant and .. traversal targets with POL-RUN-STOPPED.
    (ws / ".aaf" / "pipeline-state.json").write_text(
        json.dumps({"state": "STOPPED_BY_USER", "current_state": "STOPPED_BY_USER", "state_revision": 5, "run_id": "run-guard-1"}),
        encoding="utf-8",
    )
    for target in targets:
        out_stop = hooks.run_hook(
            "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: target}),
            workspace=ws, root=ROOT, budget_s=30.0,
        )
        assert _extract_decision(harness, out_stop)[:2] == ("deny", "POL-RUN-STOPPED"), (harness, target, out_stop)

    # Junction/symlink from docs/arch_alias -> architecture must also deny in Stage 3.
    (ws / ".aaf" / "pipeline-state.json").write_text(
        json.dumps({"state": "STAGE3_WAVE_AUTHORING", "current_state": "STAGE3_WAVE_AUTHORING", "state_revision": 6, "run_id": "run-guard-1"}),
        encoding="utf-8",
    )
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    alias = ws / "docs" / "arch_alias"
    _make_dir_link(alias, ws / "architecture")
    try:
        out_link = hooks.run_hook(
            "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "docs/arch_alias/00-overview.md"}),
            workspace=ws, root=ROOT, budget_s=30.0,
        )
        assert _extract_decision(harness, out_link)[:2] == ("deny", "POL-RUN-GUARD"), (harness, out_link)
    finally:
        _remove_dir_link(alias)

    # Unnormalizable Windows device / drive-relative paths fail closed (POL-HOOK-UNJUDGEABLE).
    if os.name == "nt":
        for bad_target in ("\\\\.\\CON", "C:architecture\\00-overview.md"):
            out_un = hooks.run_hook(
                "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: bad_target}),
                workspace=ws, root=ROOT, budget_s=30.0,
            )
            assert _extract_decision(harness, out_un)[:2] == ("deny", "POL-HOOK-UNJUDGEABLE"), (harness, bad_target, out_un)

    # Outside architecture/** remains allowed for the leader.
    out_ok = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "docs/notes.md"}),
        workspace=ws, root=ROOT, budget_s=30.0,
    )
    assert _extract_decision(harness, out_ok)[0] == "allow", out_ok


@pytest.mark.parametrize("state", [
    None,
    "UNINITIALIZED",
    "STAGE0_PROBING",
    "STAGE0_AWAITING_CLARIFICATION",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "FINALIZED_DONE",
    "BLOCKED_NEEDS_HUMAN",
])
@pytest.mark.parametrize("harness,write_tool,path_key", [
    ("claude", "Write", "file_path"),
    ("dsh", "write", "path"),
])
def test_run_guard_no_deny_outside_active_run(
    tmp_path: Path, state: str | None, harness: str, write_tool: str, path_key: str
) -> None:
    """AC4: no POL-RUN-GUARD deny outside Stage 3, Stage 4, or rework (including no run or finalized run)."""
    ws = _init_ws(tmp_path, state)
    out = hooks.run_hook(
        "pre-tool-use", harness, _hook_payload(harness, ws, write_tool, {path_key: "architecture/00-overview.md"}), workspace=ws, root=ROOT, budget_s=30.0
    )
    decision, policy, _ = _extract_decision(harness, out)
    assert decision == "allow" and policy == "", (state, harness, out)


def test_marker_none_disables_run_guard_warns_doctor_and_audit_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC5: marker kind 'none' disables POL-RUN-GUARD, audit layer catches the direct write, and doctor says so."""
    ws = _init_ws(tmp_path, "STAGE3_WAVE_AUTHORING")
    assert hp.marker_kind("generic", ROOT) == "none"

    # 1) Hook produces no POL-RUN-GUARD deny for generic harness (marker kind none).
    payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": "architecture/direct.md"}, "cwd": str(ws)})
    out = hooks.run_hook("pre-tool-use", "generic", payload, workspace=ws, root=ROOT, budget_s=30.0)
    assert out.code == 0 and "POL-RUN-GUARD" not in out.stdout, out

    # 2) Direct write lands on disk and audit layer catches & blocks it naming the file.
    server = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness="generic")
    capture_wave_audit_baseline(ws, run_id="run-guard-1", job_id="wave:batch_1", scopes=["architecture/scoped.md"], contracts_repo=server.contracts_repo)
    (ws / "architecture" / "direct.md").write_text("# Direct editor write\n", encoding="utf-8")
    assert audit_active_wave(ws, contracts_repo=server.contracts_repo, run_id="run-guard-1") == ["architecture/direct.md"]
    blocked = check_stage3_wave_audit(ws, server.stage_execution, server.contracts_repo, step_context=False, run_id="run-guard-1")
    assert blocked is not None
    assert blocked["status"] == "BLOCKED" and blocked["code"] == "ERR-UNAUTHORIZED-WRITE"
    assert "architecture/direct.md" in blocked["blocked_reason"]

    # 3) Doctor warns when marker.kind == 'none' ("helper identity: lease only", guard off, audit catches writes).
    monkeypatch.setattr(harness_install.shutil, "which", lambda _name, **_kwargs: None)
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "isolated-dsh-home"))
    monkeypatch.delenv("ARCHITECT_AFF_SKILLS_PATH", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    doc_generic = server.architect_doctor()
    assert doc_generic["run_guard"]["marker_kind"] == "none"
    assert doc_generic["run_guard"]["guard_active"] is False
    assert doc_generic["run_guard"]["helper_identity"] == "lease only"
    warn_lines = [line for line in doc_generic["lines"] if "helper identity: lease only" in line.lower()]
    assert len(warn_lines) == 1, doc_generic["lines"]
    assert warn_lines[0].startswith("✗ ") and "audit" in warn_lines[0].lower()
    for line in doc_generic["lines"]:
        assert s185_violations(line) == [], line

    # 4) Claude and DSH have non-none markers and do NOT emit the lease-only warning.
    for h in ("claude", "dsh"):
        doc_h = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness=h).architect_doctor()
        assert doc_h["run_guard"]["guard_active"] is True
        assert not any("helper identity: lease only" in line.lower() for line in doc_h["lines"]), (h, doc_h["lines"])


def test_marker_none_warning_passes_s185_when_host_dsh_is_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FIX-P06-41-RUN-WRITE-GUARD-1: unconfigured host DSH emits S18.8 install guidance while marker-none warning and lines obey S18.5-1."""
    ws = _init_ws(tmp_path, "STAGE3_WAVE_AUTHORING")
    monkeypatch.setattr(
        harness_install.shutil,
        "which",
        lambda name, **_kwargs: str(tmp_path / "dsh.cmd") if name == "dsh" else None,
    )
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "missing-dsh-home"))
    monkeypatch.delenv("ARCHITECT_AFF_SKILLS_PATH", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)

    doc_generic = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness="generic").architect_doctor()
    assert doc_generic["run_guard"]["marker_kind"] == "none"
    assert doc_generic["run_guard"]["guard_active"] is False
    assert doc_generic["run_guard"]["helper_identity"] == "lease only"

    warn_lines = [line for line in doc_generic["lines"] if "helper identity: lease only" in line.lower()]
    assert len(warn_lines) == 1, doc_generic["lines"]
    assert warn_lines[0].startswith("✗ ") and "audit" in warn_lines[0].lower()
    assert s185_violations(warn_lines[0]) == [], warn_lines[0]

    dsh_lines = [line for line in doc_generic["lines"] if "deepseek harness knows the architect server" in line.lower()]
    assert len(dsh_lines) == 1, doc_generic["lines"]
    assert dsh_lines[0].startswith("✗ ")
    assert "architect-runtime install --harness dsh" in dsh_lines[0]

    assert set(doc_generic["user_view"]) == FIELDS
    for line in doc_generic["lines"]:
        assert forbidden(line) == [], line


def test_editor_write_user_view_names_files_and_passes_s185(tmp_path: Path) -> None:
    """AC2: editor-write audit block user_view names all edited pages, says resume keeps/re-checks them, and obeys S18.5."""
    ws = _init_ws(tmp_path, "BLOCKED_NEEDS_HUMAN")
    edited = ["architecture/00-plan/index.md", "architecture/00-system-views/context.md"]
    blocked_dir = ws / ".aaf" / "blocked"
    blocked_dir.mkdir(parents=True, exist_ok=True)
    (blocked_dir / f"{WAVE_BLOCK_MARKER}.json").write_text(
        json.dumps({
            "stage": "stage3",
            "status": "BLOCKED",
            "code": "ERR-UNAUTHORIZED-WRITE",
            "reason": f"Unauthorized write outside declared wave scopes: {', '.join(edited)}",
            "artifact": edited[0],
            "stray_paths": edited,
            "resume_state": "STAGE3_WAVE_AUTHORING",
        }),
        encoding="utf-8",
    )

    view = uv.build_user_view(ws, ROOT)
    assert set(view) == FIELDS
    assert view["files"] == edited
    for rel in edited:
        assert rel in view["progress"] or rel in view["next"], view
    assert RESUME_KEEP_PHRASE in view["next"].lower(), view["next"]
    assert view["next"].endswith(" (code: ERR-UNAUTHORIZED-WRITE)")
    assert s185_violations(view["headline"]) == []
    assert s185_violations(view["progress"]) == []
    assert s185_violations(view["next"], allow_trailing_code="ERR-UNAUTHORIZED-WRITE") == []
    assert ".aaf" not in json.dumps(view)

    # error_view with stray_paths under architecture/** produces the same plain editor-write guidance.
    eview = uv.error_view(ws, ROOT, "ERR-UNAUTHORIZED-WRITE", {"stray_paths": edited})
    assert eview["files"] == edited
    assert RESUME_KEEP_PHRASE in eview["next"].lower()
    assert s185_violations(eview["next"], allow_trailing_code="ERR-UNAUTHORIZED-WRITE") == []

    # Non-architecture stray write (e.g. src/rogue.py + .aaf/stray.txt) must NOT offer to keep editor edits or leak .aaf.
    ws2 = _init_ws(tmp_path / "non_arch", "BLOCKED_NEEDS_HUMAN")
    (ws2 / ".aaf" / "blocked").mkdir(parents=True, exist_ok=True)
    (ws2 / ".aaf" / "blocked" / f"{WAVE_BLOCK_MARKER}.json").write_text(
        json.dumps({
            "stage": "stage3",
            "status": "BLOCKED",
            "code": "ERR-UNAUTHORIZED-WRITE",
            "artifact": "src/rogue.py",
            "stray_paths": ["src/rogue.py", ".aaf/stray.txt"],
            "resume_state": "STAGE3_WAVE_AUTHORING",
        }),
        encoding="utf-8",
    )
    view2 = uv.build_user_view(ws2, ROOT)
    assert view2["files"] == ["src/rogue.py"]
    assert RESUME_KEEP_PHRASE not in view2["next"].lower()
    assert ".aaf" not in json.dumps(view2)


def test_editor_write_resume_keeps_edits_records_person_revision_and_rejects_non_page_stray(tmp_path: Path) -> None:
    """AC3: resume keeps architecture/** editor edits, records person revision, reconciles baseline, and fails closed on non-page stray writes."""
    ws = tmp_path / "editor_resume"
    ws.mkdir()
    server = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness="claude")
    run_id = server.fsm.ensure_run_id()
    for nxt in (
        "STAGE0_PROBING",
        "STAGE1_HARVESTING",
        "STAGE2_TREE_PROPOSED",
        "STAGE2_AWAITING_TREE_APPROVAL",
        "STAGE3_WAVE_AUTHORING",
    ):
        server.fsm.transition_to(nxt, expected_version=server.fsm.state_version)

    # Create a baseline for Wave 2 (scoped to page_b only); page_a already exists.
    page_a = ws / "architecture" / "00-plan" / "index.md"
    page_a.parent.mkdir(parents=True, exist_ok=True)
    page_a.write_text("# Original Plan\n", encoding="utf-8")
    capture_wave_audit_baseline(
        ws, run_id=run_id, job_id="wave:batch_2", scopes=["architecture/00-plan/other.md"], contracts_repo=server.contracts_repo
    )

    # Editor edits page_a directly on disk outside any hook.
    edited_text = "# Original Plan\n\nEdited directly by the person in their editor.\n"
    page_a.write_text(edited_text, encoding="utf-8")

    # Audit blocks and records BLOCKED_NEEDS_HUMAN.
    blocked = check_stage3_wave_audit(ws, server.stage_execution, server.contracts_repo, step_context=False, run_id=run_id)
    assert blocked is not None and blocked["code"] == "ERR-UNAUTHORIZED-WRITE"
    from architect_framework.application.fsm.blocked_resolution import record_blocked_transition

    record_blocked_transition(
        server.fsm,
        server.contracts_repo,
        reason=blocked["blocked_reason"],
        code=blocked["code"],
        stage="stage3",
        current_state=server.fsm.current_state,
        artifact="architecture/00-plan/index.md",
    )
    assert server.fsm.current_state == "BLOCKED_NEEDS_HUMAN"

    # Calling control resume keeps the edit, records a person revision, reconciles baseline, and returns to Stage 3 via RESOLVED.
    res = server.architect_runs_control(action="resume")
    assert res["status"] == "SUCCESS" and res["state"] == "STAGE3_WAVE_AUTHORING"
    assert page_a.read_text(encoding="utf-8") == edited_text
    head = RevisionStore(layout_for(ws), run_id).head("architecture/00-plan/index.md")
    assert head is not None and head.actor == "person" and head.content_digest == digest_of(edited_text)
    assert "architecture/00-plan/index.md" in authored_pages(ws, ["architecture/00-plan/index.md"])
    assert audit_active_wave(ws, contracts_repo=server.contracts_repo, run_id=run_id) == []

    # Verify RESOLVED event naming WAVE_BLOCK_MARKER was journaled and marker was archived.
    events = [json.loads(line) for line in layout_for(ws).path("events").read_text(encoding="utf-8").splitlines() if line.strip()]
    resolved = [e for e in events if e.get("fsm_event") == "RESOLVED"]
    assert resolved and resolved[-1]["marker"] == WAVE_BLOCK_MARKER
    assert not layout_for(ws).path("blocked_marker", name=WAVE_BLOCK_MARKER).exists()
    assert (layout_for(ws).path("blocked_dir") / "resolved" / f"{WAVE_BLOCK_MARKER}.json").is_file()

    # Negative: non-architecture stray write (src/rogue.py) must NOT be accepted by control resume.
    capture_wave_audit_baseline(
        ws, run_id=run_id, job_id="wave:batch_3", scopes=["architecture/00-plan/other.md"], contracts_repo=server.contracts_repo
    )
    rogue = ws / "src" / "rogue.py"
    rogue.parent.mkdir(parents=True, exist_ok=True)
    rogue.write_text("evil = 1\n", encoding="utf-8")
    blocked2 = check_stage3_wave_audit(ws, server.stage_execution, server.contracts_repo, step_context=False, run_id=run_id)
    assert blocked2 is not None
    record_blocked_transition(
        server.fsm,
        server.contracts_repo,
        reason=blocked2["blocked_reason"],
        code=blocked2["code"],
        stage="stage3",
        current_state=server.fsm.current_state,
        artifact="src/rogue.py",
    )
    with pytest.raises(PipelineError) as exc_info:
        server.architect_runs_control(action="resume")
    assert exc_info.value.code == "ERR-STAGE-PRECONDITION-FAILED"
    assert server.fsm.current_state == "BLOCKED_NEEDS_HUMAN"
