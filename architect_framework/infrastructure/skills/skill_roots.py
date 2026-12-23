"""Skill roots: where leaf frames are read from (SPEC_10 S10.4, task P04-02).

The list is `[bundled exported_skills/] + user roots`. User roots come from `AAF_SKILL_ROOTS` (a path-separated list that REPLACES the config list) or from
`skill_roots` in the user config `~/.aaf/config.json`. A later root has higher priority: it replaces a whole leaf of an earlier root. A root is only read, never
written. A root that fails a check is reported with `ERR-SKILL-ROOT-INVALID{root, reason}` and skipped; run start may go on only while the bundled root is valid.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from architect_framework.domain.errors import PipelineError, SecurityError

ENV = "AAF_SKILL_ROOTS"
CONFIG_KEY = "skill_roots"
LEAF_MARKER = "skill-contract.yml"
KINDS = (("domains", "domain"), ("tasks", "task"))  # folder name in a root -> leaf kind


@dataclass(frozen=True)
class SkillRoot:
    path: str
    origin: str  # bundled | env | config
    reason: str | None  # None when the root is valid

    @property
    def valid(self) -> bool:
        return self.reason is None

    def as_dict(self) -> dict[str, Any]:
        return {"root": self.path, "origin": self.origin, "valid": self.valid, **({"reason": self.reason} if self.reason else {})}


def user_config_path(home: Path | None = None) -> Path:
    return (home if home is not None else Path.home()) / ".aaf" / "config.json"


def _expand(text: str) -> str:
    return os.path.expandvars(os.path.expanduser(text.strip()))


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _has_link_part(path: Path) -> bool:
    """A link at or below the anchor (a junction on Windows reports through `is_junction`)."""
    for parent in (path, *path.parents):
        if parent == parent.parent:
            break
        if _is_link(parent):
            return True
    return False


def invalid_reason(text: str) -> str | None:
    """Why this path cannot be a skill root, or None. Nothing is read from it beyond its folder names."""
    expanded = _expand(text)
    if not expanded:
        return "the path is empty"
    if "\x00" in expanded:
        return "the path has a null byte"
    if "://" in expanded:
        return "a remote URL or URI is not allowed; a skill root must be a local path"
    if expanded.startswith(("\\\\", "//")):
        return "a network (UNC) path is not allowed"
    if ".." in Path(expanded).parts:
        return "the path goes through a parent step (..)"
    path = Path(expanded)
    if not path.is_absolute():
        return "the path is not absolute"
    if _has_link_part(path):
        return "the path is, or goes through, a link that may leave the root"
    from architect_framework.application.kernel.path_guard import PathGuard

    try:
        PathGuard.assert_skill_root(expanded, require_exists=False)
    except SecurityError as exc:
        return getattr(exc, "message", str(exc))
    if not path.exists():
        return "the folder does not exist"
    if not path.is_dir():
        return "the path is not a folder"
    for name, _ in KINDS:
        if _is_link(path / name):
            return f"the {name} folder is a link that may leave the root"
    if _is_link(path / "_shared"):
        return "the _shared folder is a link that may leave the root"
    if (path / "_shared").is_dir() and _is_link(path / "_shared" / "assets"):
        return "the _shared/assets folder is a link that may leave the root"
    if not any((path / name).is_dir() for name, _ in KINDS):
        return "the folder has neither a domains folder nor a tasks folder"
    return None


def _read_config(home: Path | None) -> list[str]:
    path = user_config_path(home)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} cannot be read ({type(exc).__name__}); fix or remove it") from exc
    if not isinstance(data, dict):
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} is not a JSON object")
    roots = data.get(CONFIG_KEY)
    if roots is None:
        return []
    if not isinstance(roots, list) or any(not isinstance(r, str) for r in roots):
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} ({CONFIG_KEY}) must be a list of path strings")
    return [r for r in roots if r.strip()]


def user_roots(environ: Mapping[str, str] | None = None, home: Path | None = None) -> tuple[list[str], str]:
    """(paths, origin): the env list replaces the config list when it is set and not empty."""
    env = (environ if environ is not None else os.environ).get(ENV, "")
    if env.strip():
        return [part for part in env.split(os.pathsep) if part.strip()], "env"
    return _read_config(home), "config"


def _key(text: str) -> str:
    return os.path.normcase(os.path.normpath(_expand(text)))


def resolve(bundled: Path, environ: Mapping[str, str] | None = None, home: Path | None = None) -> list[SkillRoot]:
    """The roots in priority order, lowest first: the bundled root, then each user root in the order listed."""
    paths, origin = user_roots(environ, home)
    roots = [SkillRoot(str(bundled), "bundled", invalid_reason(str(bundled)))]
    seen = {_key(str(bundled))}
    for text in paths:
        key = _key(text)
        if key in seen:
            continue
        seen.add(key)
        roots.append(SkillRoot(_expand(text), origin, invalid_reason(text)))
    return roots


def can_start(roots: list[SkillRoot]) -> bool:
    """A run may start only while the bundled root is valid (S10.4)."""
    return bool(roots) and roots[0].origin == "bundled" and roots[0].valid


def errors(roots: list[SkillRoot]) -> list[dict[str, str]]:
    return [{"code": "ERR-SKILL-ROOT-INVALID", "root": r.path, "reason": r.reason or ""} for r in roots if not r.valid]


def _write_config(roots: list[str], home: Path | None) -> Path:
    from architect_framework.application.kernel.atomic_commit import atomic_write

    path = user_config_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} cannot be read ({type(exc).__name__}); fix or remove it, it was not changed") from exc
    if not isinstance(data, dict):
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} is not a JSON object; it was not changed")
    data[CONFIG_KEY] = roots
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def add_root(text: str, home: Path | None = None) -> Path:
    """Add a root to the user config: refused with ERR-SKILL-ROOT-INVALID when it fails the checks; adding twice keeps one entry."""
    reason = invalid_reason(text)
    if reason:
        raise PipelineError("ERR-SKILL-ROOT-INVALID", f"{text}: {reason}")
    stored = _expand(text)
    current = _read_config(home)
    if _key(stored) not in {_key(c) for c in current}:
        current.append(stored)
    return _write_config(current, home)


def remove_root(text: str, home: Path | None = None) -> tuple[Path, bool]:
    current = _read_config(home)
    kept = [c for c in current if _key(c) != _key(text)]
    return _write_config(kept, home), len(kept) != len(current)


def _is_router_contract(contract_path: Path) -> bool:
    if contract_path.is_symlink() or not contract_path.is_file():
        return False
    try:
        from architect_framework.infrastructure.skills.frame_catalog_io import is_router_index_contract  # noqa: PLC0415

        return is_router_index_contract(contract_path)
    except Exception:  # noqa: BLE001
        return False


def leaves(roots: list[SkillRoot]) -> list[dict[str, Any]]:
    """One row per leaf key `(kind, id)` over the valid roots: the highest-priority root wins and `overridden` names the roots it replaced.

    A leaf is a folder holding `skill-contract.yml`: `domains/<domain>/<leaf>`, `tasks/<family>/<leaf>`, or `packs/<pack>/{domains,tasks}/<leaf>`.
    """
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for root in roots:
        if not root.valid:
            continue
        base = Path(root.path)
        for folder, kind in KINDS:
            top = base / folder
            if not top.is_dir():
                continue
            for group in sorted(p for p in top.iterdir() if p.is_dir() and not _is_link(p) and not p.name.startswith("_")):
                for leaf in sorted(p for p in group.iterdir() if p.is_dir() and not _is_link(p) and (p / LEAF_MARKER).is_file()):
                    if _is_router_contract(leaf / LEAF_MARKER):
                        continue
                    key = (kind, f"{group.name}/{leaf.name}")
                    earlier = found.get(key)
                    overridden = [*(earlier["overridden"] if earlier else []), *([earlier["origin_root"]] if earlier else [])]
                    found[key] = {
                        "kind": kind,
                        "id": key[1],
                        "rel_path": f"{folder}/{group.name}/{leaf.name}",
                        "origin_root": root.path,
                        "origin": root.origin,
                        "overridden": overridden,
                    }
        packs_dir = base / "packs"
        if packs_dir.is_dir() and not _is_link(packs_dir):
            for pack_dir in sorted(p for p in packs_dir.iterdir() if p.is_dir() and not _is_link(p) and not p.name.startswith("_")):
                for folder, kind in KINDS:
                    top = pack_dir / folder
                    if not top.is_dir() or _is_link(top):
                        continue
                    for leaf in sorted(p for p in top.iterdir() if p.is_dir() and not _is_link(p) and (p / LEAF_MARKER).is_file()):
                        if _is_router_contract(leaf / LEAF_MARKER):
                            continue
                        key = (kind, f"{pack_dir.name}/{leaf.name}")
                        earlier = found.get(key)
                        overridden = [*(earlier["overridden"] if earlier else []), *([earlier["origin_root"]] if earlier else [])]
                        found[key] = {
                            "kind": kind,
                            "id": key[1],
                            "rel_path": f"packs/{pack_dir.name}/{folder}/{leaf.name}",
                            "origin_root": root.path,
                            "origin": root.origin,
                            "overridden": overridden,
                        }
    return [found[k] for k in sorted(found)]


def effective_catalog(
    bundled: Path,
    *,
    overrides: bool = False,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    """Effective skill catalog across bundled + user roots (S07.2, S07.3, S10.4)."""
    roots = resolve(bundled, environ, home)
    rows = leaves(roots)
    if overrides:
        rows = [row for row in rows if row["overridden"]]
    frames = []
    for row in rows:
        group_id, skill_id = row["id"].split("/", 1)
        folder = "domains" if row["kind"] == "domain" else "tasks"
        frames.append(
            {
                "skill_id": skill_id,
                "id": row["id"],
                "kind": row["kind"],
                "group_id": group_id,
                "rel_path": row.get("rel_path") or f"{folder}/{row['id']}",
                "origin": row["origin"],
                "origin_root": row["origin_root"],
                "overridden": row["overridden"],
            }
        )
    return {
        "status": "SUCCESS" if can_start(roots) else "ERROR",
        "roots": [r.as_dict() for r in roots],
        "errors": errors(roots),
        "leaf_count": len(rows),
        "leaves": rows,
        "total_frames": len(frames),
        "frames": frames,
    }
