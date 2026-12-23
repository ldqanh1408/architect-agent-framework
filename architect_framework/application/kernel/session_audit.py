"""Fail-closed host session-log auditor for human-answer attestation.

Plain mappings and writable JSONL files are claims, not proof. L2 attestation is
possible only when a trusted host integration injects a signature verifier that
checks the event against a host-held key. The Free runtime ships no such key and
therefore never promotes itself to L2 based on a caller boolean or self-authored
log line.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from architect_framework.application import ports as app_ports

_LOG = logging.getLogger(__name__)

from architect_framework.domain.utils.credential_patterns import is_secret_path


SignatureVerifier = Callable[[Mapping[str, Any]], bool]

# Session-audit policy constants inlined in P05-09 (master plan §6).
SESSION_LOG_ATTESTATION_CEILING = "L2"
REQUIRED_AUDIT_FIELDS: tuple[str, ...] = ("actor", "timestamp", "command", "exit_code", "session_id")
FORBIDDEN_EVENTS: frozenset[str] = frozenset({"unauthorized_write", "secret_leak", "out_of_scope_read"})


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        value = app_ports.get_yaml_parser().safe_load(path.read_text(encoding="utf-8")) or {}
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeDecodeError, app_ports.YamlParseError) as exc:
        _LOG.debug("Unreadable harness descriptor YAML %s: %s", path, exc)
        return {}


def _iter_session_log_files(home: Path, patterns: list[str]) -> Iterator[Path]:
    for pat in patterns:
        for p in sorted(home.glob(pat), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
            if p.is_file() and not p.is_symlink() and not is_secret_path(p):
                yield p


def _log_text(path: Path) -> str:
    """The decoded text of one session log. A `.zstd` log needs the optional decoder; its absence is a read failure."""
    if path.suffix != ".zstd":
        return path.read_text(encoding="utf-8", errors="strict")
    import zstandard  # optional; absence fails closed

    try:
        raw: bytes = zstandard.ZstdDecompressor().decompress(path.read_bytes(), max_output_size=10_000_000)
    except zstandard.ZstdError as exc:
        raise ValueError(f"corrupt zstd session log {path.name}: {exc}") from exc
    return raw.decode("utf-8", errors="strict")


def _read_log_events(path: Path, max_lines: int = 200) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    try:
        text = _log_text(path)
    except (OSError, ValueError, ImportError):
        return events
    for line in text.splitlines()[-max_lines:]:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


class SessionLogAuditor:
    """Cross-check human events using an externally trusted signature verifier."""

    def __init__(
        self,
        contracts_dir: Path | str,
        home: Path | str | None = None,
        signature_verifier: SignatureVerifier | None = None,
    ) -> None:
        self.contracts_dir = Path(contracts_dir).resolve()
        self.home = Path(home).resolve() if home else Path.home()
        self.signature_verifier = signature_verifier
        self.required_fields: list[str] = list(REQUIRED_AUDIT_FIELDS)
        self.attestation_ceiling: str = SESSION_LOG_ATTESTATION_CEILING
        self.forbidden_events: set[str] = set(FORBIDDEN_EVENTS)

    def harness_log_patterns(self, harness: str | None = None) -> list[str]:
        if not harness:
            return []
        descriptor = _load_yaml(self.contracts_dir / "harnesses" / f"{harness}.yml")
        if not descriptor:
            descriptor = _load_yaml(self.contracts_dir / "harnesses" / f"{harness}.yaml")
        session_log = descriptor.get("session_log") or {}
        return [str(p) for p in (session_log.get("home_glob_patterns") or [])]

    @staticmethod
    def _timestamp_valid(value: Any) -> bool:
        if isinstance(value, (int, float)):
            return value > 0
        if not isinstance(value, str) or not value.strip():
            return False
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False

    def _valid_audit_event(self, entry: Mapping[str, Any]) -> bool:
        if self.signature_verifier is None:
            return False
        event_name = str(entry.get("event") or entry.get("type") or "").lower()
        if event_name in self.forbidden_events:
            return False
        actor = entry.get("actor") or entry.get("identity")
        if not isinstance(actor, str) or not actor.strip():
            return False
        if any(field not in entry for field in self.required_fields):
            return False
        if not self._timestamp_valid(entry.get("timestamp")):
            return False
        if not isinstance(entry.get("command"), str) or not entry["command"].strip():
            return False
        if not isinstance(entry.get("session_id"), str) or not entry["session_id"].strip():
            return False
        exit_code = entry.get("exit_code")
        if isinstance(exit_code, bool) or not isinstance(exit_code, (int, float, str)):
            return False
        if isinstance(exit_code, str) and not exit_code.strip().lstrip("-").isdigit():
            return False
        try:
            return self.signature_verifier(entry) is True
        except Exception:
            # justified: injected signature verifier - a host-supplied callable may raise anything; returning False keeps attestation fail-closed and never promotes a caller claim to L2
            return False

    def _valid_entry(self, entry: Mapping[str, Any], question_id: str) -> bool:
        """A matching signed audit event; caller-provided mappings are never trusted."""
        raw_data = entry.get("data")
        data: Mapping[str, Any] = raw_data if isinstance(raw_data, dict) else {}
        qid = entry.get("question_id") or data.get("question_id")
        return bool(qid == question_id and self._valid_audit_event(entry))

    def find_disk_attestation(self, question_id: str, harness: str | None = None) -> dict[str, Any]:
        for log_file in _iter_session_log_files(self.home, self.harness_log_patterns(harness)):
            for event in _read_log_events(log_file):
                if self._valid_entry(event, question_id):
                    return {
                        "human_attested": True,
                        "source": "verified_host_session_log",
                        "session_id": event.get("session_id"),
                        "log_file": str(log_file),
                    }
        return {"human_attested": False, "source": "untrusted_or_missing_host_log", "session_id": None, "log_file": None}

    def attest(
        self,
        question_id: str,
        answer: str,
        host_session_log: Mapping[str, Any] | None = None,
        harness: str | None = None,
    ) -> dict[str, Any]:
        """Only accepts an independently verified on-disk host event.

        ``host_session_log`` is deliberately ignored: accepting a complete dict
        from the caller would allow an agent to manufacture its own human proof.
        """
        if host_session_log is not None:
            return {"human_attested": False, "source": "caller_supplied_record_untrusted", "session_id": None, "log_file": None}
        return self.find_disk_attestation(question_id, harness=harness)

    def has_valid_session_log(self, harness: str | None = None) -> bool:
        """Return true only after a trusted host signature verifier validates a full audit event."""
        if self.signature_verifier is None:
            return False
        for log_file in _iter_session_log_files(self.home, self.harness_log_patterns(harness)):
            for event in _read_log_events(log_file):
                if self._valid_audit_event(event):
                    return True
        return False


__all__ = [
    "FORBIDDEN_EVENTS",
    "REQUIRED_AUDIT_FIELDS",
    "SESSION_LOG_ATTESTATION_CEILING",
    "SessionLogAuditor",
    "SignatureVerifier",
]
