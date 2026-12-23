"""Run-scoped ephemeral cryptographic key provider (KRN-001, E2E-10).

Keys are held in memory only, never written to disk, and scoped to the active run.
"""

from __future__ import annotations

import hmac
import os
import secrets
from hashlib import sha256
from typing import ClassVar

from architect_framework.domain.errors import SecurityError, TamperError


class KeyProvider:
    """Manages ephemeral HMAC keys for run-scoped state seals and subagent leases."""

    _instance: ClassVar[KeyProvider | None] = None

    def __init__(self, run_key: bytes | None = None) -> None:
        self._key = run_key or secrets.token_bytes(32)

    @classmethod
    def get_run_key(cls, run_id: str | None = None) -> KeyProvider:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def install(cls, secret: bytes) -> KeyProvider:
        """Use a durable secret as the run key (task M12-08), so a second process verifies what the first one signed.

        The composition root of the command line does this; a bare server keeps the ephemeral key of KRN-001.
        """
        cls._instance = cls(secret)
        return cls._instance

    @classmethod
    def active_run_key(cls) -> "KeyProvider | None":
        """Return an already-established key without creating a new one.

        This distinction is critical for offline receipt verification: a newly
        created process-local key must never be mistaken for the key that signed
        an artifact in a previous process.
        """
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        cls._instance = None

    def sign(self, data: bytes | str) -> str:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return hmac.new(self._key, data, sha256).hexdigest()

    def verify(self, data: bytes | str, signature: str) -> bool:
        if isinstance(data, str):
            data = data.encode("utf-8")
        expected = hmac.new(self._key, data, sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise TamperError(
                "ERR-STATE-TAMPERED", "HMAC signature mismatch: potential state tampering or forged ticket."
            )
        return True

    def assert_no_raw_key_on_disk(self, workspace_root: str | os.PathLike[str]) -> None:
        ws = str(workspace_root)
        for root, _, files in os.walk(ws):
            for f in files:
                if f in ("hmac.key", "run.key", "secret.key") or f.endswith(".key"):
                    full_p = os.path.join(root, f)
                    raise SecurityError("ERR-SECRET-IN-ARTIFACT", f"Raw HMAC key discovered on disk: {full_p}")

    def is_available(self) -> bool:
        """Key is available only while held ephemerally in memory (KRN-015 resume check)."""
        return self._key is not None and len(self._key) >= 32


__all__ = ["KeyProvider"]
