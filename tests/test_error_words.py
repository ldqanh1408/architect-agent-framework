"""P06-37: Every error and block in plain words (SPEC_18 S18.3, S18.5-1, S18.5-2; SPEC_07 S07.1, S07.6)."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.read_models import user_view as uv
from architect_framework.application.recovery import recovery_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from tests.test_user_view import FIELDS

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "architect_framework"
CATALOG_PATH = ROOT / "contracts" / "error-catalog.yml"
FSM_PATH = ROOT / "contracts" / "pipeline-fsm.yml"

CODE_RE = re.compile(r"\bERR-[A-Z0-9]+(?:-[A-Z0-9]+)+\b")
MIN_NEXT_ACTION = 40
DAMAGED_PHRASE = "say repair; your pages are not touched"
DAMAGED_CODES = ("ERR-STATE-CORRUPT", "ERR-STATE-TAMPERED")

CATALOG: dict[str, dict[str, Any]] = yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8"))["errors"]
FSM: dict[str, Any] = yaml.safe_load(FSM_PATH.read_text(encoding="utf-8"))
FSM_STATES: list[str] = list(FSM["states"])
DP_IDS: list[str] = sorted(
    {
        match
        for path in (ROOT / "contracts").rglob("*.yml")
        for match in re.findall(r"\bDP-[A-Z0-9]+\b", path.read_text(encoding="utf-8"))
    }
)
REPO = ContractRepository(ROOT)

INTERNAL_TOOL_RE = re.compile(r"\b(?:architect-cli|architect-runtime|architect_[a-z_]+)\b")
HEX_RE = re.compile(r"\b[0-9a-f]{12,}\b")
RAW_JSON_RE = re.compile(r"[{\[]\s*\"")
AAF_EXCEPTION_NAMES = frozenset(
    {
        "AafError",
        "DomainError",
        "SchemaError",
        "SecurityError",
        "PipelineError",
        "StateCorruptError",
        "TamperError",
        "LeaseError",
        "StagePreconditionError",
        "ApprovalError",
        "InteractionError",
        "HookPayloadError",
        "HookExecutionError",
        "HookTimeoutError",
    }
)


def _docstring_ids(tree: ast.AST) -> set[int]:
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }


def _shipped_non_console_files() -> list[Path]:
    return [
        path
        for path in sorted(PACKAGE.rglob("*.py"))
        if "console" not in path.relative_to(PACKAGE).parts
    ]


def raised_aaf_codes() -> set[str]:
    """Every ERR-* code passed to an AafError subclass raise or blocked_result/recovery_for in shipped non-console code."""
    found: set[str] = set()
    for path in _shipped_non_console_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        doc_ids = _docstring_ids(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                func = node.exc.func
                name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
                if name in AAF_EXCEPTION_NAMES:
                    for arg in list(node.exc.args[:1]) + [kw.value for kw in node.exc.keywords if kw.arg == "code"]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and id(arg) not in doc_ids:
                            found |= set(CODE_RE.findall(arg.value))
            elif isinstance(node, ast.Call):
                func = node.func
                fname = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
                if fname in {"blocked_result", "build_blocked_result", "recovery_for"}:
                    for arg in list(node.args) + [kw.value for kw in node.keywords if kw.arg == "code"]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and id(arg) not in doc_ids:
                            found |= set(CODE_RE.findall(arg.value))
    return found


def shipped_raised_catalog_codes() -> set[str]:
    """Every catalog error code spelled outside docstrings in shipped non-console Python code."""
    spelled: set[str] = set()
    for path in _shipped_non_console_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        doc_ids = _docstring_ids(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                spelled |= set(CODE_RE.findall(node.value))
    return (spelled & set(CATALOG)) | raised_aaf_codes()


def s185_violations(text: str, *, allow_trailing_code: str | None = None) -> list[str]:
    """S18.5 rule 1 check: internal names, CLI/tool names, raw codes (outside trailing `(code: ERR-...)`)."""
    body = text
    if allow_trailing_code is not None:
        suffix = f" (code: {allow_trailing_code})"
        if body.endswith(suffix):
            body = body[: -len(suffix)]
    found = [name for name in [".aaf", *FSM_STATES, *DP_IDS] if name in body]
    if "wave--" in body:
        found.append("wave--")
    if HEX_RE.search(body):
        found.append("hex>=12")
    if RAW_JSON_RE.search(body):
        found.append("raw-json")
    if INTERNAL_TOOL_RE.search(body):
        found.append(f"internal-tool:{INTERNAL_TOOL_RE.findall(body)}")
    if CODE_RE.search(body):
        found.append(f"raw-code:{CODE_RE.findall(body)}")
    return found


def _minimal_workspace(tmp_path: Path, state: str = "STAGE1_HARVESTING") -> Path:
    (tmp_path / ".aaf").mkdir(exist_ok=True)
    (tmp_path / "architecture").mkdir(exist_ok=True)
    (tmp_path / ".aaf" / "pipeline-state.json").write_text(
        json.dumps({"state": state, "current_state": state, "state_revision": 4, "run_id": "run-1"}),
        encoding="utf-8",
    )
    return tmp_path


def test_every_raised_code_has_plain_next_action_passing_s185() -> None:
    """S18.5-1 & S18.5-2: every error code raised by shipped non-console code is in the catalog with a plain next_action."""
    direct_raised = raised_aaf_codes()
    missing = sorted(direct_raised - set(CATALOG))
    assert missing == [], f"raised AafError/blocked codes missing from error-catalog.yml: {missing}"

    raised = sorted(shipped_raised_catalog_codes())
    assert len(raised) >= 85, f"expected full non-console raise scan (>=85 codes), got {len(raised)}"

    problems: list[str] = []
    for code in raised:
        entry = CATALOG[code]
        next_action = str(entry.get("next_action") or "").strip()
        if len(next_action) < MIN_NEXT_ACTION:
            problems.append(f"{code}: next_action too short ({len(next_action)}): {next_action!r}")
        bad = s185_violations(next_action)
        if bad:
            problems.append(f"{code}: next_action violates S18.5-1 ({bad}): {next_action!r}")
    assert problems == [], "Raised error codes with non-plain next_action:\n  " + "\n  ".join(problems)


def test_every_catalog_next_action_passes_s185() -> None:
    """S18.5-1 & S18.5-2 over 100% of contracts/error-catalog.yml (next_action and user_view)."""
    assert len(CATALOG) >= 90
    problems: list[str] = []
    for code, entry in sorted(CATALOG.items()):
        next_action = str(entry.get("next_action") or "").strip()
        if len(next_action) < MIN_NEXT_ACTION:
            problems.append(f"{code}: next_action too short ({len(next_action)})")
        bad = s185_violations(next_action)
        if bad:
            problems.append(f"{code}: next_action violates S18.5-1 ({bad}): {next_action!r}")
        words = entry.get("user_view") or {}
        for key, value in words.items():
            if value is None:
                continue
            text = str(value)
            if key == "command":
                if not text.startswith("/"):
                    problems.append(f"{code}: user_view.command must be a slash command, got {text!r}")
                continue
            uv_bad = s185_violations(text)
            if uv_bad:
                problems.append(f"{code}: user_view.{key} violates S18.5-1 ({uv_bad}): {text!r}")
    assert problems == [], "Catalog entries violating S18.5:\n  " + "\n  ".join(problems)


def test_error_view_passes_s185_and_hides_aaf_for_every_raised_code(tmp_path: Path) -> None:
    """Every raised code rendered through error_view() obeys S18.3, S18.5-1, trailing `(code: ERR-...)`, and zero `.aaf`."""
    ws = _minimal_workspace(tmp_path)
    raised = sorted(shipped_raised_catalog_codes())
    assert len(raised) >= 85

    for code in raised:
        details: dict[str, Any] = (
            {"file": "pipeline-state.json", "relative_path": ".aaf/pipeline-state.json"}
            if code in DAMAGED_CODES
            else {"file": "docs/notes.md"}
        )
        view = uv.error_view(ws, ROOT, code, details)
        assert set(view) == FIELDS, (code, set(view))
        assert view["headline"].strip(), code
        assert view["progress"].strip(), code
        assert view["needs_you"] is None, code
        assert view["next"].endswith(f" (code: {code})"), (code, view["next"])
        assert s185_violations(view["headline"]) == [], (code, view["headline"])
        assert s185_violations(view["progress"]) == [], (code, view["progress"])
        assert s185_violations(view["next"], allow_trailing_code=code) == [], (code, view["next"])
        assert view["command"] is None or str(view["command"]).startswith("/"), (code, view["command"])
        assert ".aaf" not in json.dumps(view), (code, view)


def test_error_view_filters_runtime_aaf_paths_while_recovery_for_keeps_artifact(tmp_path: Path) -> None:
    """User view never points at `.aaf`, while `recovery_for()` keeps `.aaf/...` in `artifact` for model/operator."""
    ws = _minimal_workspace(tmp_path)
    details = {"file": "leases.json", "relative_path": ".aaf/leases.json"}
    view = uv.error_view(ws, ROOT, "ERR-STATE-CORRUPT", details)
    assert view["files"] == []
    assert ".aaf" not in json.dumps(view)
    assert "leases.json" not in view["next"]

    rec = recovery_for(REPO, "ERR-STATE-CORRUPT", "corrupt .aaf/leases.json", details=details)
    assert rec["artifact"] == ".aaf/leases.json"
    assert rec["next_command"]["cli"] == "architect-cli repair"
    assert s185_violations(str(rec["next_action"])) == []


def test_damaged_state_says_repair_and_pages_untouched(tmp_path: Path) -> None:
    """S18.3 damaged runtime state says 'say repair; your pages are not touched' across catalog, error_view, and build_user_view."""
    ws = _minimal_workspace(tmp_path)
    for code in DAMAGED_CODES:
        assert DAMAGED_PHRASE in str(CATALOG[code]["next_action"]).lower(), code
        rec = recovery_for(REPO, code, "corrupt .aaf/pipeline-state.json")
        assert DAMAGED_PHRASE in str(rec["next_action"]).lower(), code
        assert rec["artifact"] == ".aaf/pipeline-state.json", code

        view = uv.error_view(ws, ROOT, code, {"file": "pipeline-state.json", "relative_path": ".aaf/pipeline-state.json"})
        assert DAMAGED_PHRASE in view["next"].lower(), (code, view["next"])
        assert view["next"].endswith(f" (code: {code})"), (code, view["next"])
        assert view["files"] == [], (code, view["files"])
        assert ".aaf" not in json.dumps(view), (code, view)

    corrupt_ws = tmp_path / "corrupt"
    (corrupt_ws / ".aaf").mkdir(parents=True)
    (corrupt_ws / ".aaf" / "pipeline-state.json").write_text("{broken-json", encoding="utf-8")
    damaged_view = uv.build_user_view(corrupt_ws, ROOT)
    assert set(damaged_view) == FIELDS
    assert damaged_view["headline"].strip() and damaged_view["progress"].strip()
    assert DAMAGED_PHRASE in damaged_view["next"].lower(), damaged_view["next"]
    assert damaged_view["next"].endswith(" (code: ERR-STATE-CORRUPT)"), damaged_view["next"]
    assert damaged_view["files"] == []
    assert ".aaf" not in json.dumps(damaged_view)


def test_blocked_build_user_view_shows_three_sentences_and_user_file(tmp_path: Path) -> None:
    """S18.3 BLOCKED `build_user_view()` (non-raising MCP/CLI path): 3 sentences, slash command, user file, trailing code, zero `.aaf`."""
    ws = _minimal_workspace(tmp_path, state="BLOCKED_NEEDS_HUMAN")
    (ws / ".aaf" / "events.jsonl").write_text(
        json.dumps(
            {
                "event": "state_transition",
                "run_id": "run-1",
                "from": "STAGE1_HARVESTING",
                "to": "BLOCKED_NEEDS_HUMAN",
                "fsm_event": "BLOCKED",
                "code": "ERR-STAGE-EVIDENCE-BLOCKED",
                "reason": "Stage 1 harvest evidence is incomplete",
                "artifact": ".aaf/stage-execution.json",
                "marker": "stage1-evidence-incomplete",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (ws / ".aaf" / "source-inventory.json").write_text(
        json.dumps(
            {
                "source_count": 1,
                "files": [{"rel_path": "docs/notes.md", "path": str(ws / "docs" / "notes.md")}],
                "skipped": [{"path": ".aaf/derived/x.json", "reason": "runtime file"}],
            }
        ),
        encoding="utf-8",
    )

    view = uv.build_user_view(ws, ROOT)
    assert set(view) == FIELDS
    assert view["headline"].strip()
    assert view["progress"].strip()
    assert view["needs_you"] is None
    assert view["command"] == "/architect-design"
    assert view["files"] == ["docs/notes.md"]
    assert "docs/notes.md" in view["next"]
    assert view["next"].endswith(" (code: ERR-STAGE-EVIDENCE-BLOCKED)")
    assert s185_violations(view["headline"]) == []
    assert s185_violations(view["progress"]) == []
    assert s185_violations(view["next"], allow_trailing_code="ERR-STAGE-EVIDENCE-BLOCKED") == []
    assert ".aaf" not in json.dumps(view)


def test_reconcile_wave_baseline_after_repair_scopes_strictly(tmp_path: Path) -> None:
    """Repair reconciles ONLY verified `.aaf/quarantine/**` + mapped rebuilt runtime files; never hides rogue/escaping paths."""
    import pytest

    from architect_framework.application import ports as app_ports
    from architect_framework.application.stages.stage3_wave_audit import audit_active_wave, capture_wave_audit_baseline
    from architect_framework.application.stages.stage3_wave_recovery import reconcile_wave_baseline_after_repair
    from architect_framework.domain.errors import SecurityError

    app_ports.bind_ports(contract_repo=REPO)
    ws = _minimal_workspace(tmp_path, state="STAGE3_WAVE_AUTHORING")
    (ws / ".aaf" / "run_fsm_state.json").write_text(json.dumps({"current_state": "STAGE3_WAVE_AUTHORING"}), encoding="utf-8")
    (ws / ".aaf" / "stage-execution.json").write_text(json.dumps({"stage": "stage3", "run_id": "run-1"}), encoding="utf-8")
    (ws / ".aaf" / "leases.json").write_text(json.dumps({"leases": {}}), encoding="utf-8")
    (ws / ".aaf" / "events.jsonl").write_text("", encoding="utf-8")

    capture_wave_audit_baseline(ws, run_id="run-1", job_id="wave:w1", scopes=["architecture/target.md"], contracts_repo=REPO)
    assert audit_active_wave(ws, contracts_repo=REPO) == []

    # (i) Verified quarantine moves + rebuilt runtime projections/leases reconcile cleanly.
    q_dir = ws / ".aaf" / "quarantine" / "1796007438"
    q_dir.mkdir(parents=True)
    (q_dir / "leases.json").write_text("{corrupt-leases", encoding="utf-8")
    (q_dir / "run_fsm_state.json").write_text("{corrupt-fsm", encoding="utf-8")
    (ws / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {"wave:w1": {"status": "active", "run_id": "run-1"}}}),
        encoding="utf-8",
    )
    (ws / ".aaf" / "run_fsm_state.json").write_text(
        json.dumps({"current_state": "STAGE3_WAVE_AUTHORING", "rebuilt": True}),
        encoding="utf-8",
    )
    stray_before = set(audit_active_wave(ws, contracts_repo=REPO))
    assert {
        ".aaf/leases.json",
        ".aaf/run_fsm_state.json",
        ".aaf/quarantine/1796007438/leases.json",
        ".aaf/quarantine/1796007438/run_fsm_state.json",
    } <= stray_before

    reconcile_wave_baseline_after_repair(
        ws,
        quarantined_paths=[
            ".aaf/quarantine/1796007438/leases.json",
            ".aaf/quarantine/1796007438/run_fsm_state.json",
        ],
        rebuilt_kinds=["lease_store", "run_fsm_state", "journal"],
    )
    assert audit_active_wave(ws, contracts_repo=REPO) == []

    # (ii) Unauthorized out-of-scope file and escaping/non-quarantine paths are rejected and stay caught by audit_active_wave.
    (ws / "architecture" / "rogue.md").write_text("# Rogue out-of-scope page\n", encoding="utf-8")
    assert audit_active_wave(ws, contracts_repo=REPO) == ["architecture/rogue.md"]

    for bad_path in ("architecture/rogue.md", ".aaf/quarantine/../../architecture/rogue.md", "../outside.txt"):
        with pytest.raises(SecurityError) as caught:
            reconcile_wave_baseline_after_repair(ws, quarantined_paths=[bad_path], rebuilt_kinds=[])
        assert caught.value.code == "ERR-UNAUTHORIZED-WRITE", bad_path

    reconcile_wave_baseline_after_repair(ws, quarantined_paths=[], rebuilt_kinds=["architecture/rogue.md", "unknown_kind"])
    assert audit_active_wave(ws, contracts_repo=REPO) == ["architecture/rogue.md"]
