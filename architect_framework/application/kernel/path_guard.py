"""Path containment and workspace isolation guard (KRN-007, E2E-13, E2E-23)."""

from __future__ import annotations

import ntpath
import os
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.path_guard_rules import (
    _FORBIDDEN_NTFS_CHARS,
    _MAX_COMPONENT_BYTES,
    _POSIX_SYMLINK_MODE,
    _POSIX_TYPE_MASK,
    _RESERVED_NTFS_NAMES,
    _SAFE_SLUG,
    _check_against_existing,
    _check_batch_case_collisions,
    _ci_mode,
    _fs_path,
    _has_link_part,
    _is_link_or_junction,
    _match_anchored_glob,
    _norm_drive_path,
    _normalize_relative_path,
    _strip_extended,
    _validate_raw_path,
)
from architect_framework.domain.errors import SecurityError


def _match_root_prefix(
    clean_target: Path, clean_root: Path, resolved_root: Path, *, case_insensitive: bool = False
) -> tuple[Path, tuple[str, ...]] | None:
    target_parts = clean_target.parts
    for candidate in (resolved_root, clean_root):
        cand_parts = candidate.parts
        if len(target_parts) >= len(cand_parts):
            if case_insensitive:
                t_head = tuple(p.casefold() for p in target_parts[:len(cand_parts)])
                c_head = tuple(p.casefold() for p in cand_parts)
            else:
                t_head = target_parts[:len(cand_parts)]
                c_head = cand_parts
            if t_head == c_head:
                return candidate, target_parts[len(cand_parts):]
    return None


def _check_disk_case_collision(parent: Path, expected_name: str, *, case_insensitive: bool) -> None:
    if not case_insensitive:
        return
    fs_parent = _fs_path(parent)
    if not fs_parent.is_dir():
        return
    folded = expected_name.casefold()
    for entry in os.scandir(fs_parent):
        if entry.name != expected_name and entry.name.casefold() == folded:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Case collision detected: {expected_name!r} collides with existing {entry.name!r}")


def _find_root_tail(abs_clean_target: Path, resolved_root: Path) -> tuple[Path, tuple[str, ...]]:
    parts = abs_clean_target.parts
    cur = Path(parts[0])
    for idx in range(1, len(parts) + 1):
        p_res = _strip_extended(_fs_path(cur).resolve())
        if p_res == resolved_root or resolved_root in p_res.parents:
            return p_res, parts[idx:]
        if idx < len(parts):
            cur = cur / parts[idx]
    return resolved_root, ()


def _check_segments_under_root(
    abs_clean_target: Path,
    abs_clean_root: Path,
    resolved_root: Path,
    rel_resolved: Path,
    *,
    allow_symlinks: bool,
    case_insensitive: bool,
) -> None:
    matched = _match_root_prefix(abs_clean_target, abs_clean_root, resolved_root, case_insensitive=case_insensitive)
    cur, rel_parts = (resolved_root, matched[1]) if matched is not None else _find_root_tail(abs_clean_target, resolved_root)
    for part in rel_parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path escape detected: traversal '..' in {abs_clean_target}")
        _check_disk_case_collision(cur, part, case_insensitive=case_insensitive)
        cur = cur / part
        if not allow_symlinks and _is_link_or_junction(cur):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink or junction access forbidden: {cur}")
    if not allow_symlinks:
        chk = resolved_root
        for part in rel_resolved.parts:
            if part in ("", "."):
                continue
            chk = chk / part
            if _is_link_or_junction(chk):
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink or junction access forbidden: {chk}")


