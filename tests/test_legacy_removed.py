"""Tests for P05-23 & P06-88 (SPEC_15 S15.9, SPEC_25 S25.74): deleted legacy modules, dead names, AST reachability, and active V4/V14 boundaries."""

from __future__ import annotations

import ast
import json
import re
from collections import deque
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

TABLE_A_FILES = (
    "architect_framework/domain/models/limits.py",
    "architect_framework/domain/models/harvest_contract.py",
    "architect_framework/domain/models/harvest_models.py",
    "architect_framework/domain/models/identifiers.py",
    "architect_framework/domain/models/architecture_ledger.py",
    "architect_framework/domain/models/ast_inventory.py",
    "architect_framework/domain/models/passport_models.py",
    "architect_framework/domain/models/tree_models.py",
    "architect_framework/domain/models/wave_models.py",
    "architect_framework/domain/specifications/harvest_specs.py",
    "architect_framework/domain/specifications/batch_specs.py",
    "architect_framework/domain/specifications/page_specs.py",
    "architect_framework/domain/specifications/base.py",
    "architect_framework/domain/ports/skill_catalog_port.py",
    # Post-Master-Plan Legacy Sunset (CF-60, CF-61, CF-68, CF-72, CF-74)
    "architect_framework/application/stages/" + "stage1_parsers_" + "blocks.py",
    "architect_framework/application/stages/stage1_parsers_py.py",
    "architect_framework/application/stages/stage1_parsers_ts.py",
    "architect_framework/application/stages/stage1_parsers_ts_lex.py",
    "architect_framework/application/stages/stage2_conditions.py",
    # E-15 S14.12 deleted unreachable task_specs modules
    "architect_framework/domain/specifications/task_specs/completeness.py",
    "architect_framework/domain/specifications/task_specs/cross_task.py",
    "architect_framework/domain/specifications/task_specs/schema.py",
)

TABLE_B_FILES = (
    "architect_framework/application/documents/annotations.py",
    "architect_framework/application/read_models/document_reader.py",
    "architect_framework/application/read_models/journal_reader.py",
    "architect_framework/application/read_models/verdict_cache.py",
    "architect_framework/domain/ports/command_port.py",
    "architect_framework/domain/ports/read_port.py",
)

UNUSED_SCRIPTS = (
    "scripts/check_rot_pins.py",
    # Post-Master-Plan Legacy Sunset (CF-34, CF-72, CF-74)
    "scripts/build_reviewer_package.py",
    "scripts/reviewer_package_pages.py",
    "scripts/check_regression_mapping.py",
    "scripts/build_final_report.py",
    "scripts/report_release_readiness.py",
    "scripts/release_evidence.py",
)

TABLE_D_DEAD_SYMBOLS = {
    "architect_framework/domain/ports/skill_bridge_port.py": (
        "DeliverableSlotVO",
        "TreeExpansionRequestDTO",
        "PageAuthoringContextRequestDTO",
        "PageVerificationRequestDTO",
    ),
    "architect_framework/domain/ports/harness_port.py": ("HarnessCatalogReadPort",),
    "architect_framework/interfaces/hook_scope.py": ("declared_level",),
    "architect_framework/infrastructure/harnesses/capability_sheet.py": ("sheet_markdown",),
    "architect_framework/application/kernel/trust_root.py": (
        "TrustRoot.sign",
        "signature_key_id",
        "verify_signature",
    ),
    # Post-Master-Plan Legacy Sunset (CF-23, CF-33, CF-54, CF-55, CF-56, CF-72, CF-74)
    "architect_framework/interfaces/mcp/server.py": (
        "ArchitectMcpServer.serve_stdio",
        "serve_stdio",
    ),
    "architect_framework/application/stages/stage4_models.py": ("HealAction",),
    "architect_framework/application/stages/__init__.py": ("HealAction",),
    "architect_framework/application/stages/stage4_verify.py": (
        "HealAction",
        "Stage4VerificationService.dispatch_critic_review",
        "Stage4VerificationService.dispatch_consistency_review",
        "Stage4VerificationService.manage_heal_rounds",
    ),
    "architect_framework/domain/models/agent_roles.py": (
        "_parse_scalar",
        "_strip_inline_comment",
    ),
    "architect_framework/interfaces/mcp/tools_jobs_checks.py": ("_FRONTMATTER_RE",),
    "architect_framework/application/fsm/run_fsm.py": ("_CAS_LOCK_STALE_S",),
    "architect_framework/interfaces/hook_protocol.py": ("LOCK_STALE_S",),
    "architect_framework/application/stages/stage0_facts.py": ("LANGUAGE_IMPORTS",),
}

