"""What the runtime itself wrote into the workspace, so that a scan of the sources never mistakes it for a source (M7-01).

These are the pages of the plan, the generated files named by ``contracts/workspace-layout.yml`` and, once a plan exists,
everything in the artifact roots (a half-written page of a dead worker is debris, not a source).
"""

from __future__ import annotations

from pathlib import Path

from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import layout_for


def _norm_rel(path: str) -> str:
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


class GeneratedOutputs:
    """Membership test: a path is generated when it is a planned page, a generated file, or inside an artifact/control root."""

    def __init__(self, files: frozenset[str], roots: tuple[str, ...]) -> None:
        self.files = files
        self.roots = roots

    def __contains__(self, rel_path: object) -> bool:
        if not isinstance(rel_path, str):
            return False
        norm = _norm_rel(rel_path)
        if norm in self.files:
            return True
        return any(
            norm == prefix or norm.startswith(f"{prefix}/")
            for prefix in (_norm_rel(root).rstrip("/") for root in self.roots)
            if prefix
        )


def generated_outputs(workspace_root: Path | str) -> GeneratedOutputs:
    """Return runtime-written files and directories that must never be treated as sources (S08.4)."""
    layout = layout_for(workspace_root)
    preview = read_state_json(layout.path("tree_preview"), "tree_preview")
    pages = {
        _norm_rel(str(n["path"]))
        for n in (preview or {}).get("nodes") or []
        if isinstance(n, dict) and n.get("path")
    }
    gen_files = {_norm_rel(str(f)) for f in layout.spec.get("generated_files") or () if f}
    raw_roots = [str(r) for r in layout.spec.get("artifact_roots") or () if r]
    raw_roots.append(layout.root_name)
    legacy = str(layout.spec.get("legacy_archive_root") or "").strip()
    if legacy:
        raw_roots.append(legacy)
    roots = tuple(f"{_norm_rel(r).rstrip('/')}/" for r in dict.fromkeys(raw_roots) if _norm_rel(r).strip("/"))
    return GeneratedOutputs(frozenset(pages | gen_files), roots)


__all__ = ["GeneratedOutputs", "generated_outputs"]
