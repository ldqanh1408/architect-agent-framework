"""Run state seal and integrity verification (KRN-002, E2E-19, E2E-24)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import stat
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from filelock import FileLock, Timeout as FileLockTimeout

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import corrupt_error
from architect_framework.application.kernel.trust_root import ERR_KEY, TrustRoot
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError, TamperError
from architect_framework.domain.utils.credential_patterns import is_secret_path

_LOG = logging.getLogger(__name__)
SEAL_TAMPER_ERROR_CODE = "ERR-STATE-TAMPERED"
SEAL_REQUIRES_HMAC_LOCK = True


def lock_file_path(layout: Any, name: str) -> Path:
    """Single authority resolving lock files under ``locks_dir`` (S02.1)."""
    return Path(layout.path("locks_dir")) / name


def is_pid_alive(pid: int) -> bool:
    """Return True when OS process ``pid`` is currently running (S02.6 dead-lock cleanup)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415

        win_dll: Any = getattr(ctypes, "WinDLL")
        get_last_err: Any = getattr(ctypes, "get_last_error")
        kernel32 = win_dll("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return bool(get_last_err() == 5)  # ERROR_ACCESS_DENIED => process exists
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259)
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError as exc:
        _LOG.debug("Lock holder PID %s is no longer active (%s)", pid, exc)
        return False
    except PermissionError:
        return True
    return True


def _is_link_or_junction(path: Path) -> bool:
    """Return True when ``path`` is a symlink or Windows NTFS junction."""
    return bool(path.is_symlink() or getattr(path, "is_junction", lambda: False)())


def _format_lock_started_at(lock: dict[str, Any]) -> str:
    raw_started = lock.get("started_at")
    if isinstance(raw_started, str) and raw_started.strip():
        return raw_started.strip()
    raw_ts = lock.get("ts")
    if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
        return datetime.fromtimestamp(float(raw_ts), tz=timezone.utc).isoformat()
    return "unknown"


@dataclass(frozen=True)
class StateSeal:
    run_id: str
    stage: str
    source_sha256: str
    contracts_sha256: str
    artifact_count: int
    timestamp: float
    signature: str = ""

    def payload_bytes(self) -> bytes:
        d = {
            "run_id": self.run_id,
            "stage": self.stage,
            "source_sha256": self.source_sha256,
            "contracts_sha256": self.contracts_sha256,
            "artifact_count": self.artifact_count,
            "timestamp": round(self.timestamp, 2),
        }
        return json.dumps(d, sort_keys=True, separators=(",", ":")).encode("utf-8")


