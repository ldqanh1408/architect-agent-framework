"""Tests for the code-rendered README language & framework support section (P06-59, SPEC_25 S25.22)."""

from __future__ import annotations

import ast
import copy
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from architect_framework.application.stages.stage1_models import Binding, Emit, FrameworkModel
from architect_framework.application.stages.stage1_parsers import FRAMEWORK_MODELS, _SYNTAX_BY_SUFFIX

REPO_ROOT = Path(__file__).resolve().parent.parent
README_PATH = REPO_ROOT / "README.md"
SCRIPT_PATH = REPO_ROOT / "scripts" / "render_language_support.py"


def _load_renderer() -> ModuleType:
    name = "_aaf_render_language_support"
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, SCRIPT_PATH)
    assert spec is not None and spec.loader is not None, f"Cannot load {SCRIPT_PATH}"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _norm_tokens(name: str) -> set[str]:
    low = name.strip().lower()
    snake = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
    compact = re.sub(r"[^a-z0-9]+", "", low)
    return {low, snake, compact}


def _run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_1_check_exits_zero_on_repo() -> None:
    """S25.22 §6.1: `render_language_support.py --check` exits 0 on the repository README."""
    rls = _load_renderer()
    readme_text = README_PATH.read_text(encoding="utf-8")
    assert rls.START_MARKER in readme_text, "README.md is missing the start marker; run --write"
    assert rls.END_MARKER in readme_text, "README.md is missing the end marker; run --write"
    assert readme_text.index(rls.END_MARKER) < readme_text.index(rls.ANCHOR_HEADING), (
        "Language support section must appear before the safe-upgrade heading"
    )
    done = _run_script("--check")
    assert done.returncode == 0, f"--check failed:\nSTDOUT:\n{done.stdout}\nSTDERR:\n{done.stderr}"


def test_2_two_way_drift_fails_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """S25.22 §6.2: Drift fails both ways (DP-01/registry change AND manual README edit)."""
    rls = _load_renderer()
    readme_copy = tmp_path / "README.md"
    readme_copy.write_bytes(README_PATH.read_bytes())

    # Ensure the temp copy is cleanly synced before testing both drift directions.
    write_res = _run_script("--write", "--readme", str(readme_copy))
    assert write_res.returncode == 0, write_res.stderr
    synced_text = readme_copy.read_text(encoding="utf-8")

    # Outside-markers text must remain byte-for-byte identical across re-writes.
    before_marker = synced_text[: synced_text.index(rls.START_MARKER)]
    after_marker = synced_text[synced_text.index(rls.END_MARKER) + len(rls.END_MARKER) :]
    write_again = _run_script("--write", "--readme", str(readme_copy))
    assert write_again.returncode == 0, write_again.stderr
    rewritten_text = readme_copy.read_text(encoding="utf-8")
    assert rewritten_text[: rewritten_text.index(rls.START_MARKER)] == before_marker
    assert rewritten_text[rewritten_text.index(rls.END_MARKER) + len(rls.END_MARKER) :] == after_marker

    # Direction A1: fake language added to a DP-01 copy -> output changes and --check exits 1.
    fake_dp01 = copy.deepcopy(rls.load_dp01())
    fake_dp01["fact_vocabulary"]["suffixes"][".zig"] = {"role": "source", "language": "zig"}
    dp01_copy = tmp_path / "DP-01.yml"
    dp01_copy.write_text(yaml.safe_dump(fake_dp01, sort_keys=False, allow_unicode=True), encoding="utf-8")

    baseline_section = rls.render_section()
    mutated_section = rls.render_section(dp01=fake_dp01)
    assert mutated_section != baseline_section
    assert ".zig" in mutated_section
    drift_dp01 = _run_script("--check", "--readme", str(readme_copy), "--dp01", str(dp01_copy))
    assert drift_dp01.returncode == 1
    assert ".zig" in drift_dp01.stderr

    # Direction A2: suffix dropped from registry (monkeypatch) -> output changes and --check exits 1.
    reduced_registry = {k: v for k, v in _SYNTAX_BY_SUFFIX.items() if k != ".lua"}
    monkeypatch.setattr(rls, "_SYNTAX_BY_SUFFIX", reduced_registry)
    assert rls.render_section() != baseline_section
    ok, diff = rls.sync_readme(readme_copy, check=True)
    assert not ok
    assert diff
    assert rls.main(["--check", "--readme", str(readme_copy)]) == 1
    monkeypatch.undo()

    # Direction B: hand-editing one cell inside the rendered section -> --check exits 1.
    assert "| **Python** |" in synced_text
    hand_edited = synced_text.replace("| **Python** | `.py` | `framework` |", "| **Python** | `.py` | `structure` |", 1)
    assert hand_edited != synced_text
    readme_copy.write_text(hand_edited, encoding="utf-8")
    drift_hand = _run_script("--check", "--readme", str(readme_copy))
    assert drift_hand.returncode == 1
    assert "Python" in drift_hand.stderr