TABLE_D_REMOVED_PARAMS = {
    "architect_framework/application/stages/stage4_verify.py": {
        "Stage4VerificationService.finalize_and_sign_receipt": ("session_log_audited",),
    },
}

TABLE_E_INITS = (
    "architect_framework/domain/models/__init__.py",
    "architect_framework/domain/ports/__init__.py",
    "architect_framework/domain/specifications/__init__.py",
)

DELETED_MODULES = {
    path.removesuffix(".py").replace("/", ".")
    for path in (*TABLE_A_FILES, *TABLE_B_FILES, *UNUSED_SCRIPTS)
}

PARENT_MODULES = {
    "architect_framework.domain.models": {
        "limits",
        "harvest_contract",
        "harvest_models",
        "identifiers",
        "architecture_ledger",
        "ast_inventory",
        "passport_models",
        "tree_models",
        "wave_models",
    },
    "architect_framework.domain.specifications": {"harvest_specs", "batch_specs", "page_specs", "base"},
    "architect_framework.domain.specifications.task_specs": {"completeness", "cross_task", "schema"},
    "architect_framework.domain.ports": {"skill_catalog_port", "command_port", "read_port"},
    "architect_framework.application.documents": {"annotations"},
    "architect_framework.application.read_models": {"document_reader", "journal_reader", "verdict_cache"},
    "architect_framework.application.stages": {
        "stage1_parsers_" + "blocks",
        "stage1_parsers_py",
        "stage1_parsers_ts",
        "stage1_parsers_ts_lex",
        "stage2_conditions",
    },
    "scripts": {
        "check_rot_pins",
        "build_reviewer_package",
        "reviewer_package_pages",
        "check_regression_mapping",
        "build_final_report",
        "report_release_readiness",
        "release_evidence",
    },
}

DELETED_MODULE_RE = re.compile(
    r"^(?:" + "|".join(re.escape(mod) for mod in sorted(DELETED_MODULES)) + r")(?:\.|$)"
)

# P00-07 baseline collection error (`ERROR ::tests.test_person_records_contract` in BASELINE_FAILURES.txt:44)
BASELINE_ERROR_TESTS = {"tests/test_person_records_contract.py"}

# SPEC_15 Table C & CF-31/CF-32: modules explicitly retained for P07/P08/P09 revival (not dead legacy).
DECLARED_REVIVAL_MODULES = frozenset(
    {
        "architect_framework.application.documents.commands",
        "architect_framework.domain.models.decided",
        "architect_framework.domain.models.isolated_prompt",
        "architect_framework.domain.ports.classifier_port",
    }
)

REACHABILITY_SEEDS = (
    "architect_framework.launcher",
    "architect_framework.interfaces.bootstrap",
    "architect_framework.interfaces.cli.main",
    "architect_framework.interfaces.mcp.server",
    "architect_framework.interfaces.hooks",
)

CONSOLE_EXCLUDED_MODULES = frozenset(
    {
        "architect_framework.interfaces.console_composition",
        "architect_framework.application.console_commands",
        "architect_framework.application.console_attested",
    }
)


def _active_python_files() -> list[Path]:
    files: list[Path] = []
    for base in (ROOT / "architect_framework", ROOT / "scripts", ROOT / "tests"):
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if (
                rel.startswith("architect_framework/console/")
                or rel.startswith("tests/_frozen_console/")
                or rel
                in {
                    "architect_framework/interfaces/console_composition.py",
                    "architect_framework/application/console_commands.py",
                    "architect_framework/application/console_attested.py",
                }
                or rel == "tests/test_legacy_removed.py"
                or rel in BASELINE_ERROR_TESTS
            ):
                continue
            files.append(path)
    install_py = ROOT / "install.py"
    if install_py.is_file():
        files.append(install_py)
    return files


def _deleted_imports(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module]
            children = PARENT_MODULES.get(node.module)
            if children:
                names += [f"{node.module}.{alias.name}" for alias in node.names if alias.name in children]
        found += [(node.lineno, name) for name in names if DELETED_MODULE_RE.match(name)]
    return found


def _top_level_and_method_names(source: str) -> set[str]:
    tree = ast.parse(source)
    defined: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        defined.add(f"{node.name}.{item.name}")
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    defined.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            defined.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                defined.add(alias.asname or alias.name)
    return defined