class PathGuard:
    """Enforces strict path boundary containment, sanitization, and S12.1 #4 boundaries."""

    @classmethod
    def sanitize_slug(cls, name: str) -> str:
        if not isinstance(name, str) or not name or _FORBIDDEN_NTFS_CHARS.search(name) or "\x00" in name:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid path slug or forbidden chars: {name!r}")
        if name.endswith((".", " ")) or len(name.encode("utf-8")) > _MAX_COMPONENT_BYTES:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid path slug length or trailing dot/space: {name!r}")
        for part in name.replace("\\", "/").split("/"):
            if part.split(".")[0].upper() in _RESERVED_NTFS_NAMES:
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Reserved NTFS device name: {name!r}")
        if not _SAFE_SLUG.match(name) or ".." in name:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid path slug or attempted traversal: {name!r}")
        return name

    @staticmethod
    def assert_within_root(
        target: Path | str, root: Path | str, allow_symlinks: bool = False, *, case_insensitive: bool | None = None
    ) -> Path:
        ci = _ci_mode(case_insensitive)
        raw_target = _validate_raw_path(target, allow_extended=True, label="target path")
        raw_root = _validate_raw_path(root, allow_extended=True, label="root path")
        clean_target = _strip_extended(raw_target)
        clean_root = _strip_extended(raw_root)

        t_drive, _ = ntpath.splitdrive(str(clean_target).replace("/", "\\"))
        r_drive, _ = ntpath.splitdrive(str(clean_root).replace("/", "\\"))
        if t_drive and r_drive and t_drive.upper() != r_drive.upper():
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Other-drive path escape detected: {target} vs root {root}")

        if ".." in clean_target.parts:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path escape detected: traversal '..' in {clean_target}")

        try:
            resolved_root = _strip_extended(_fs_path(clean_root).resolve())
        except (OSError, RuntimeError) as e:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot resolve root path {root}: {e}") from e

        if not clean_target.is_absolute() and not clean_target.anchor:
            clean_target = clean_root / clean_target

        if ".." in clean_target.parts:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path escape detected: traversal '..' in {clean_target}")

        abs_clean_target = clean_target if clean_target.is_absolute() else Path(os.path.abspath(clean_target))
        abs_clean_root = clean_root if clean_root.is_absolute() else Path(os.path.abspath(clean_root))
        if not allow_symlinks and _has_link_part(abs_clean_target):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink or junction access forbidden in strict mode: {target}")

        try:
            resolved_target = _strip_extended(_fs_path(clean_target).resolve())
        except (OSError, RuntimeError) as e:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot resolve target path {target}: {e}") from e

        try:
            rel_resolved = resolved_target.relative_to(resolved_root)
        except ValueError as e:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path escape detected: {target} escapes root {root}") from e

        _check_segments_under_root(
            abs_clean_target,
            abs_clean_root,
            resolved_root,
            rel_resolved,
            allow_symlinks=allow_symlinks,
            case_insensitive=ci,
        )
        return resolved_target

    @staticmethod
    def assert_write_scope(
        target_path: Path | str, allowed_scopes: Sequence[str], root: Path | str, *, case_insensitive: bool | None = None
    ) -> None:
        ci = _ci_mode(case_insensitive)
        resolved_target = PathGuard.assert_within_root(target_path, root, case_insensitive=ci)
        resolved_root = _strip_extended(_fs_path(_strip_extended(_validate_raw_path(root, allow_extended=True, label="root path"))).resolve())
        rel_target = resolved_target.relative_to(resolved_root).as_posix()

        validated_scopes: list[str] = []
        seen_scopes: dict[str, str] = {}
        for scope in allowed_scopes:
            if not isinstance(scope, str):
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid write scope type: {scope!r}")
            stripped = scope.strip()
            if not stripped:
                validated_scopes.append("")
                continue
            _validate_raw_path(stripped, allow_extended=False, label="write scope")
            clean_scope = stripped.replace("\\", "/")
            scope_drive, _ = ntpath.splitdrive(stripped.replace("/", "\\"))
            if scope_drive or clean_scope.startswith("/") or Path(clean_scope).is_absolute():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Absolute or drive write scope forbidden: {scope!r}")
            if any(part in (".", "..") for part in clean_scope.rstrip("/").split("/") if part):
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Traversal forbidden in write scope: {scope!r}")
            if ci:
                prev = seen_scopes.get(clean_scope.casefold())
                if prev is not None and prev != clean_scope:
                    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Case collision in write scopes: {clean_scope!r} vs {prev!r}")
                seen_scopes[clean_scope.casefold()] = clean_scope
            validated_scopes.append(clean_scope)

        for clean_scope in validated_scopes:
            if clean_scope and _match_anchored_glob(rel_target, clean_scope):
                return
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Write to {rel_target} outside authorized scopes: {list(allowed_scopes)}")

    @classmethod
    def assert_page_path(
        cls, page_path: Path | str, root: Path | str | None = None, *, existing_paths: Iterable[Path | str] | None = None, case_insensitive: bool | None = None
    ) -> str:
        """Validate a workspace-relative page path and optional root containment (SPEC_12 S12.1 #4)."""
        ci = _ci_mode(case_insensitive)
        rel = _normalize_relative_path(page_path, label="page path", forbid_wildcards=True)
        _check_against_existing(rel, existing_paths, label="page paths", forbid_wildcards=True, case_insensitive=ci)
        if root is not None:
            cls.assert_within_root(rel, root, case_insensitive=ci)
        return rel

    @classmethod
    def assert_page_paths(cls, page_paths: Iterable[Path | str], root: Path | str | None = None, *, case_insensitive: bool | None = None) -> list[str]:
        """Validate a collection of page paths, rejecting duplicates that collide modulo case."""
        ci = _ci_mode(case_insensitive)
        normalized = [cls.assert_page_path(p, root, case_insensitive=ci) for p in page_paths]
        _check_batch_case_collisions(normalized, label="page paths", case_insensitive=ci)
        return normalized

    @classmethod
    def assert_skill_root(
        cls, skill_root: Path | str, *, existing_roots: Iterable[Path | str] | None = None, require_exists: bool = True, case_insensitive: bool | None = None
    ) -> Path:
        """Validate an absolute skill root directory (no UNC, traversal, links/junctions, or case collisions)."""
        ci = _ci_mode(case_insensitive)
        clean = _strip_extended(_validate_raw_path(skill_root, allow_extended=True, label="skill root"))
        if not clean.is_absolute():
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Skill root must be absolute: {skill_root!r}")
        if ".." in clean.parts:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Traversal forbidden in skill root: {skill_root!r}")
        if _has_link_part(clean):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink or junction forbidden in skill root: {skill_root!r}")
        cur = Path(clean.parts[0])
        for part in clean.parts[1:]:
            _check_disk_case_collision(cur, part, case_insensitive=ci)
            cur = cur / part
        fs_clean = _fs_path(clean)
        if require_exists and (not fs_clean.exists() or not fs_clean.is_dir()):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Skill root must be an existing directory: {skill_root!r}")
        resolved = _strip_extended(fs_clean.resolve())
        if existing_roots is not None:
            norm_existing: list[str] = []
            for existing in existing_roots:
                ex_clean = _strip_extended(_validate_raw_path(existing, allow_extended=True, label="skill root"))
                if not ex_clean.is_absolute():
                    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Skill root must be absolute: {existing!r}")
                if ".." in ex_clean.parts:
                    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Traversal forbidden in skill root: {existing!r}")
                norm_existing.append(_norm_drive_path(ex_clean))
            _check_batch_case_collisions([*norm_existing, _norm_drive_path(clean)], label="skill roots", case_insensitive=ci)
        return resolved

    @classmethod
    def assert_context_pointer(
        cls, pointer: Path | str, leaf_dir: Path | str, shared_dir: Path | str | None = None, *, existing_pointers: Iterable[Path | str] | None = None, case_insensitive: bool | None = None
    ) -> Path:
        """Validate a skill `context_loading` relative pointer within `leaf_dir` or `shared_dir` (S10.8, S12.1 #4)."""
        ci = _ci_mode(case_insensitive)
        rel = _normalize_relative_path(pointer, label="context_loading pointer", forbid_wildcards=True)
        _check_against_existing(rel, existing_pointers, label="context_loading pointers", forbid_wildcards=True, case_insensitive=ci)
        leaf_path = _strip_extended(_validate_raw_path(leaf_dir, allow_extended=True, label="leaf_dir"))
        leaf_cand = cls.assert_within_root(rel, leaf_path, case_insensitive=ci)
        if _fs_path(leaf_cand).is_file():
            return leaf_cand
        if shared_dir is not None:
            shared_path = _strip_extended(_validate_raw_path(shared_dir, allow_extended=True, label="shared_dir"))
            shared_cand = cls.assert_within_root(rel, shared_path, case_insensitive=ci)
            if _fs_path(shared_cand).is_file():
                return shared_cand
        return leaf_cand

    @classmethod
    def assert_archive_entry(
        cls, entry_name: Path | str, dest_dir: Path | str | None = None, *, external_attr: int = 0, existing_entries: Iterable[Path | str] | None = None, case_insensitive: bool | None = None
    ) -> str:
        """Validate an archive member entry against zip-slip, symlinks, UNC/drives, and case collisions."""
        ci = _ci_mode(case_insensitive)
        if (int(external_attr) >> 16) & _POSIX_TYPE_MASK == _POSIX_SYMLINK_MODE:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink archive entry forbidden: {entry_name!r}")
        rel = _normalize_relative_path(entry_name, label="archive entry", allow_trailing_slash=True)
        _check_against_existing(rel, existing_entries, label="archive entries", allow_trailing_slash=True, case_insensitive=ci)
        if dest_dir is not None:
            cls.assert_within_root(rel, dest_dir, case_insensitive=ci)
        return rel

    @classmethod
    def assert_archive_entries(
        cls, entries: Iterable[Path | str | tuple[str, int] | Any], dest_dir: Path | str | None = None, *, case_insensitive: bool | None = None
    ) -> list[str]:
        """Validate a full archive entry list (strings, `(name, external_attr)`, or `ZipInfo`)."""
        ci = _ci_mode(case_insensitive)
        rels: list[str] = []
        for entry in entries:
            if isinstance(entry, zipfile.ZipInfo):
                name, attr = entry.filename, entry.external_attr
            elif isinstance(entry, tuple) and len(entry) == 2:
                name, attr = entry[0], int(entry[1])
            elif isinstance(entry, (str, os.PathLike)):
                name, attr = os.fspath(entry), 0
            else:
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid archive entry type: {type(entry).__name__}")
            rels.append(cls.assert_archive_entry(name, dest_dir, external_attr=attr, case_insensitive=ci))
        _check_batch_case_collisions(rels, label="archive entries", case_insensitive=ci)
        return rels

    @classmethod
    def assert_export_target(
        cls, out_dir: Path | str, workspace_root: Path | str, *, forbid_subdirs: Iterable[str] = (), rel_files: Iterable[Path | str] = (), case_insensitive: bool | None = None
    ) -> Path:
        """Validate an export destination directory and optional exported relative file paths."""
        ci = _ci_mode(case_insensitive)
        clean_out = _strip_extended(_validate_raw_path(out_dir, allow_extended=True, label="export target"))
        clean_ws = _strip_extended(_validate_raw_path(workspace_root, allow_extended=True, label="workspace root"))
        if any(part == ".." for part in clean_out.parts):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Traversal forbidden in export target: {out_dir!r}")
        abs_out = clean_out if clean_out.is_absolute() else Path(os.path.abspath(clean_out))
        if _has_link_part(abs_out):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink or junction forbidden in export target: {out_dir!r}")
        try:
            resolved_out = _strip_extended(_fs_path(abs_out).resolve())
            resolved_ws = _strip_extended(_fs_path(clean_ws).resolve())
        except (OSError, RuntimeError) as e:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot resolve export path: {e}") from e
        for sub in forbid_subdirs:
            sub_rel = _normalize_relative_path(sub, label="forbidden export subdir")
            forbidden_dir = _strip_extended(_fs_path(resolved_ws / sub_rel).resolve())
            out_parts = tuple(p.casefold() for p in resolved_out.parts) if ci else resolved_out.parts
            forb_parts = tuple(p.casefold() for p in forbidden_dir.parts) if ci else forbidden_dir.parts
            if out_parts[:len(forb_parts)] == forb_parts:
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Export target forbidden inside {sub_rel}: {out_dir!r}")
        rels = [_normalize_relative_path(rf, label="export file", forbid_wildcards=True) for rf in rel_files]
        _check_batch_case_collisions(rels, label="export files", case_insensitive=ci)
        for rf in rels:
            cls.assert_within_root(rf, resolved_out, case_insensitive=ci)
        return resolved_out

    @classmethod
    def assert_import_path(
        cls, rel_path: Path | str, import_root: Path | str, *, existing_paths: Iterable[Path | str] | None = None, case_insensitive: bool | None = None
    ) -> Path:
        """Validate a relative import path within `import_root`."""
        ci = _ci_mode(case_insensitive)
        rel = _normalize_relative_path(rel_path, label="import path", forbid_wildcards=True)
        _check_against_existing(rel, existing_paths, label="import paths", forbid_wildcards=True, case_insensitive=ci)
        return cls.assert_within_root(rel, import_root, case_insensitive=ci)


__all__ = ["PathGuard"]
