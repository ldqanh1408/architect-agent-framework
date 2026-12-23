"""Discover and validate the leaves of one skill root (SPEC_10 S10.1, S10.11, task P04-03).

A root holds `domains/<NN_domain>/<leaf>/` and `tasks/<NN_family>/<leaf>/`. Files at the root level (`agent.md`, `release-manifest.yml`, `sbom.cdx.json`,
`provenance.intoto.jsonl`, `README.md`) are ignored, never a rejection. An `orchestration/` folder is skipped and named: 1.0.0 has no orchestration kind.
A leaf that fails validation is listed in `rejected` with one error naming its file; the others stay usable. Package files inside a leaf are allowed and
never parsed. The root is only read.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.skills.frame_catalog_io import (
    FrameDescriptorLoader,
    is_router_index_contract,
)
from architect_framework.infrastructure.skills.frame_catalog_validation import FrameCatalogValidation

KINDS = (("domains", "domain"), ("tasks", "task"))
SKIPPED_FOLDERS = ("orchestration",)


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _first_symlink_under(folder: Path) -> Path | None:
    """Return the first symlink or junction found inside a leaf folder without following links."""
    stack = [folder]
    while stack:
        current = stack.pop()
        for entry in sorted(current.iterdir()):
            if _is_link(entry):
                return entry
            if entry.is_dir():
                stack.append(entry)
    return None


def _validate_and_collect_leaf(
    leaf: Path,
    *,
    kind: str,
    rel_path: str,
    default_group: str,
    plugin_root: Path | str,
    checker: FrameCatalogValidation,
    leaves: list[dict[str, str]],
    rejected: list[dict[str, str]],
    is_pack: bool = False,
) -> None:
    frame = {"skill_id": leaf.name, "kind": kind, "group_id": default_group, "rel_path": rel_path}
    if _is_link(leaf):
        rejected.append({**frame, "code": "ERR-UNAUTHORIZED-WRITE", "message": f"{leaf}: symlinked leaf directory is forbidden"})
        return
    if not leaf.is_dir():
        return
    try:
        bad_link = _first_symlink_under(leaf)
    except OSError as exc:
        rejected.append({**frame, "code": "ERR-UNAUTHORIZED-WRITE", "message": f"{leaf}: unreadable leaf directory: {exc}"})
        return
    if bad_link is not None:
        rejected.append({**frame, "code": "ERR-UNAUTHORIZED-WRITE", "message": f"{bad_link}: symlink inside leaf is forbidden"})
        return
    if is_router_index_contract(leaf / "skill-contract.yml"):
        return
    try:
        descriptors = FrameDescriptorLoader(leaf, plugin_root).load_descriptors()
        if is_pack:
            contract = descriptors["skill-contract.yml"]["parsed"]
            group_key = "cluster_id" if kind == "domain" else "family_id"
            frame["group_id"] = str(contract.get(group_key) or default_group)
        checker._semantic_checks(frame, descriptors)  # noqa: SLF001  # justified: one rule set for the catalog and for a root
    except (SchemaError, SecurityError) as exc:
        rejected.append({**frame, "code": getattr(exc, "code", "ERR-FRAME-INVALID"), "message": getattr(exc, "message", str(exc))})
        return
    leaves.append({**frame, "key": f"{kind}:{frame['group_id']}/{leaf.name}"})


def discover(root: Path | str, plugin_root: Path | str) -> dict[str, Any]:
    """`{leaves, rejected, skipped, counts}` for one root; `plugin_root` supplies the frame schemas."""
    base = Path(root)
    checker = FrameCatalogValidation()
    leaves: list[dict[str, str]] = []
    rejected: list[dict[str, str]] = []
    skipped = [{"folder": name, "reason": "not used in 1.0.0"} for name in SKIPPED_FOLDERS if (base / name).is_dir()]
    for folder, kind in KINDS:
        top = base / folder
        if _is_link(top):
            rejected.append({
                "skill_id": folder,
                "kind": kind,
                "group_id": "",
                "rel_path": folder,
                "code": "ERR-UNAUTHORIZED-WRITE",
                "message": f"{top}: symlinked {folder} folder is forbidden",
            })
            continue
        if not top.is_dir():
            continue
        for group in sorted(p for p in top.iterdir() if not p.name.startswith("_")):
            if _is_link(group):
                rejected.append({
                    "skill_id": group.name,
                    "kind": kind,
                    "group_id": group.name,
                    "rel_path": f"{folder}/{group.name}",
                    "code": "ERR-UNAUTHORIZED-WRITE",
                    "message": f"{group}: symlinked group directory is forbidden",
                })
                continue
            if not group.is_dir():
                continue
            for leaf in sorted(group.iterdir()):
                _validate_and_collect_leaf(
                    leaf,
                    kind=kind,
                    rel_path=f"{folder}/{group.name}/{leaf.name}",
                    default_group=group.name,
                    plugin_root=plugin_root,
                    checker=checker,
                    leaves=leaves,
                    rejected=rejected,
                )

    packs_top = base / "packs"
    if _is_link(packs_top):
        rejected.append({
            "skill_id": "packs",
            "kind": "domain",
            "group_id": "",
            "rel_path": "packs",
            "code": "ERR-UNAUTHORIZED-WRITE",
            "message": f"{packs_top}: symlinked packs folder is forbidden",
        })
    elif packs_top.is_dir():
        for pack_dir in sorted(p for p in packs_top.iterdir() if not p.name.startswith("_")):
            if _is_link(pack_dir):
                rejected.append({
                    "skill_id": pack_dir.name,
                    "kind": "domain",
                    "group_id": pack_dir.name,
                    "rel_path": f"packs/{pack_dir.name}",
                    "code": "ERR-UNAUTHORIZED-WRITE",
                    "message": f"{pack_dir}: symlinked pack directory is forbidden",
                })
                continue
            if not pack_dir.is_dir():
                continue
            for folder, kind in KINDS:
                top = pack_dir / folder
                if _is_link(top):
                    rejected.append({
                        "skill_id": pack_dir.name,
                        "kind": kind,
                        "group_id": pack_dir.name,
                        "rel_path": f"packs/{pack_dir.name}/{folder}",
                        "code": "ERR-UNAUTHORIZED-WRITE",
                        "message": f"{top}: symlinked {folder} folder is forbidden",
                    })
                    continue
                if not top.is_dir():
                    continue
                for leaf in sorted(top.iterdir()):
                    _validate_and_collect_leaf(
                        leaf,
                        kind=kind,
                        rel_path=f"packs/{pack_dir.name}/{folder}/{leaf.name}",
                        default_group=pack_dir.name,
                        plugin_root=plugin_root,
                        checker=checker,
                        leaves=leaves,
                        rejected=rejected,
                        is_pack=True,
                    )

    counts = {"domain": sum(1 for x in leaves if x["kind"] == "domain"), "task": sum(1 for x in leaves if x["kind"] == "task"), "rejected": len(rejected)}
    return {"leaves": leaves, "rejected": rejected, "skipped": skipped, "counts": counts}
