"""Shared asset resolver and Contract Origin Ledger.

Invariants:
1. frame_safe may fallback only to asset with same expected identity.
2. required resources never fallback across identity or root.
3. exported_skills/_shared/ is canonical shared package content, not payload source.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from architect_framework.domain.errors import BridgeError, SecurityError
from architect_framework.infrastructure.skills.frame_catalog_io import CANONICAL_SHARED_ROOT, resolve_plugin_root


def required_template(slot: dict[str, Any], page_class: str) -> str:
    from architect_framework.application.stages.stage2_derived_plan import slot_template  # noqa: PLC0415

    template = slot_template(slot, page_class)
    if not template:
        raise BridgeError(
            "ERR-FRAME-INVALID",
            f"Slot {slot.get('path', '')!r} has no template for {page_class!r} in page-classes.yml",
        )
    return template


@dataclass(frozen=True)
class ResolvedAsset:
    asset_id: str
    asset_class: str  # frame_safe | required | neutral_descriptor
    origin: str  # plugin_shared | external_package | leaf | root_shared
    resolved_path: str
    sha256: str
    expected_identity: str
    fallback_used: bool = False
    fallback_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_template_headings(template_source: str | Path | bytes | ResolvedAsset) -> list[str]:
    """Extract required H2 headings in order from a template (SPEC_17 S17.3)."""
    from architect_framework.application.markdown_meta import headings

    if isinstance(template_source, ResolvedAsset):
        text = Path(template_source.resolved_path).read_text(encoding="utf-8")
    elif isinstance(template_source, Path):
        text = template_source.read_text(encoding="utf-8")
    elif isinstance(template_source, bytes):
        text = template_source.decode("utf-8")
    elif "\n" in template_source or "\r" in template_source:
        text = template_source
    elif Path(template_source).is_file():
        text = Path(template_source).read_text(encoding="utf-8")
    else:
        text = template_source
    return [heading.title for heading in headings(text, {2}) if heading.title]


class AssetResolver:
    """Resolves template, contract, and reference assets according to class and provenance rules."""

    def __init__(self, workspace_root: Path | str, external_package_root: Path | str | None = None, plugin_root: Path | str | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.plugin_root = resolve_plugin_root(plugin_root)
        self.bundled_assets_dir = self.plugin_root / CANONICAL_SHARED_ROOT / "assets"
        self.shared_templates_dir = self.plugin_root / "skills" / "_shared" / "assets"

        self.external_package_root = Path(external_package_root).resolve() if external_package_root else None
        self.origin_ledger: list[ResolvedAsset] = []

    def resolve_template(
        self,
        template_id: str,
        asset_class: str = "frame_safe",
        leaf_folder: Path | str | None = None,
        skill_root: Path | str | None = None,
    ) -> ResolvedAsset:
        if ".." in template_id or template_id.startswith(("/", "\\")):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path traversal in template identity: {template_id}")

        if template_id.startswith("_shared/assets/"):
            clean_name = template_id[len("_shared/assets/"):]
        elif template_id.startswith("skills/_shared/assets/"):
            clean_name = template_id[len("skills/_shared/assets/"):]
        else:
            clean_name = Path(template_id).name
        if not clean_name.endswith(".md"):
            clean_name = f"{clean_name}.md"

        if asset_class == "required":
            candidates: list[tuple[Path, str]] = []
            if leaf_folder:
                candidates.append((Path(leaf_folder) / clean_name, "external_package"))
            if skill_root:
                candidates.extend((
                    (Path(skill_root) / "_shared" / "assets" / clean_name, "external_package"),
                    (Path(skill_root) / "assets" / clean_name, "external_package"),
                ))
            if self.external_package_root:
                candidates.extend((
                    (self.external_package_root / "_shared" / "assets" / clean_name, "external_package"),
                    (self.external_package_root / "assets" / clean_name, "external_package"),
                ))
            for candidate, origin in candidates:
                if candidate.is_file() and not candidate.is_symlink():
                    digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
                    resolved = ResolvedAsset(
                        asset_id=template_id,
                        asset_class=asset_class,
                        origin=origin,
                        resolved_path=candidate.as_posix(),
                        sha256=digest,
                        expected_identity=template_id,
                        fallback_used=False,
                    )
                    self.origin_ledger.append(resolved)
                    return resolved
            raise BridgeError("ERR-SCHEMA-VALIDATION-FAILED", f"Required resource '{template_id}' is unavailable")

        # 3-tier resolution order (SPEC_10 S10.8):
        # 1. Leaf's own folder
        # 2. Root's _shared/assets/
        # 3. Bundled exported_skills/_shared/assets/ (with fallback to skills/_shared/assets)
        candidates = []
        if leaf_folder:
            leaf_p = Path(leaf_folder)
            candidates.append((leaf_p / clean_name, "leaf"))
            if template_id != clean_name and (leaf_p / template_id).is_file():
                candidates.append((leaf_p / template_id, "leaf"))
        if skill_root:
            root_p = Path(skill_root)
            candidates.append((root_p / "_shared" / "assets" / clean_name, "root_shared"))
            candidates.append((root_p / "assets" / clean_name, "root_shared"))
        if self.external_package_root:
            candidates.append((self.external_package_root / "_shared" / "assets" / clean_name, "external_package"))
            candidates.append((self.external_package_root / "assets" / clean_name, "external_package"))
        if self.bundled_assets_dir:
            candidates.append((self.bundled_assets_dir / clean_name, "plugin_shared"))
        if self.shared_templates_dir:
            candidates.append((self.shared_templates_dir / clean_name, "plugin_shared"))

        for candidate, origin in candidates:
            if candidate.is_file() and not candidate.is_symlink():
                digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
                resolved = ResolvedAsset(
                    asset_id=template_id,
                    asset_class=asset_class,
                    origin=origin,
                    resolved_path=candidate.as_posix(),
                    sha256=digest,
                    expected_identity=template_id,
                    fallback_used=False,
                )
                self.origin_ledger.append(resolved)
                return resolved

        raise BridgeError("ERR-ASSET-NOT-FOUND", f"Asset {template_id} not found; identity-safe resolution failed.")

    def resolve_slot_template(
        self,
        slot: dict[str, Any],
        leaf_folder: Path | str | None = None,
        skill_root: Path | str | None = None,
    ) -> ResolvedAsset | None:
        """Resolves template for a slot per SPEC_10 S10.8 and SPEC_17 S17.3."""
        from architect_framework.domain.frame_constants import NON_PROSE_SLOT_KINDS  # noqa: PLC0415

        kind = slot.get("kind", "")
        if kind in NON_PROSE_SLOT_KINDS:
            return None

        template_ref = slot.get("template")
        page_class = slot.get("page_class")
        if not template_ref and not page_class:
            path = slot.get("path", "")
            raise BridgeError("ERR-FRAME-INVALID", f"Slot {path!r} has neither template nor page_class (reason: template)")

        template_ref = required_template(slot, page_class or "")

        return self.resolve_template(
            template_ref,
            asset_class="frame_safe",
            leaf_folder=leaf_folder,
            skill_root=skill_root,
        )

    def headings_for_slot(
        self,
        slot: dict[str, Any],
        leaf_folder: Path | str | None = None,
        skill_root: Path | str | None = None,
    ) -> list[str]:
        """Return required H2 headings in order for a slot (SPEC_17 S17.3)."""
        resolved = self.resolve_slot_template(slot, leaf_folder=leaf_folder, skill_root=skill_root)
        if resolved is None:
            return []
        return extract_template_headings(resolved)


__all__ = ["AssetResolver", "ResolvedAsset", "extract_template_headings"]