class StateSealManager:
    """Manages creation, verification, and persistence of run state seals."""

    def __init__(self, workspace_root: Path | str, key_provider: KeyProvider | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.key_provider = key_provider or KeyProvider.get_run_key()
        layout = layout_for(self.workspace_root)
        self.seal_file = layout.path("run_state_seal")
        self.lock_file = layout.path("run_lock")
        self.lock_archive_dir = layout.path("locks_dir")
        self._cas_version: int = 0
        self.last_lock_rotation: dict[str, Any] | None = None

    def compute_source_digest(self, paths: list[Path | str] | None = None) -> str:
        h = hashlib.sha256()
        target_paths = paths or [self.workspace_root / "src", self.workspace_root / "docs"]
        for p in sorted(target_paths, key=lambda x: str(x)):
            path = Path(p)
            if is_secret_path(path):
                continue
            if path.is_file():
                h.update(path.read_bytes())
            elif path.is_dir():
                for root, _, files in os.walk(path):
                    for f in sorted(files):
                        fp = Path(root) / f
                        if is_secret_path(fp):
                            continue
                        h.update(fp.name.encode("utf-8"))
                        h.update(fp.read_bytes())
        return h.hexdigest()

    def _validate_lock_path(self) -> None:
        """Validate run-lock and control-dir path safety before any read or write (S02.6, T10)."""
        parent = self.lock_file.parent
        if _is_link_or_junction(parent):
            raise corrupt_error(self.lock_file, "run_lock", "control directory is a symlink or junction")
        if _is_link_or_junction(self.lock_file):
            raise corrupt_error(self.lock_file, "run_lock", "lock path is a symlink or junction")
        try:
            PathGuard.assert_within_root(self.lock_file, self.workspace_root, allow_symlinks=False)
        except SecurityError as exc:
            raise corrupt_error(self.lock_file, "run_lock", str(exc)) from exc
        if os.path.lexists(parent) and not parent.is_dir():
            raise corrupt_error(self.lock_file, "run_lock", "control directory is not a directory")
        if os.path.lexists(self.lock_file):
            try:
                st = os.lstat(self.lock_file)
            except OSError as exc:
                raise corrupt_error(self.lock_file, "run_lock", str(exc)) from exc
            if not stat.S_ISREG(st.st_mode) or not self.lock_file.is_file():
                raise corrupt_error(self.lock_file, "run_lock", "lock path is not a regular file")

    def load_run_lock(self) -> dict[str, Any] | None:
        """Read and validate the persisted run lock; returns None when absent, fails closed on corruption (S02.6, T10)."""
        self._validate_lock_path()
        if not os.path.lexists(self.lock_file):
            return None
        try:
            data = json.loads(self.lock_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise corrupt_error(self.lock_file, "run_lock", str(exc)) from exc
        if not isinstance(data, dict):
            raise corrupt_error(self.lock_file, "run_lock", "not a JSON object")
        pid = data.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise corrupt_error(self.lock_file, "run_lock", f"invalid or missing pid: {pid!r}")
        version = data.get("version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise corrupt_error(self.lock_file, "run_lock", f"invalid or missing version: {version!r}")
        return data

    def _check_live_holder(self, existing: dict[str, Any]) -> None:
        holder_pid = existing["pid"]
        if holder_pid != os.getpid() and is_pid_alive(holder_pid):
            started_at = _format_lock_started_at(existing)
            holder_run_id = existing.get("run_id")
            raise PipelineError(
                "ERR-RUN-BLOCKED",
                f"Workspace run lock is held by pid {holder_pid} (started_at={started_at}, run_id={holder_run_id}).",
                details={
                    "holder_pid": holder_pid,
                    "started_at": started_at,
                    "holder_ts": existing.get("ts"),
                    "holder_run_id": holder_run_id,
                },
            )

    def acquire_run_lock(
        self, run_id: str, expected_version: int | None = None, *, reentrant: bool = False
    ) -> dict[str, Any]:
        """KRN-005 / S02.6: single-writer run lock with live-holder blocking and CAS on reinit.

        - Fails closed with ``StateCorruptError("ERR-STATE-CORRUPT")`` and zero disk writes
          when the lock path or payload is corrupt, unreadable, non-regular, or a symlink/junction.
        - If held by another live OS process, fails closed immediately with ``ERR-RUN-BLOCKED``
          naming holder pid and start time without modifying disk state.
        - When ``reentrant=True`` and this exact process already holds the lock for ``run_id``
          (with ``expected_version is None``), returns the existing lock without churning `.bak` files.
        - Archives the old lock into `.aaf/locks/` (never blind-overwrites).
        - If `expected_version` is given, the persisted lock version must match it,
          otherwise TamperError is raised (compare-and-swap).
        - New lock version = old version + 1.
        """
        import time as _time

        self.last_lock_rotation = None
        pre = self.load_run_lock()
        if pre is not None:
            self._check_live_holder(pre)
            if (
                reentrant
                and expected_version is None
                and pre["pid"] == os.getpid()
                and pre.get("run_id") == run_id
            ):
                return pre
            if expected_version is not None and pre["version"] != expected_version:
                raise TamperError(
                    SEAL_TAMPER_ERROR_CODE,
                    f"CAS mismatch on run lock: expected version {expected_version}, on-disk {pre['version']}.",
                )
        mutex_path = self.lock_archive_dir / "run-lock-op.lock"
        try:
            mutex_path.parent.mkdir(parents=True, exist_ok=True)
            mutex = FileLock(str(mutex_path), timeout=5.0)
        except OSError as exc:
            raise corrupt_error(self.lock_file, "run_lock", str(exc)) from exc
        try:
            with mutex:
                existing = self.load_run_lock()
                old_version = 0
                archive: Path | None = None
                pre_lock_stat: list[int] | None = None
                if existing is not None:
                    self._check_live_holder(existing)
                    if (
                        reentrant
                        and expected_version is None
                        and existing["pid"] == os.getpid()
                        and existing.get("run_id") == run_id
                    ):
                        return existing
                    st = self.lock_file.stat()
                    pre_lock_stat = [st.st_size, st.st_mtime_ns]
                    old_version = existing["version"]
                    if expected_version is not None and old_version != expected_version:
                        raise TamperError(
                            SEAL_TAMPER_ERROR_CODE,
                            f"CAS mismatch on run lock: expected version {expected_version}, on-disk {old_version}.",
                        )
                    self.seal_file.parent.mkdir(parents=True, exist_ok=True)
                    # Archive old lock instead of blind overwrite
                    self.lock_archive_dir.mkdir(parents=True, exist_ok=True)
                    archive = self.lock_archive_dir / f"run.lock.{int(_time.time() * 1000)}.bak"
                    atomic_write(archive, json.dumps(existing, indent=2))
                else:
                    self.seal_file.parent.mkdir(parents=True, exist_ok=True)
                now = _time.time()
                new_version = old_version + 1
                self._cas_version = new_version
                lock = {
                    "run_id": run_id,
                    "version": new_version,
                    "pid": os.getpid(),
                    "ts": now,
                    "started_at": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
                }
                atomic_write(self.lock_file, json.dumps(lock, indent=2))
                self.last_lock_rotation = {
                    "pre_lock_stat": pre_lock_stat,
                    "archive_path": archive,
                    "lock_file": self.lock_file,
                    "mutex_path": mutex_path,
                }
                return lock
        except FileLockTimeout as exc:
            raise PipelineError(
                "ERR-RUN-BLOCKED",
                f"Timed out waiting for workspace run lock mutex: {mutex_path}",
            ) from exc

    def release_run_lock(self) -> None:
        self._validate_lock_path()
        if os.path.lexists(self.lock_file):
            self.lock_file.unlink()

    def create_seal(self, run_id: str, stage: str, source_sha256: str, contracts_sha256: str, artifact_count: int) -> StateSeal:
        import time
        unsigned = StateSeal(
            run_id=run_id,
            stage=stage,
            source_sha256=source_sha256,
            contracts_sha256=contracts_sha256,
            artifact_count=artifact_count,
            timestamp=time.time(),
        )
        sig = self.key_provider.sign(unsigned.payload_bytes())
        seal = StateSeal(
            run_id=run_id,
            stage=stage,
            source_sha256=source_sha256,
            contracts_sha256=contracts_sha256,
            artifact_count=artifact_count,
            timestamp=unsigned.timestamp,
            signature=sig,
        )
        # Persist sealed state atomically
        atomic_write(self.seal_file, json.dumps(asdict(seal), indent=2))
        return seal

    def verify_seal(self, seal: StateSeal) -> bool:
        if SEAL_REQUIRES_HMAC_LOCK and not seal.signature:
            raise TamperError(SEAL_TAMPER_ERROR_CODE, "State seal signature is missing.")
        return self.key_provider.verify(seal.payload_bytes(), seal.signature)

    def load_persisted_seal(self) -> StateSeal:
        if not self.seal_file.exists():
            raise TamperError(SEAL_TAMPER_ERROR_CODE, "No persisted state seal found.")
        try:
            data = json.loads(self.seal_file.read_text(encoding="utf-8"))
            seal = StateSeal(**data)
            self.verify_seal(seal)
            return seal
        except (OSError, ValueError, TypeError, TamperError) as e:
            raise TamperError(SEAL_TAMPER_ERROR_CODE, f"Corrupt or tampered state seal: {e}") from e


def sign_receipt_ed25519(trust_root: TrustRoot, data: bytes | str) -> str:
    """Sign ``data`` with the workspace Ed25519 trust-root key (SPEC_08 S08.2)."""
    key_id = trust_root.key_id  # validates existence, file/dir modes (T-06), and key type
    loaded = serialization.load_pem_private_key(trust_root.private_path.read_bytes(), password=None)
    if not isinstance(loaded, Ed25519PrivateKey):
        raise SecurityError(ERR_KEY, "the workspace key is not an ed25519 key")
    raw = data.encode("utf-8") if isinstance(data, str) else data
    sig_b64 = base64.b64encode(loaded.sign(raw)).decode("ascii")
    return f"ed25519:{key_id}:{sig_b64}"


def verify_receipt_ed25519(
    trust_root: TrustRoot,
    public_dir: Path,
    data: bytes | str,
    signature: str,
) -> bool:
    """Verify an ``ed25519:<key_id>:<base64>`` signature against ``trust_root`` (SPEC_08 S08.2)."""
    parts = signature.split(":", 2)
    if len(parts) != 3 or parts[0] != "ed25519" or not parts[1] or not parts[2]:
        raise TamperError(SEAL_TAMPER_ERROR_CODE, "Malformed Ed25519 signature.")
    key_id, sig_b64 = parts[1], parts[2]
    expected_pub = trust_root.public_raw  # validates existence, file/dir modes (T-06), and key type
    if trust_root.key_id != key_id:
        raise TamperError(SEAL_TAMPER_ERROR_CODE, "Ed25519 signature key_id does not match trust root.")
    pub_file = public_dir / f"{key_id}.pub"
    if pub_file.is_file():
        try:
            exported_raw = base64.b64decode(pub_file.read_text(encoding="utf-8").strip(), validate=True)
        except (OSError, ValueError, binascii.Error) as exc:
            raise TamperError(SEAL_TAMPER_ERROR_CODE, f"Corrupt exported public key: {exc}") from exc
        if exported_raw != expected_pub:
            raise TamperError(SEAL_TAMPER_ERROR_CODE, "Exported public key does not match trust root.")
    try:
        sig_bytes = base64.b64decode(sig_b64, validate=True)
        raw = data.encode("utf-8") if isinstance(data, str) else data
        Ed25519PublicKey.from_public_bytes(expected_pub).verify(sig_bytes, raw)
    except (ValueError, binascii.Error, InvalidSignature) as exc:
        raise TamperError(SEAL_TAMPER_ERROR_CODE, "Ed25519 signature mismatch.") from exc
    return True


__all__ = ["StateSeal", "StateSealManager", "sign_receipt_ed25519", "verify_receipt_ed25519"]
