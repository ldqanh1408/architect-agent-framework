"""Domain exception hierarchy for Architect Agent Framework (V32).

Every error maps to a canonical error code defined in contracts/error-catalog.yml.
"""

from __future__ import annotations

from typing import Any, Mapping


class AafError(Exception):
    """Root exception for all domain and runtime failures."""

    def __init__(self, code: str, message: str, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.code,
            "message": self.message,
            "details": self.details,
        }


class SecurityError(AafError):
    """Security violations (credentials, untrusted path traversal, unauthorized write)."""


class TamperError(AafError):
    """Integrity seal or HMAC verification mismatch."""


class StateCorruptError(AafError):
    """A persisted runtime state file is truncated or unreadable (ERR-STATE-CORRUPT)."""


class LeaseError(AafError):
    """Subagent job lease expiration or ticket invalidation."""


class BridgeError(AafError):
    """Skill Bridge lifecycle, resolution, or asset missing failures."""


class PipelineError(AafError):
    """Pipeline state machine transition or precondition failure."""


class JevError(AafError):
    """JEV judge verification, transport, or abstain conditions."""


class SchemaError(AafError):
    """Payload or contract schema validation failure."""


__all__ = [
    "AafError",
    "SecurityError",
    "TamperError",
    "LeaseError",
    "StateCorruptError",
    "BridgeError",
    "PipelineError",
    "JevError",
    "SchemaError",
]
