"""Frame catalog construction, policy loading, leaf discovery and shared-tree audit."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.skills.frame_catalog_io import (
    CANONICAL_SHARED_ROOT,
    DESCRIPTOR_PAIR,
    EXPORTED_SKILLS_ROOT,
    LEAF_KIND_BY_FOLDER,
    SCHEMA_ROOT,
    _validator_for,
    is_router_index_contract,
    resolve_plugin_root,
)


class FrameCatalogDiscovery:
    """Discovers and validates Agent Skill frame leaves; exposes a normalized projection."""

    def __init__(self, workspace_root: Path | str, plugin_root: Path | str | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.plugin_root = resolve_plugin_root(plugin_root)
        self.contracts_dir = self.plugin_root / "contracts"
        self._exported_skills_dir: Path | None = None
        self._projection_cache: tuple[str, dict[str, Any]] | None = None

    def _policy_dir(self, rel: str) -> Path:
        path = self.plugin_root / rel
        if path.is_symlink() or not path.is_dir():
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame directory missing/unsafe: {rel}")
        resolved = path.resolve()
        try:
            resolved.relative_to(self.plugin_root)
        except ValueError as exc:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Frame directory escapes plugin root: {rel}") from exc
        return resolved

    @property
    def bundled_root(self) -> Path:
        """Package root before validation by the discovery or skill-root resolver."""
        return self.plugin_root / EXPORTED_SKILLS_ROOT

    @property
    def exported_skills_dir(self) -> Path:
        if self._exported_skills_dir is None:
            self._exported_skills_dir = self._policy_dir(EXPORTED_SKILLS_ROOT)
        return self._exported_skills_dir

    @property
    def schemas_dir(self) -> Path:
        return self._policy_dir(SCHEMA_ROOT)

    @property
    def shared_dir(self) -> Path:
        return self.bundled_root / Path(CANONICAL_SHARED_ROOT).name

    # ------------------------------------------------------------------
    # Dynamic discovery
    # ------------------------------------------------------------------
    def enumerate_leaf_frames(self) -> list[dict[str, str]]:
        frames: list[dict[str, str]] = []
        for folder, kind in LEAF_KIND_BY_FOLDER.items():
            parent = self.bundled_root / folder
            if parent.is_symlink():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Frame root may not be a symlink: {parent}")
            if not parent.exists():
                continue
            resolved_parent = parent.resolve()
            try:
                resolved_parent.relative_to(self.exported_skills_dir)
            except ValueError as exc:
                raise SecurityError(
                    "ERR-UNAUTHORIZED-WRITE", f"Frame root escapes exported skills directory: {parent}"
                ) from exc
            parent = resolved_parent
            for group in sorted(os.listdir(parent)):
                group_path = parent / group
                if group_path.is_symlink():
                    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Frame group may not be a symlink: {group_path}")
                if not group_path.is_dir():
                    continue
                for skill_id in sorted(os.listdir(group_path)):
                    skill_path = group_path / skill_id
                    if skill_path.is_symlink():
                        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Skill frame may not be a symlink: {skill_path}")
                    if skill_path.is_dir():
                        if is_router_index_contract(skill_path / "skill-contract.yml"):
                            continue
                        frames.append(
                            {
                                "skill_id": skill_id,
                                "kind": kind,
                                "group_id": group,
                                "rel_path": skill_path.relative_to(self.exported_skills_dir).as_posix(),
                            }
                        )
        return frames

    # ------------------------------------------------------------------
    # Shared-content integrity
    # ------------------------------------------------------------------
    def _load_schema(self, filename: str) -> dict[str, Any]:
        path = self.schemas_dir / filename
        if not path.is_file() or path.is_symlink():
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame schema missing or unsafe: {path}")
        try:
            return dict(_validator_for(path.read_bytes(), str(path)).schema)
        except (OSError, SchemaError) as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Invalid frame schema {path}: {exc}") from exc

    def _audit_shared_tree(self) -> int:
        shared_dir = self.shared_dir
        resolved_shared = shared_dir.resolve()
        try:
            resolved_shared.relative_to(self.plugin_root)
        except ValueError as exc:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Shared content root escapes plugin root") from exc
        shared_dir = resolved_shared
        if not shared_dir.is_dir() or shared_dir.is_symlink():
            raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Canonical shared tree missing/unsafe: {shared_dir}")
        actual_count = 0
        for path in shared_dir.rglob("*"):
            if "__pycache__" in path.relative_to(shared_dir).parts:
                continue  # pip compiles installed modules; interpreter caches are not shared content
            if path.is_symlink():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink forbidden in shared content: {path}")
            if path.is_file():
                actual_count += 1
            elif not path.is_dir():
                raise SecurityError(
                    "ERR-UNAUTHORIZED-WRITE", f"Unsupported filesystem object in shared content: {path}"
                )
        return actual_count

    # ------------------------------------------------------------------
    # Per-frame validation
    # ------------------------------------------------------------------
    @staticmethod
    def _diagnostic(frame: dict[str, str], descriptor: str, error_code: str, message: str) -> dict[str, str]:
        return {
            "skill_id": frame["skill_id"],
            "kind": frame["kind"],
            "rel_path": frame["rel_path"],
            "descriptor": descriptor,
            "error_code": error_code,
            "message": message,
        }

    @staticmethod
    def _descriptor_hint(exc: Exception) -> str:
        message = getattr(exc, "message", str(exc))
        for name in DESCRIPTOR_PAIR:
            if name in message:
                return name
        return "leaf"

    @staticmethod
    def _quarantine_reason(folder: Path, allowed: set[str] | None = None) -> str | None:
        """Return a reason when a leaf is structurally unsafe; None otherwise. Package files in a leaf are allowed and never parsed (S10.1)."""
        if folder.is_symlink():
            return "frame leaf is a symlink"
        if not folder.is_dir():
            return "frame leaf is not a directory"
        try:
            entries = list(folder.iterdir())
        except OSError as exc:
            return f"frame leaf is unreadable: {exc}"
        for entry in entries:
            if entry.is_symlink():
                return f"frame leaf contains a symlinked entry: {entry.name}"
        return None
