"""Stage 2 materialization of the approved plan (task M3-06): all or nothing, and only what the plan owns.

The pages are written into a staging directory first and moved into place afterwards. A failure while moving removes
what was moved, so no half tree is left; a page that already exists is the person's and is never touched, which also
makes a second run with the same plan change nothing.
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from architect_framework.application.stages.stage0_variants import expand_variant_slots
from architect_framework.domain.errors import SchemaError, SecurityError


def _destination(root: Path, raw: str) -> Path:
    rel = PurePosixPath(raw.replace("\\", "/"))
    if not raw or rel.is_absolute() or Path(raw).is_absolute() or Path(raw).drive or ".." in rel.parts:
        raise SecurityError(
            "ERR-TREE-PATH-ESCAPE",
            f"Planned path {raw!r} is outside the workspace. Recovery: fix the plan and preview again.",
        )
    target = root.joinpath(*rel.parts)
    probe = root
    for part in rel.parts:
        probe = probe / part
        if probe.is_symlink():
            raise SecurityError(
                "ERR-TREE-PATH-ESCAPE",
                f"Planned path {raw!r} passes through a symbolic link. Recovery: remove the link or move the plan.",
            )
    return target


def _page(node: Mapping[str, Any]) -> bytes:
    return f"# {Path(str(node['path'])).stem}\n\n*Page Class: {node.get('page_class', '')}*\n".encode("utf-8")


def expand_variant_nodes(
    nodes: Sequence[Mapping[str, Any]],
    variants_map: Mapping[str, Any] | None = None,
    workspace_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Expand nodes containing ``{variant}`` placeholders (SPEC_10 S10.9)."""
    return expand_variant_slots(nodes, variants_map=variants_map, workspace_root=workspace_root)


def materialize_nodes(
    root: Path, nodes: Sequence[Mapping[str, Any]], staging_root: Path
) -> tuple[list[str], list[str]]:
    """Create the pages that do not exist yet. Returns ``(created, preserved)`` workspace-relative paths."""
    root = Path(root).resolve()
    if any("{variant}" in str(n.get("path", "")) for n in nodes):
        nodes = expand_variant_nodes(nodes, workspace_root=root)
    seen: dict[str, str] = {}
    for n in nodes:
        norm = str(n.get("path", "")).replace("\\", "/")
        nid = str(n.get("id") or norm)
        if norm in seen:
            raise SchemaError(
                "ERR-VARIANT-CONFLICT",
                f"Two slots expand to the same path {norm!r}: {seen[norm]!r} and {nid!r}.",
            )
        seen[norm] = nid
    targets = [(str(n["path"]), _destination(root, str(n["path"])), n) for n in nodes]
    preserved = [raw for raw, target, _ in targets if target.exists() or target.is_symlink()]
    fresh = [(raw, target, node) for raw, target, node in targets if raw not in preserved]
    staging = staging_root / f"staging-{uuid.uuid4().hex}"
    moved: list[Path] = []
    made_dirs: list[Path] = []
    try:
        for raw, _, node in fresh:
            staged = staging / PurePosixPath(raw.replace("\\", "/"))
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(_page(node))
        for raw, target, _ in fresh:
            missing = [p for p in reversed(target.parents) if not p.exists() and root in p.parents]
            target.parent.mkdir(parents=True, exist_ok=True)
            made_dirs.extend(missing)
            os.replace(staging / PurePosixPath(raw.replace("\\", "/")), target)
            moved.append(target)
    except BaseException:
        # justified: rollback boundary - a half-materialized tree must be unwound for KeyboardInterrupt/SystemExit too, then the original exception is re-raised
        for target in reversed(moved):
            target.unlink(missing_ok=True)
        for directory in reversed(made_dirs):
            try:
                directory.rmdir()
            except OSError:
                pass
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return [raw for raw, _, _ in fresh], preserved


__all__ = ["expand_variant_nodes", "materialize_nodes"]