def test_3_levels_are_derived_not_declared() -> None:
    """S25.22 §6.3: Levels are derived from registry + models (structure -> framework; .dart -> below cut)."""
    rls = _load_renderer()
    dp01 = rls.load_dp01()

    # Lua is in the Stage 1 code-index registry and has no framework model -> `structure`.
    assert (
        rls.derive_language_level("lua", [".lua"], _SYNTAX_BY_SUFFIX, FRAMEWORK_MODELS)
        == rls.LEVEL_STRUCTURE
    )
    rendered_base = rls.render_section(dp01=dp01)
    assert "| **Lua** | `.lua` | `structure` |" in rendered_base

    # Adding a fake model targeting `lua` promotes it automatically to `framework`.
    fake_lua_model = FrameworkModel(
        model_id="lapis.route",
        framework="web_lua",
        languages=frozenset({"lua"}),
        binding=Binding(imports=("lapis",)),
        rule={"rule": {"pattern": "app:get($P, $$$)"}},
        emit=Emit(kind="endpoint", name="GET {path}", tokens=("inbound_port",), path="P"),
        doc_key="lapis.routing",
        required=("P",),
    )
    extended_models = (*FRAMEWORK_MODELS, fake_lua_model)
    assert (
        rls.derive_language_level("lua", [".lua"], _SYNTAX_BY_SUFFIX, extended_models)
        == rls.LEVEL_FRAMEWORK
    )
    rendered_promoted = rls.render_section(dp01=dp01, models=extended_models)
    assert "| **Lua** | `.lua` | `framework` |" in rendered_promoted
    assert "`lapis`" in rendered_promoted

    # `.dart` is in DP-01 (`role: source`) with no registry suffix -> `below_cut` & "undetermined".
    assert (
        rls.derive_language_level("dart", [".dart"], _SYNTAX_BY_SUFFIX, FRAMEWORK_MODELS)
        == rls.LEVEL_BELOW_CUT
    )
    assert "| **Dart** | `.dart` | `below_cut` |" in rendered_base
    assert "undetermined" in rendered_base


def test_4_every_limitation_collects_and_every_kept_reader_exists() -> None:
    """S25.22 §6.4: Every LIMITATIONS node ID is collectable by pytest; every KEPT_READERS module exists."""
    rls = _load_renderer()
    assert rls.LIMITATIONS, "LIMITATIONS must not be empty"
    node_ids = [lim.test_node_id for lim in rls.LIMITATIONS]
    assert all(nid.strip() for nid in node_ids)

    unique_ids = list(dict.fromkeys(node_ids))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", *unique_ids],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert done.returncode == 0, f"pytest --collect-only failed:\n{done.stdout}\n{done.stderr}"
    collected = {line.strip() for line in done.stdout.splitlines() if "::" in line}
    missing = [nid for nid in unique_ids if nid not in collected]
    assert missing == [], f"Uncollectable LIMITATIONS node IDs: {missing}"

    assert rls.KEPT_READERS, "KEPT_READERS must not be empty"
    for reader in rls.KEPT_READERS:
        mod_path = REPO_ROOT / reader.module
        assert mod_path.is_file(), f"KEPT_READERS module missing on disk: {reader.module}"
        tree = ast.parse(mod_path.read_text(encoding="utf-8"))
        defined = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }
        assert reader.symbol in defined, f"Symbol {reader.symbol!r} not found in {reader.module}"


def test_5_no_below_cut_framework_has_a_model() -> None:
    """S25.22 §6.5: No entry in BELOW_CUT_FRAMEWORKS matches any model's `framework` or `model_id` prefix."""
    rls = _load_renderer()
    assert rls.BELOW_CUT_FRAMEWORKS, "BELOW_CUT_FRAMEWORKS must not be empty"
    model_names: set[str] = set()
    for model in FRAMEWORK_MODELS:
        model_names.update(_norm_tokens(model.framework))
        model_names.update(_norm_tokens(model.model_id.split(".", 1)[0]))

    collisions: list[str] = []
    for item in rls.BELOW_CUT_FRAMEWORKS:
        if _norm_tokens(item.name) & model_names:
            collisions.append(item.name)
    assert collisions == [], f"Below-cut frameworks unexpectedly have models: {collisions}"


def test_6_readme_has_no_all_languages_claim_and_script_is_clean() -> None:
    """S25.22 §6.6 & §4: README never claims 'mọi ngôn ngữ'/'all languages'; script never imports tests/ or URLs."""
    rls = _load_renderer()
    for label, text in (("README.md", README_PATH.read_text(encoding="utf-8")), ("rendered", rls.render_section())):
        low = text.lower()
        assert "mọi ngôn ngữ" not in low, f"{label} must not contain 'mọi ngôn ngữ'"
        assert "all languages" not in low, f"{label} must not contain 'all languages'"

    script_text = SCRIPT_PATH.read_text(encoding="utf-8")
    assert "http://" not in script_text, "render_language_support.py must not contain http:// URLs"
    assert "https://" not in script_text, "render_language_support.py must not contain https:// URLs"
    assert "except Exception" not in script_text, "render_language_support.py must not use broad except Exception"

    tree = ast.parse(script_text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("tests"), f"Script imports from tests/: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.startswith("tests"), f"Script imports from tests/: {mod}"
