"""The shared files the frame catalog ships, counted from git (P05-31, S25.8).

The frame-lock manifest that once pinned this number was deleted by P05-18, so the shipped content is the only source:
`git ls-files exported_skills/_shared`. Files were added by P04-19 (ce3f573f) and FIX-P04-09-3 (353cea1a).
"""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent


def shared_file_count(root: Path = REPO_ROOT) -> int:
    """How many files are shipped under exported_skills/_shared (tracked + uncommitted non-ignored additions)."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "exported_skills/_shared"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    return len({name for name in listed.split(b"\0") if name})


def bundled_skill_fixture():
    """Use the real package fixture for the duration of a CLI or MCP test."""
    from architect_framework.infrastructure.skills import frame_catalog_discovery

    return mock.patch.object(frame_catalog_discovery, "EXPORTED_SKILLS_ROOT", "tests/fixtures/skill-roots/full_package_min")


@contextmanager
def pipeline_skill_fixture(root: Path):
    """Run a pipeline with the minimal package and restore the application ports."""
    from architect_framework.application import ports as app_ports
    from architect_framework.infrastructure.skills import catalog_deriver
    from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
    from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
    from architect_framework.interfaces import bootstrap

    with bundled_skill_fixture():
        fc = FrameCatalog(root, REPO_ROOT)
        resolver = AssetResolver(root, fc.bundled_root)
        assets = fc.shared_dir / "assets"
        full_schema = REPO_ROOT / "contracts" / "schemas" / "document-tree.schema.json"
        base_tree = catalog_deriver.assemble_document_tree_from_root(REPO_ROOT / "exported_skills", full_schema)

        def fixture_tree(leaves: list[dict[str, Any]], shared_dirs: list[Path], schema_path: Path) -> dict[str, Any]:
            import copy

            from architect_framework.application.stages.stage2_derived_plan import slot_template

            tree = copy.deepcopy(base_tree)
            filtered_bands = []
            for band in tree["bands"]:
                kept = [
                    slot
                    for slot in band["slots"]
                    if (tpl := slot_template(slot, slot.get("page_class"))) and (assets / tpl).is_file()
                ]
                if kept:
                    filtered_bands.append({**band, "slots": kept})
            tree["bands"] = filtered_bands
            if not any(band["slots"] for band in tree["bands"]):
                raise AssertionError(f"No document slots match the fixture assets in {assets}")
            return tree

        with (
            mock.patch.object(catalog_deriver, "assemble_document_tree", fixture_tree),
            mock.patch.object(bootstrap, "asset_resolver_for", return_value=resolver),
            mock.patch.dict(app_ports._BOUND),
        ):
            app_ports.bind_ports(frame_catalog=fc, asset_resolver=resolver)
            yield fc, resolver
