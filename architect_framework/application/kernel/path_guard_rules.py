"""Low-level path validation, normalization, link-detection, and anchored glob rules for PathGuard."""

from __future__ import annotations

import fnmatch
import ntpath
import os
import re
from collections.abc import Iterable
from pathlib import Path

from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.domain.errors import SecurityError

_EXTENDED_UNC_PREFIX = "\\\\?\\UNC\\"
_EXTENDED_PREFIX = "\\\\?\\"
_DEVICE_PREFIXES = ("\\\\.\\", "//./")
_FORBIDDEN_NTFS_CHARS = re.compile(r'[:*?"<>|/\\]')
_SAFE_SLUG = re.compile(r"^[a-zA-Z0-9_\-\./]+$")
_WILDCARD_CHARS = frozenset("*?[]")
_MAX_COMPONENT_BYTES = 255
_MAX_RELATIVE_PATH_LEN = 4096
_POSIX_SYMLINK_MODE = 0o120000
_POSIX_TYPE_MASK = 0o170000
_RESERVED_NTFS_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def _ci_mode(case_insensitive: bool | None) -> bool:
    return (os.name == "nt") if case_insensitive is None else bool(case_insensitive)


def _fs_path(path: Path) -> Path:
    return extended(path) if os.name == "nt" else path


def _is_valid_extended_local(raw: str) -> bool:
    return len(raw) >= 7 and raw.startswith(_EXTENDED_PREFIX) and raw[4].isalpha() and raw[5] == ":" and raw[6] in ("\\", "/")


def _is_unc_or_device(raw: str) -> bool:
    if raw.startswith(_DEVICE_PREFIXES) or raw.startswith("//?/") or raw[:8].upper() == _EXTENDED_UNC_PREFIX or raw.startswith("//"):
        return True
    if raw.startswith("\\\\") and not _is_valid_extended_local(raw):
        return True
    if not _is_valid_extended_local(raw):
        drive, _ = ntpath.splitdrive(raw.replace("/", "\\"))
        return drive.startswith("\\\\")
    return False


def _strip_extended(path: Path | str) -> Path:
    """Remove Windows ``\\\\?\\`` or ``\\\\?\\UNC\\`` prefix for containment comparisons (S05.6)."""
    if os.name != "nt":
        return Path(path)
    raw = os.fspath(path)
    if raw[:8].upper() == _EXTENDED_UNC_PREFIX:
        return Path("\\\\" + raw[len(_EXTENDED_UNC_PREFIX):])
    if raw.startswith(_EXTENDED_PREFIX):
        return Path(raw[len(_EXTENDED_PREFIX):])
    return Path(path)


