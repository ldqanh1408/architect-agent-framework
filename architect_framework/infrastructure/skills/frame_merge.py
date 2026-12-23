"""Merge the leaves of every skill root into one effective set (SPEC_10 S10.4, S10.7; task P04-04).

Roots arrive in priority order, lowest first (the bundled root, then each user root as listed). A leaf is keyed `(kind, id)`; the id is `<domain>/<leaf>` for
a domain and `<family>/<leaf>` for a task. A higher-priority root replaces the whole leaf of a lower one and the manifest keeps both origins. Two leaves
of one kind with the same leaf name inside one root are a conflict: both are rejected with ERR-FRAME-INVALID naming both paths, never one picked.
A leaf that fails validation is listed in `rejected` and does not replace the leaf below it. Nothing is written.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from architect_framework.infrastructure.skills.root_discovery import discover
from architect_framework.infrastructure.skills.skill_roots import SkillRoot

MERGE_VERSION = "1"


def _digests(leaf_dir: Path) -> dict[str, str]:
    return {name: hashlib.sha256((leaf_dir / name).read_bytes()).hexdigest() for name in ("skill-contract.yml", "workspace-template.yml") if (leaf_dir / name).is_file()}


def _conflicts(found: dict[str, Any], root: Path) -> list[dict[str, str]]:
    """Leaves of one kind that share a leaf name inside this root, as ERR-FRAME-INVALID rows naming both paths."""
    by_name: dict[tuple[str, str], list[dict[str, str]]] = {}
    for leaf in found["leaves"]:
        by_name.setdefault((leaf["kind"], leaf["skill_id"]), []).append(leaf)
    rows = []
    for (kind, name), same in by_name.items():
        if len(same) > 1:
            paths = " and ".join(str(root / x["rel_path"]) for x in same)
            for leaf in same:
                rows.append({**leaf, "code": "ERR-FRAME-INVALID", "message": f"{root / leaf['rel_path']}: the {kind} leaf name {name!r} appears twice in one root ({paths}); no leaf is chosen"})
    return rows


def merge(roots: list[SkillRoot], plugin_root: Path | str) -> dict[str, Any]:
    """`{catalog_digest, roots, leaves, rejected, skipped}`; `leaves` is the effective set sorted by key."""
    effective: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    root_rows: list[dict[str, Any]] = []
    for priority, root in enumerate(roots):
        if not root.valid:
            root_rows.append({"path": root.path, "origin": root.origin, "priority": priority, "valid": False, "reason": root.reason, "digest": None})
            continue
        base = Path(root.path)
        found = discover(base, plugin_root)
        conflicts = _conflicts(found, base)
        conflicted = {c["rel_path"] for c in conflicts}
        root_rejected = [*found["rejected"], *conflicts]
        rejected.extend({**row, "origin_root": root.path} for row in root_rejected)
        skipped.extend({**item, "root": root.path} for item in found["skipped"])
        accepted = [leaf for leaf in found["leaves"] if leaf["rel_path"] not in conflicted]
        digest_entries: list[str] = []
        for leaf in accepted:
            digests = _digests(base / leaf["rel_path"])
            digest_entries.append(json.dumps(["leaf", leaf["key"], digests], sort_keys=True))
            earlier = effective.get(leaf["key"])
            entry: dict[str, Any] = {"key": leaf["key"], "kind": leaf["kind"], "id": f"{leaf['group_id']}/{leaf['skill_id']}", "group_id": leaf["group_id"], "skill_id": leaf["skill_id"], "path": str(base / leaf["rel_path"]), "origin_root": root.path, "origin": root.origin, "descriptor_digests": digests}
            if earlier is not None:
                entry["overridden_origin"] = earlier["origin_root"]
                entry["overridden_chain"] = [*earlier.get("overridden_chain", []), earlier["origin_root"]]
            effective[leaf["key"]] = entry
        for row in root_rejected:
            digest_entries.append(
                json.dumps(
                    ["rejected", row.get("rel_path", ""), row.get("code", ""), row.get("message", "")],
                    sort_keys=True,
                )
            )
        root_rows.append({"path": root.path, "origin": root.origin, "priority": priority, "valid": True, "digest": hashlib.sha256("\n".join(sorted(digest_entries)).encode("utf-8")).hexdigest()})
    leaves = [effective[k] for k in sorted(effective)]
    manifest_core = {"merge_version": MERGE_VERSION, "roots": [{k: r[k] for k in ("path", "priority", "digest")} for r in root_rows], "leaves": [{"key": x["key"], "origin_root": x["origin_root"], "descriptor_digests": x["descriptor_digests"]} for x in leaves]}
    digest = hashlib.sha256(json.dumps(manifest_core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {"merge_version": MERGE_VERSION, "catalog_digest": digest, "roots": root_rows, "leaves": leaves, "rejected": rejected, "skipped": skipped}