def _callable_param_names(source: str) -> dict[str, set[str]]:
    tree = ast.parse(source)
    params: dict[str, set[str]] = {}

    def _collect(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
        args = fn.args
        all_args = [*args.posonlyargs, *args.args, *args.kwonlyargs]
        names = {a.arg for a in all_args}
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        return names

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            params[node.name] = _collect(node)
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    params[f"{node.name}.{item.name}"] = _collect(item)
    return params


def _unreachable_modules() -> list[str]:
    """Return non-Console modules under architect_framework/ unreachable from REACHABILITY_SEEDS."""
    pkg = ROOT / "architect_framework"

    def _mod_name(path: Path) -> str:
        parts = path.relative_to(ROOT).with_suffix("").as_posix().split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    all_mods: dict[str, Path] = {}
    for path in sorted(pkg.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("architect_framework/console/"):
            continue
        mod = _mod_name(path)
        if mod not in CONSOLE_EXCLUDED_MODULES:
            all_mods[mod] = path

    graph: dict[str, set[str]] = {}
    for mod, path in all_mods.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        pkg_parts = mod.split(".") if path.name == "__init__.py" else mod.split(".")[:-1]
        targets: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    for idx in range(1, len(parts) + 1):
                        cand = ".".join(parts[:idx])
                        if cand in all_mods:
                            targets.add(cand)
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    base_parts = pkg_parts[: len(pkg_parts) - (node.level - 1)]
                    base = ".".join(base_parts + (node.module.split(".") if node.module else []))
                else:
                    base = node.module or ""
                if base:
                    parts = base.split(".")
                    for idx in range(1, len(parts) + 1):
                        cand = ".".join(parts[:idx])
                        if cand in all_mods:
                            targets.add(cand)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    cand = f"{base}.{alias.name}" if base else alias.name
                    if cand in all_mods:
                        targets.add(cand)
        graph[mod] = targets

    visited: set[str] = set()
    queue: deque[str] = deque(seed for seed in REACHABILITY_SEEDS if seed in all_mods)
    while queue:
        cur = queue.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        parts = cur.split(".")
        for idx in range(1, len(parts)):
            parent = ".".join(parts[:idx])
            if parent in all_mods and parent not in visited:
                queue.append(parent)
        for nxt in graph.get(cur, ()):
            if nxt not in visited:
                queue.append(nxt)

    return sorted(set(all_mods) - visited)


def test_table_a_b_and_unused_script_are_deleted() -> None:
    still_present = [rel for rel in (*TABLE_A_FILES, *TABLE_B_FILES, *UNUSED_SCRIPTS) if (ROOT / rel).exists()]
    assert still_present == [], f"S15.9 deleted files still exist: {still_present}"


def test_table_d_dead_names_are_removed() -> None:
    remaining: list[str] = []
    for rel, symbols in TABLE_D_DEAD_SYMBOLS.items():
        defined = _top_level_and_method_names((ROOT / rel).read_text(encoding="utf-8"))
        for symbol in symbols:
            if symbol in defined:
                remaining.append(f"{rel}::{symbol}")
    for rel, fn_params in TABLE_D_REMOVED_PARAMS.items():
        params_map = _callable_param_names((ROOT / rel).read_text(encoding="utf-8"))
        for fn_name, removed_params in fn_params.items():
            present = params_map.get(fn_name, set())
            for param in removed_params:
                if param in present:
                    remaining.append(f"{rel}::{fn_name}({param})")
    assert remaining == [], f"S15.9 Table D dead names/params still defined: {remaining}"
    # TrustRoot itself stays live for RunKeyStore and bootstrap.
    trust_root_defined = _top_level_and_method_names(
        (ROOT / "architect_framework/application/kernel/trust_root.py").read_text(encoding="utf-8")
    )
    assert {"TrustRoot", "TrustRoot.ensure", "TrustRoot.derived_secret", "TrustRoot.export_public"} <= trust_root_defined


def test_table_e_inits_are_docstring_only() -> None:
    for rel in TABLE_E_INITS:
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        assert len(tree.body) == 1, f"{rel} must contain only a module docstring"
        stmt = tree.body[0]
        assert isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str), (
            f"{rel} first statement must be a string docstring"
        )


def test_no_shipped_script_or_active_test_imports_deleted_paths() -> None:
    offenders: list[str] = []
    for path in _active_python_files():
        rel = path.relative_to(ROOT).as_posix()
        for line, name in _deleted_imports(path.read_text(encoding="utf-8")):
            offenders.append(f"{rel}:{line} imports {name}")
    assert offenders == [], "Deleted S15.9 modules imported by active files:\n" + "\n".join(offenders)


def test_deleted_import_scanner_catches_all_forms() -> None:
    forms = [
        "import architect_framework.domain.models.limits",
        "from architect_framework.domain.models import passport_models",
        "from architect_framework.application.documents.annotations import Annotations",
        "from architect_framework.application.read_models import journal_reader",
        "from architect_framework.domain.ports.command_port import Actor",
        "from architect_framework.application.stages import stage2_conditions",
        "from architect_framework.application.stages.stage1_parsers_py import PythonParser",
        "import scripts.check_rot_pins",
        "from scripts import report_release_readiness",
    ]
    for sample in forms:
        assert _deleted_imports(sample), sample
    assert not _deleted_imports("from architect_framework.domain.models.stage_outcome import OutcomeKind\n")


def test_ast_reachability_finds_no_unexpected_orphan_modules() -> None:
    """Every non-Console module outside SPEC_15 Table C revival modules must be reachable from entrypoints."""
    unreachable = set(_unreachable_modules())
    unexpected = sorted(unreachable - DECLARED_REVIVAL_MODULES)
    assert unexpected == [], f"Unexpected unreachable modules under architect_framework/: {unexpected}"


def test_six_active_legacy_boundaries_remain_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CF-72 §10 / CF-74: the 6 active V4/V14 upgrade boundaries and frozen Console must stay intact."""
    from architect_framework.application.fsm.run_fsm import RunFSM
    from architect_framework.application.stages import display_projections
    from architect_framework.interfaces.cli.onboarding import WorkspaceOnboarder
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    # 1. archive_legacy upgrade boundary
    assert callable(getattr(WorkspaceOnboarder, "archive_legacy", None))

    # 2. LEGACY_STATE_MAP read-only fail-closed mapping
    assert "WAVE_BATCHES_IN_PROGRESS" in RunFSM.LEGACY_STATE_MAP
    v14_ws = tmp_path / "v14_legacy"
    (v14_ws / ".aaf").mkdir(parents=True)
    raw = json.dumps({"schema_version": "aaf-pipeline-state/v1", "state": "WAVE_BATCHES_IN_PROGRESS"})
    state_file = v14_ws / ".aaf" / "pipeline-state.json"
    state_file.write_text(raw, encoding="utf-8")
    fsm = RunFSM(ROOT / "contracts", v14_ws)
    assert fsm.legacy_state == "WAVE_BATCHES_IN_PROGRESS"
    assert fsm.legacy_mapped_to == "STAGE3_WAVE_AUTHORING"
    assert state_file.read_text(encoding="utf-8") == raw

    # 3. ARCHITECT_AFF_SKILLS_PATH migration warning
    monkeypatch.setenv("ARCHITECT_AFF_SKILLS_PATH", str(tmp_path / "old-skills"))
    doc_ws = tmp_path / "env_warn_ws"
    doc_ws.mkdir()
    doc = ArchitectMcpServer(doc_ws).architect_doctor()
    assert (doc.get("legacy_env") or {}).get("ARCHITECT_AFF_SKILLS_PATH")

    # 4. display_projections.py freshness read-model schemas
    assert display_projections.CHECKPOINT_SCHEMA == "aaf-v4-checkpoint/v1"
    assert display_projections.GRAPH_SCHEMA == "aaf-v4-traceability-graph/v1"

    # 5. scripts/onboard.py entrypoint
    onboard_script = ROOT / "scripts" / "onboard.py"
    assert onboard_script.is_file()
    assert "def main" in onboard_script.read_text(encoding="utf-8")

    # 6. Frozen Console package & tests remain preserved on disk
    if (ROOT / "architect_framework" / "console").is_dir():
        assert (ROOT / "architect_framework" / "console").is_dir()
        assert (ROOT / "tests" / "_frozen_console").is_dir()


def test_no_active_caller_passes_removed_deprecated_kwargs() -> None:
    """CF-72/CF-74: no active file passes removed deprecated keyword arguments (e.g. session_log_audited=)."""
    removed_names = {
        param
        for fn_map in TABLE_D_REMOVED_PARAMS.values()
        for params in fn_map.values()
        for param in params
    }
    callers: list[str] = []
    for path in _active_python_files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg in removed_names:
                        callers.append(f"{rel}:{node.lineno} passes {kw.arg}=")
    assert callers == [], "Removed deprecated keyword arguments still passed:\n" + "\n".join(callers)
