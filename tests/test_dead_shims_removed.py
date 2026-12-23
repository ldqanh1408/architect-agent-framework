"""P10-04: verify DD-05 redirect skills and callerless dead shims are absent while live modules import cleanly."""

from __future__ import annotations

import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REMOVED_ATTRS: tuple[tuple[str, str], ...] = (
    ("architect_framework.application.stages.stage4_verify", "Stage4VerificationService._canonical_json"),
    ("architect_framework.application.kernel.role_authz", "_ROLE_ALIASES"),
    ("architect_framework.application.stages.stage1_units", "HarvestClause"),
    ("architect_framework.application.stages.stage1_units", "HarvestLedger"),
    ("architect_framework.application.stages.stage1_harvest", "HarvestClause"),
    ("architect_framework.application.stages.stage1_harvest", "HarvestLedger"),
    ("architect_framework.application.stages", "HarvestClause"),
    ("architect_framework.application.stages", "HarvestLedger"),
    ("architect_framework.interfaces.hook_scope", "relative_targets"),
    ("architect_framework.interfaces.hook_scope", "_REPOSITORY_TOKENS"),
    ("architect_framework.application.decision_rail", "_LOCAL_HOSTS"),
    ("architect_framework.application.read_models.user_view", "_state_name"),
    ("architect_framework.application.stages.stage_runner", "StageExecutionService._open_plane_decision"),
    ("architect_framework.application.kernel.context_broker", "SkillContextPack.render_markdown"),
    ("architect_framework.application.ports", "FrameCatalogPort.load_frame_descriptor_states"),
)

CONSOLE_EXCLUDED = (
    "architect_framework/console/",
    "architect_framework/interfaces/console_composition.py",
    "architect_framework/application/console_commands.py",
    "architect_framework/application/console_attested.py",
)


def test_no_dd05_redirect_skills_ship() -> None:
    for tree in ("skills", ".dsh/skills"):
        base = ROOT / tree
        if not base.is_dir():
            continue
        for md in sorted(base.rglob("*.md")):
            text = md.read_text(encoding="utf-8")
            assert "Moved to /architect" not in text, f"DD-05 redirect skill still present: {md}"
            if md.name == "SKILL.md":
                assert "Moved to" not in "\n".join(text.splitlines()[:10]), f"Redirect SKILL.md found: {md}"


def test_removed_dead_shims_and_methods_are_absent() -> None:
    for mod_name, attr_path in REMOVED_ATTRS:
        obj: object = importlib.import_module(mod_name)
        parts = attr_path.split(".")
        for parent in parts[:-1]:
            obj = getattr(obj, parent)
        assert not hasattr(obj, parts[-1]), f"Dead shim still present: {mod_name}:{attr_path}"


def test_all_shipped_architect_framework_modules_import_cleanly() -> None:
    pkg = ROOT / "architect_framework"
    imported: list[str] = []
    for path in sorted(pkg.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if any(rel.startswith(prefix) or rel == prefix for prefix in CONSOLE_EXCLUDED):
            continue
        mod = rel.removesuffix(".py").replace("/", ".")
        if mod.endswith(".__init__"):
            mod = mod[: -len(".__init__")]
        loaded = importlib.import_module(mod)
        assert loaded is not None, f"Failed to import {mod}"
        imported.append(mod)
    assert imported, "Expected shipped architect_framework modules to be imported"
