"""Atomic commit and transactional file writer (KRN-006, KRN-008, E2E-22).

Prevents partial writes and corrupt state during crashes or concurrent interruptions.

KRN-008: multi-file commits are guarded by an idempotency key and a write-ahead
journal (PREPARED -> COMMITTING -> COMMITTED). A crash between writes is resolved
by `recover_journal`, which completes or rolls back from the journal — never by
assuming atomic rename across multiple files. Receipts are persisted on disk so a
duplicate submit (even after a restart) returns the original receipt and performs
no writes; the same key with a different payload digest is rejected.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError

_LOG = logging.getLogger(__name__)
_EXTENDED_PREFIX = "\\\\?\\"
_UNC_PREFIX = "\\\\?\\UNC"

# Idempotency registry: (workspace root, key) -> receipt; one process may serve several workspaces.
_IDEMPOTENCY_REGISTRY: dict[tuple[str, str], dict[str, Any]] = {}


def _is_windows() -> bool:
    return os.name == "nt"


def extended(path: Path | str) -> Path:
    """Return `path` in Windows extended-length form (`\\\\?\\`) for file I/O (S05.6).

    Normalises the path first so `..`, `.`, and forward slashes are resolved before
    adding `\\\\?\\` (or `\\\\?\\UNC\\` for UNC shares). No-op on POSIX (`os.name != 'nt'`).
    """
    if not _is_windows():
        return Path(path)
    raw = os.fspath(path)
    absolute = os.path.abspath(raw)
    if absolute.startswith(_EXTENDED_PREFIX):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path(_UNC_PREFIX + absolute[1:])
    return Path(_EXTENDED_PREFIX + absolute)


def _receipt_path(root: Path, idempotency_key: str) -> Path:
    digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
    return layout_for(root).path("receipts_dir") / f"{digest}.json"


def write_receipt_file(workspace_root: Path | str, filename: str, payload: dict[str, Any]) -> Path:
    """Single writer for artifacts stored under ``receipts_dir`` (S02.1)."""
    target = layout_for(Path(workspace_root).resolve()).path("receipts_dir") / filename
    extended(target).parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(payload, indent=2, ensure_ascii=False))
    return target


def load_receipt(workspace_root: Path | str, idempotency_key: str) -> dict[str, Any] | None:
    """Return the persisted receipt for `idempotency_key`, or None."""
    rp = extended(_receipt_path(Path(workspace_root).resolve(), idempotency_key))
    if not rp.exists():
        return None
    return read_state_json(rp, "receipt")


def record_idempotent(key: str, receipt: dict[str, Any], workspace_root: Path | str | None = None) -> dict[str, Any]:
    """KRN-008: register an idempotency key. Returns existing receipt on duplicate."""
    root = Path(workspace_root).resolve() if workspace_root is not None else None
    scoped = (str(root) if root is not None else "", key)
    existing = _IDEMPOTENCY_REGISTRY.setdefault(scoped, receipt)
    persisted = existing if existing is not receipt else receipt
    if root is not None:
        rp = _receipt_path(root, key)
        if existing is receipt or not extended(rp).exists():
            atomic_write(rp, json.dumps(persisted, indent=2, sort_keys=True))
    return persisted


def write_error(exc: OSError, path: Path | str) -> SecurityError | PipelineError:
    """Convert a filesystem write OSError into a typed AafError (S12.1 #9)."""
    name = Path(path).name
    if isinstance(exc, PermissionError):
        return SecurityError("ERR-UNAUTHORIZED-WRITE", f"Permission denied writing {name}: {exc}")
    return PipelineError("ERR-RUN-BLOCKED", f"Failed writing {name}: {exc}")


def append_journal(workspace_root: Path | str, entry: dict[str, Any]) -> None:
    """Append-only journal entry for crash recovery of multi-file commits."""
    j = extended(layout_for(workspace_root).path("commit_journal"))
    try:
        j.parent.mkdir(parents=True, exist_ok=True)
        with j.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        raise write_error(exc, j) from exc


def _content_digest(content: str | bytes) -> str:
    return hashlib.sha256(content.encode("utf-8") if isinstance(content, str) else content).hexdigest()


def commit_files_idempotent(
    workspace_root: Path | str,
    files: dict[str, str | bytes],
    idempotency_key: str,
    payload_digest: str | None = None,
) -> dict[str, Any]:
    """KRN-008: multi-file atomic commit guarded by an idempotency key + journal.

    - Duplicate key with same payload digest -> original receipt returned, NO file writes.
    - Duplicate key with a different payload digest -> rejected (ERR-IDEMPOTENCY-CONFLICT).
    - New key -> journal PREPARED, write files, journal COMMITTED, persist receipt.
    """
    root = Path(workspace_root).resolve()

    existing_disk = load_receipt(root, idempotency_key)
    existing = existing_disk or _IDEMPOTENCY_REGISTRY.get((str(root), idempotency_key))
    if existing is not None:
        if payload_digest is not None and existing.get("payload_digest") not in (None, payload_digest):
            raise SecurityError(
                "ERR-IDEMPOTENCY-CONFLICT",
                f"idempotency_key {idempotency_key!r} already committed with a different payload digest",
            )
        if existing_disk is None:
            atomic_write(_receipt_path(root, idempotency_key), json.dumps(existing, indent=2, sort_keys=True))
        existing = dict(existing)
        existing["duplicate"] = True
        return existing

    # Path containment for every target before any write (KRN-009).
    resolved_files: dict[Path, str | bytes] = {}
    for rel, content in files.items():
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError as e:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"commit target escapes workspace: {rel}") from e
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"unsafe commit path: {rel}")
        resolved_files[target] = content

    journal_entry = {
        "event": "PREPARED",
        "idempotency_key": idempotency_key,
        "payload_digest": payload_digest,
        "files": {str(t.relative_to(root)): _content_digest(c) for t, c in resolved_files.items()},
        "timestamp": time.time(),
    }
    append_journal(root, journal_entry)

    committed: list[str] = []
    try:
        for target, content in resolved_files.items():
            atomic_write(target, content)
            committed.append(target.relative_to(root).as_posix())
        append_journal(root, {"event": "COMMITTING", "idempotency_key": idempotency_key, "timestamp": time.time()})
    except Exception:
        # justified: crash-recovery boundary - the journal must learn a commit failed whatever the fault was (OOM, KeyboardInterrupt, ENOSPC); narrowing it would leave the journal claiming PREPARED forever
        # Crash/error mid-write: leave journal PREPARED; recover_journal will roll back.
        try:
            append_journal(root, {"event": "WRITE_FAILED", "idempotency_key": idempotency_key, "timestamp": time.time()})
        except (OSError, PipelineError, SecurityError) as journal_exc:
            _LOG.warning("Failed recording WRITE_FAILED for %s: %s", idempotency_key, journal_exc)
        raise

    receipt = {
        "idempotency_key": idempotency_key,
        "payload_digest": payload_digest,
        "committed_files": sorted(committed),
        "receipt_id": hashlib.sha256(f"{idempotency_key}|{payload_digest}|{time.time()}".encode("utf-8")).hexdigest()[:16],
        "timestamp": time.time(),
        "status": "COMMITTED",
        "duplicate": False,
    }
    append_journal(root, {"event": "COMMITTED", **receipt})
    record_idempotent(idempotency_key, receipt, workspace_root=root)
    return receipt