def _validate_raw_path(raw: Path | str, *, allow_extended: bool, label: str) -> str:
    if not isinstance(raw, (str, os.PathLike)):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid {label} type: {type(raw).__name__}")
    raw_str = os.fspath(raw)
    if not raw_str or not raw_str.strip():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Empty {label} is forbidden")
    if "\x00" in raw_str or "\r" in raw_str or "\n" in raw_str:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Control or null byte forbidden in {label}: {raw_str!r}")
    if _is_unc_or_device(raw_str):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"UNC or device {label} forbidden: {raw_str!r}")
    if raw_str.startswith((_EXTENDED_PREFIX, "//?/")):
        if not allow_extended or os.name != "nt":
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Extended-length prefix forbidden in {label}: {raw_str!r}")
        tail_source = raw_str[len(_EXTENDED_PREFIX):]
    else:
        tail_source = raw_str
    drive, tail = ntpath.splitdrive(tail_source.replace("/", "\\"))
    if drive and not tail.startswith("\\"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Drive-relative {label} forbidden: {raw_str!r}")
    if drive and os.name != "nt":
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Windows drive prefix forbidden on POSIX {label}: {raw_str!r}")
    if ":" in tail:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Alternate Data Stream forbidden in {label}: {raw_str!r}")
    for part in re.split(r"[\\/]+", tail):
        if len(part.encode("utf-8")) > _MAX_COMPONENT_BYTES:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path component exceeds {_MAX_COMPONENT_BYTES} bytes in {label}")
    return raw_str


def _is_link_or_junction(path: Path) -> bool:
    fs_p = _fs_path(path)
    return bool(
        path.is_symlink()
        or getattr(path, "is_junction", lambda: False)()
        or fs_p.is_symlink()
        or getattr(fs_p, "is_junction", lambda: False)()
    )


def _has_link_part(path: Path) -> bool:
    for parent in (path, *path.parents):
        if parent == parent.parent:
            break
        if _is_link_or_junction(parent):
            return True
    return False


def _norm_drive_path(path: Path) -> str:
    norm = os.path.normpath(str(path))
    drive, tail = ntpath.splitdrive(norm)
    return (drive.upper() + tail) if drive else norm


def _normalize_relative_path(
    raw: Path | str, *, label: str, forbid_wildcards: bool = False, allow_trailing_slash: bool = False
) -> str:
    raw_str = _validate_raw_path(raw, allow_extended=False, label=label)
    if raw_str != raw_str.strip():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Leading or trailing whitespace forbidden in {label}: {raw_str!r}")
    if len(raw_str) > _MAX_RELATIVE_PATH_LEN:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Overlong {label} (> {_MAX_RELATIVE_PATH_LEN} chars)")
    posix = raw_str.replace("\\", "/")
    if posix.startswith("/"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Absolute {label} forbidden: {raw_str!r}")
    if allow_trailing_slash and posix.endswith("/") and len(posix) > 1:
        posix = posix[:-1]
    if posix.endswith("/"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Trailing slash forbidden in {label}: {raw_str!r}")
    drive, _ = ntpath.splitdrive(raw_str.replace("/", "\\"))
    if drive or Path(posix).is_absolute():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Absolute or drive {label} forbidden: {raw_str!r}")
    parts = posix.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Traversal or empty segment forbidden in {label}: {raw_str!r}")
        if part.endswith((".", " ")):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Trailing dot or space forbidden in {label}: {raw_str!r}")
        if forbid_wildcards and any(ch in part for ch in _WILDCARD_CHARS):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wildcard characters forbidden in {label}: {raw_str!r}")
        if part.split(".")[0].upper() in _RESERVED_NTFS_NAMES:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Reserved NTFS device name in {label}: {raw_str!r}")
    return "/".join(parts)


def _check_batch_case_collisions(
    items: Iterable[str], *, seen: dict[str, str] | None = None, label: str, case_insensitive: bool
) -> None:
    if not case_insensitive:
        return
    registry = dict(seen) if seen is not None else {}
    for item in items:
        key = item.casefold()
        prev = registry.get(key)
        if prev is not None and prev != item:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Case collision in {label}: {item!r} collides with {prev!r}")
        registry[key] = item


def _check_against_existing(
    rel: str,
    existing: Iterable[Path | str] | None,
    *,
    label: str,
    forbid_wildcards: bool = False,
    allow_trailing_slash: bool = False,
    case_insensitive: bool,
) -> None:
    if existing is None or not case_insensitive:
        return
    norms = [
        _normalize_relative_path(
            item, label=label, forbid_wildcards=forbid_wildcards, allow_trailing_slash=allow_trailing_slash
        )
        for item in existing
    ]
    _check_batch_case_collisions([*norms, rel], label=label, case_insensitive=case_insensitive)


def _match_anchored_glob(rel_target: str, clean_scope: str) -> bool:
    if not rel_target or rel_target == ".":
        return False
    target_parts = rel_target.split("/")
    raw_pat = clean_scope[:-1] if clean_scope.endswith("/") else clean_scope
    pat_parts = [p for p in raw_pat.split("/") if p]
    if clean_scope.endswith("/"):
        pat_parts.append("**")

    def _expand(states: set[int]) -> set[int]:
        out = set(states)
        changed = True
        while changed:
            changed = False
            for idx in list(out):
                if idx < len(pat_parts) and pat_parts[idx] == "**" and (idx + 1) not in out:
                    out.add(idx + 1)
                    changed = True
        return out

    states = _expand({0})
    for seg in target_parts:
        nxt: set[int] = set()
        for idx in states:
            if idx < len(pat_parts):
                pat = pat_parts[idx]
                if pat == "**":
                    nxt.add(idx)
                elif fnmatch.fnmatchcase(seg, pat):
                    nxt.add(idx + 1)
        if not nxt:
            return False
        states = _expand(nxt)
    return len(pat_parts) in states
