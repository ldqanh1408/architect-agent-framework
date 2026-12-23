"""Shared helpers for the Plan A frame acceptance tests (split from one module to keep each under 60 s)."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from architect_framework.infrastructure.skills.frame_catalog import (
    FrameCatalog,
)
from architect_framework.infrastructure.skills.skill_bridge import (
    ParameterizedContractResolver,
    SharedTemplateAndAssetResolver,
)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SUBTREES = ("exported_skills", "contracts", "skills")
DOMAIN_ROOT = Path("exported_skills") / "domains"
TASK_ROOT = Path("exported_skills") / "tasks"
DESCRIPTOR_PAIR = {"skill-contract.yml", "workspace-template.yml"}
PROBE_SKILL = "acceptance-probe-skill"
PROBE_GROUP = "99-acceptance-probe"


def _copy_plugin(target: Path) -> Path:
    """Copy the shipped plugin surface needed for frame/contract resolution."""
    plugin = target / "plugin"
    plugin.mkdir(parents=True, exist_ok=True)
    for name in PLUGIN_SUBTREES:
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, plugin / name)
    return plugin


def _frame_dirs(plugin: Path, kind: str) -> list[tuple[str, str, Path]]:
    root = plugin / (DOMAIN_ROOT if kind == "domain" else TASK_ROOT)
    found: list[tuple[str, str, Path]] = []
    if not root.is_dir():
        return found
    for group in sorted(root.iterdir()):
        if group.is_dir():
            for frame in sorted(group.iterdir()):
                if frame.is_dir():
                    found.append((group.name, frame.name, frame))
    return found


def _first_frame(plugin: Path, kind: str = "domain") -> Path:
    frames = _frame_dirs(plugin, kind)
    if not frames:
        raise AssertionError(f"no {kind} frames discovered under {plugin}")
    return frames[0][2]


def _load_yaml(path: Path) -> dict:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise AssertionError(f"{path} did not parse to a mapping")
    return loaded


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _clone_frame(plugin: Path, kind: str, group: str, skill_id: str, owns_fragment: str) -> Path:
    """Create a new valid frame by cloning a real one and re-identifying it."""
    source = _first_frame(plugin, kind)
    root = plugin / (DOMAIN_ROOT if kind == "domain" else TASK_ROOT) / group / skill_id
    root.mkdir(parents=True, exist_ok=False)
    contract = _load_yaml(source / "skill-contract.yml")
    contract["skill"] = skill_id
    contract["kind"] = kind
    if kind == "domain":
        owns_dir = f"architecture/02-domains/{group}/{{submodule}}/{skill_id}/"
        contract["owns"] = [f"<output_root>/{owns_fragment}/**", owns_dir]
        contract["cluster_id"] = group
    else:
        contract["family_id"] = group
    _write_yaml(root / "skill-contract.yml", contract)
    if kind == "domain":  # a task leaf has the contract only (SPEC_10 S10.1)
        template = _load_yaml(source / "workspace-template.yml")
        template["skill"] = skill_id
        template["cluster"] = group
        template["kind"] = kind
        template["owns_root"] = f"architecture/02-domains/{group}/{{submodule}}/{skill_id}/"
        _write_yaml(root / "workspace-template.yml", template)
    return root


def _audit(catalog: FrameCatalog) -> dict:
    return catalog.audit_frames_integrity()


def _resolver(plugin: Path, workspace: Path) -> ParameterizedContractResolver:
    asset_resolver = SharedTemplateAndAssetResolver(workspace, plugin)
    return ParameterizedContractResolver(workspace, plugin, plugin / "contracts", asset_resolver)


def _resolve(plugin: Path, workspace: Path, frame: Path, skill_id: str, *, body_present: bool = False):
    contract_path = frame / "skill-contract.yml"
    import hashlib

    contract = _load_yaml(contract_path)
    digest = hashlib.sha256(contract_path.read_bytes()).hexdigest()
    meta = {
        "contract": contract,
        "contract_path": contract_path.relative_to(plugin).as_posix(),
        "contract_sha256": digest,
        "package_id": "acceptance-probe",
        "version": "v2",
    }
    if body_present:
        meta["body_sha256"] = hashlib.sha256(b"# SDK body\n").hexdigest()
    return _resolver(plugin, workspace).resolve(
        skill_id,
        "architecture/00-overview/overview.md",
        active_skill_meta=meta,
        skill_state="ACTIVE" if body_present else "EMPTY_FRAME",
        page_class_hint="overview",
    )