def _safe_commit_target(root: Path, rel: str) -> Path | None:
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        return None
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root):
        return None
    return target


def _file_matches_digest(target: Path, digest: str) -> bool:
    io_path = extended(target)
    if not io_path.is_file():
        return False
    raw = io_path.read_bytes()
    if _content_digest(raw) == digest:
        return True
    return _is_windows() and b"\r\n" in raw and _content_digest(raw.replace(b"\r\n", b"\n")) == digest


def recover_journal(workspace_root: Path | str) -> dict[str, list[str]]:
    """KRN-008 crash recovery: replay the write-ahead journal.

    For every idempotency_key with COMMITTED whose receipt file is missing, backfill
    the receipt from the journal. For every key with PREPARED and neither COMMITTED
    nor ROLLED_BACK: if all listed files exist with matching digests, finalize
    (COMMITTED + receipt); otherwise roll back partial writes and record ROLLED_BACK.
    """
    root = Path(workspace_root).resolve()
    journal = extended(layout_for(root).path("commit_journal"))
    summary: dict[str, list[str]] = {"completed": [], "rolled_back": [], "clean": []}
    if not journal.exists():
        return summary

    pending: dict[str, dict[str, Any]] = {}
    committed: dict[str, dict[str, Any]] = {}
    try:
        lines = journal.read_text(encoding="utf-8").splitlines()
    except OSError:
        return summary
    for line in lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        key = entry.get("idempotency_key")
        if not isinstance(key, str) or not key:
            continue
        ev = entry.get("event")
        if ev == "PREPARED":
            pending[key] = entry
            committed.pop(key, None)
        elif ev == "COMMITTED":
            committed[key] = entry
            pending.pop(key, None)
        elif ev == "ROLLED_BACK":
            pending.pop(key, None)
            committed.pop(key, None)

    for key, entry in committed.items():
        existing_receipt = load_receipt(root, key)
        if existing_receipt is None:
            receipt = {k: v for k, v in entry.items() if k != "event"}
            receipt.setdefault("idempotency_key", key)
            receipt.setdefault("status", "COMMITTED")
            receipt.setdefault("duplicate", False)
            _IDEMPOTENCY_REGISTRY[(str(root), key)] = receipt
            atomic_write(_receipt_path(root, key), json.dumps(receipt, indent=2, sort_keys=True))
            summary["completed"].append(key)
        else:
            _IDEMPOTENCY_REGISTRY[(str(root), key)] = existing_receipt
            summary["clean"].append(key)

    for key, entry in pending.items():
        raw_files = entry.get("files")
        files = raw_files if isinstance(raw_files, dict) else {}
        resolved_targets: list[tuple[str, Path, str]] = []
        all_match = bool(files)
        for rel, digest in files.items():
            target = _safe_commit_target(root, str(rel))
            if target is None:
                all_match = False
                continue
            resolved_targets.append((str(rel), target, str(digest)))
            if not _file_matches_digest(target, str(digest)):
                all_match = False
        if all_match and files:
            receipt = {
                "idempotency_key": key,
                "payload_digest": entry.get("payload_digest"),
                "committed_files": sorted(Path(rel).as_posix() for rel in files),
                "receipt_id": hashlib.sha256(f"{key}|recovered|{time.time()}".encode()).hexdigest()[:16],
                "timestamp": time.time(),
                "status": "COMMITTED",
                "duplicate": False,
                "recovered": True,
            }
            append_journal(root, {"event": "COMMITTED", **receipt})
            _IDEMPOTENCY_REGISTRY[(str(root), key)] = receipt
            atomic_write(_receipt_path(root, key), json.dumps(receipt, indent=2, sort_keys=True))
            summary["completed"].append(key)
        else:
            for _, target, digest in resolved_targets:
                io_target = extended(target)
                if io_target.exists() and not _file_matches_digest(target, digest):
                    io_target.unlink(missing_ok=True)
            append_journal(root, {"event": "ROLLED_BACK", "idempotency_key": key, "timestamp": time.time()})
            summary["rolled_back"].append(key)
    return summary


