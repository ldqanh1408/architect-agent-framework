"""Agent Skill frame catalog: dynamic discovery, per-frame validation, normalized projection.

Frame leaves are discovered from ``FRAME_ROOTS`` (``exported_skills/domains`` and ``exported_skills/tasks``)
and validated against ``contracts/schemas/``. Validation is per frame and produces frame-scoped diagnostics;
unsafe roots, symlinked roots/groups/leaves, shared-content tampering and unsafe descriptor paths fail closed.

``frame_projection()`` is a thin, non-persistent composition over the existing authorities:

* :meth:`FrameCatalog.enumerate_leaf_frames` — dynamic discovery from the declared roots;
* :class:`FrameDescriptorLoader` — the single parsed/validated descriptor-pair loader;
* configured skill roots (S10.4) and workspace skill directories for observed
  body/payload availability (read-only existence observation, no package registry).

It performs no writes, keeps no projection cache (so every call re-runs discovery/validation
for changed leaves) and defines no second validation path or catalogue. The workspace field is
``contribution: "defined"|"none"|null`` (null = no valid template declaration; the Lead-amended
interface enum). CLI/MCP/Console still consume ``enumerate_leaf_frames()``; migrating those
consumers to the projection is a tracked follow-up — the projection is a *single provider,
consumers pending*. Contract capability semantics stay owned by
``SkillBridge``/``ParameterizedContractResolver``; the projection only reports observed facts
with the existing DTO vocabulary (``capability_state``, ``execution_mode``,
``missing_required_payload``).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml  # noqa: F401  (tests patch frame_catalog.yaml)

from architect_framework.infrastructure.skills.frame_catalog_io import (  # noqa: F401  (names re-exported for existing importers and tests)
    CANONICAL_SHARED_ROOT,
    DESCRIPTOR_PAIR,
    EXPORTED_SKILLS_ROOT,
    FRAME_ROOTS,
    SCHEMA_ROOT,
    YAML_LOADER,
    FrameDescriptorLoader,
    _DESCRIPTORS,
    _PARSED_YAML,
    _VALIDATORS,
    _load_yaml,
    _parse_yaml_bytes,
    _safe_relative_reference,
    _safe_write_pattern,
    _validator_for,
)
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.skills.frame_catalog_discovery import FrameCatalogDiscovery
from architect_framework.infrastructure.skills.frame_catalog_projection import FrameCatalogProjection
from architect_framework.infrastructure.skills.frame_catalog_validation import FrameCatalogValidation


class FrameCatalog(FrameCatalogProjection, FrameCatalogValidation, FrameCatalogDiscovery):
    """Discovers and validates Agent Skill frame leaves; exposes a normalized projection."""

    def derived(self, run: Any = None, *, derived_root: Path | str | None = None, environ: Any = None, home: Path | None = None) -> dict[str, Any]:
        """The derived catalog (S10.7): load the run's pinned snapshot (failing closed if missing/tampered), else derive from skill roots and write once.

        `run` is a mapping or an object with `catalog_digest`; the folder is `<derived_root>/<digest>/`; defaults to workspace layout (`derived_dir`).
        """
        import json  # noqa: PLC0415

        from architect_framework.infrastructure.skills import catalog_deriver, skill_roots  # noqa: PLC0415  # justified: the deriver imports the validators of this module

        if derived_root is None:
            from architect_framework.application.workspace_layout import layout_for  # noqa: PLC0415

            derived_root = layout_for(self.workspace_root).path("derived_dir")

        root = Path(derived_root)
        pinned = run.get("catalog_digest") if isinstance(run, dict) else getattr(run, "catalog_digest", None)
        folder: Path | None = None
        if pinned is not None and pinned != "":
            pinned_str = str(pinned)
            if not re.fullmatch(r"[A-Za-z0-9_-]+", pinned_str):
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe pinned catalog digest: {pinned!r}")
            folder = root / pinned_str
            if folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Derived catalog snapshot may not be a symlink: {folder}")
            if not folder.is_dir():
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Pinned catalog snapshot is missing: {folder}")
        if folder is None:
            roots = skill_roots.resolve(self.bundled_root, environ, home)
            folder, _ = catalog_deriver.derive_and_write(root, roots, self.plugin_root)
        out: dict[str, Any] = {"catalog_digest": folder.name, "path": str(folder)}
        for name in catalog_deriver.FILES:
            file_path = folder / name
            if file_path.is_symlink() or getattr(file_path, "is_junction", lambda: False)():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Derived catalog file may not be a symlink: {file_path}")
            if not file_path.is_file():
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Derived catalog snapshot {folder} is missing {name}")
            try:
                parsed = json.loads(file_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Derived catalog file {file_path} is corrupt: {exc}") from exc
            if not isinstance(parsed, dict):
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Derived catalog file {file_path} must be a JSON object")
            if parsed.get("catalog_digest") != folder.name:
                raise SchemaError(
                    "ERR-CATALOG-DERIVATION-FAILED",
                    f"Derived catalog file {file_path} has mismatched catalog_digest",
                )
            out[name.split(".")[0]] = parsed
        manifest = out.get("manifest") or {}
        if not isinstance(manifest.get("roots"), list) or not isinstance(manifest.get("leaves"), list):
            raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Derived catalog manifest in {folder} failed integrity check")
        return out

    def load_domain_archetypes(self) -> dict[str, Any]:
        """Return the validated domain-skill leaves as the Stage 0 archetype set from derived()."""
        derived = self.derived()
        cat = derived.get("catalog") or {}
        archetypes: list[dict[str, Any]] = []
        for domain in cat.get("domains") or []:
            cluster_id = str(domain.get("cluster_id") or "")
            for leaf in domain.get("leaves") or []:
                item = dict(leaf)
                item["skill_id"] = str(leaf.get("skill_id") or leaf.get("id") or "")
                item["kind"] = "domain"
                item["cluster_id"] = cluster_id
                archetypes.append(item)
        archetypes.sort(key=lambda a: a["skill_id"])
        return {
            "source": str(derived.get("path") or "derived"),
            "count": len(archetypes),
            "sha256": str(derived.get("catalog_digest") or ""),
            "archetypes": archetypes,
        }


__all__ = ["FrameCatalog", "FrameDescriptorLoader"]