def atomic_write(target_path: Path | str, content: str | bytes, sync: bool = True) -> Path:
    target = Path(target_path).resolve()
    io_target = extended(target)
    try:
        io_target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise write_error(exc, target) from exc

    # Use same directory to guarantee atomic rename across filesystem boundaries
    is_bytes = isinstance(content, bytes)
    mode = "wb" if is_bytes else "w"
    encoding = None if is_bytes else "utf-8"

    try:
        tmp_file = tempfile.NamedTemporaryFile(
            mode=mode,
            dir=io_target.parent,
            prefix=f".tmp_{io_target.name}_",
            delete=False,
            encoding=encoding,
        )
    except OSError as exc:
        raise write_error(exc, target) from exc
    tmp_path = Path(tmp_file.name)

    try:
        tmp_file.write(content)
        tmp_file.flush()
        if sync:
            os.fsync(tmp_file.fileno())
        tmp_file.close()

        # Atomic replace
        os.replace(tmp_path, io_target)
        return target
    except Exception as exc:
        try:
            if not tmp_file.closed:
                tmp_file.close()
        except OSError as close_exc:
            _LOG.debug("Failed closing temp file %s: %s", tmp_path, close_exc)
        io_tmp = extended(tmp_path)
        if io_tmp.exists():
            try:
                os.unlink(io_tmp)
            except OSError as unlink_exc:
                _LOG.debug("Failed removing temp file %s: %s", io_tmp, unlink_exc)
        if isinstance(exc, OSError):
            raise write_error(exc, target) from exc
        raise


__all__ = [
    "atomic_write",
    "extended",
    "record_idempotent",
    "append_journal",
    "commit_files_idempotent",
    "recover_journal",
    "load_receipt",
    "write_error",
]
