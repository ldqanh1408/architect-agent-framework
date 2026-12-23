"""Secret and token redaction for logs, transcripts, snapshots, and error echoes (SPEC_12 S12.1 #3, P09-08).

All credential and token redaction flows through this module (extending domain ``credential_patterns``)
and fails closed with typed ``AafError`` exceptions on invalid inputs, corrupt JSON, or unreadable files.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.domain.utils.credential_patterns import (
    FORBIDDEN_CONTENT_PATTERNS,
    PRIVATE_KEY_BLOCK,
)

DEFAULT_REDACTION_MARKER = "[credential removed by the secret scanner]"
ENV_SECRET_NAMES: tuple[str, ...] = ("AAF_DECISION_API_KEY",)

TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "decision_api_key_env",
        re.compile(r"(?:AAF_DECISION_API_KEY|DECISION_API_KEY)\s*[:=]\s*['\"]?[A-Za-z0-9_.\-]{20,}['\"]?"),
    ),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE)),
    ("legacy_openai_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    (
        "secret_header",
        re.compile(r"""(?i)\b(?:x-api-key|x-auth-token)\s*:\s*['"]?[A-Za-z0-9._~+/=-]{16,}['"]?"""),
    ),
    (
        "json_secret_field",
        re.compile(
            r"""(?i)(["'](?:api[_-]?key|jev_api_key|decision_api_key|access_token|refresh_token|client_secret|auth_token|bearer_token|secret_key|private_key)["']\s*:\s*["'])[A-Za-z0-9._+/=-]{20,}(["'])"""
        ),
    ),
)

_URL_USERINFO_RE = re.compile(r"\b(https?://)([^/\s:@]+:[^/\s@]+)@")
_SECRET_FIELD_KEY_RE = re.compile(
    r"^(?:api[_-]?key|jev_api_key|decision_api_key|access_token|refresh_token|client_secret|auth_token|bearer_token|secret_key|private_key)$",
    re.IGNORECASE,
)
_SECRET_FIELD_VALUE_RE = re.compile(r"^[A-Za-z0-9._+/=-]{20,}$")
_EXCEPTION_FORMATTER = logging.Formatter()
_LOG_LOCK = threading.RLock()
_BASE_LOG_FACTORY: Callable[..., logging.LogRecord] | None = None
_LOG_REDACTION_CONFIG: tuple[str, str] = (DEFAULT_REDACTION_MARKER, "architect_framework")


class SecretRedactionError(SecurityError):
    """Raised when redaction cannot safely run or encounters invalid/unreadable input."""

    def __init__(self, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__("ERR-SECRET-IN-ARTIFACT", message, details=details)
        self.error_code = self.code


def _validate_marker(marker: Any) -> str:
    if not isinstance(marker, str) or not marker.strip():
        raise SecretRedactionError("redaction marker must be a non-empty string")
    return marker


def _normalize_extra_secrets(extra_secrets: Sequence[str], *, include_env: bool) -> tuple[str, ...]:
    if isinstance(extra_secrets, (str, bytes)):
        raise SecretRedactionError("extra_secrets must be a sequence of strings, not str/bytes")
    collected: list[str] = []
    for item in extra_secrets:
        if not isinstance(item, str):
            raise SecretRedactionError(f"extra_secrets entries must be strings, got {type(item).__name__}")
        if len(item) >= 4:
            collected.append(item)
    if include_env:
        collected.extend(env_secrets())
    # Deduplicate and replace longest values first so shorter substrings cannot leave a fragment behind.
    return tuple(sorted(set(collected), key=len, reverse=True))


def env_secrets(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Return active non-empty decision/API secret values from the environment."""
    env = os.environ if environ is None else environ
    values = [
        val.strip()
        for name in ENV_SECRET_NAMES
        if isinstance((val := env.get(name)), str) and len(val.strip()) >= 8
    ]
    return tuple(sorted(set(values), key=len, reverse=True))


def scan_tokens(text: str, label: str = "text") -> list[str]:
    """Scan ``text`` for forbidden credentials and token patterns (SPEC_12 S12.1 #3)."""
    if not isinstance(text, str):
        raise SecretRedactionError(f"scan_text input must be str, got {type(text).__name__}")
    if not isinstance(label, str) or not label:
        raise SecretRedactionError("scan_text label must be a non-empty string")
    safe_label = redact_text(label, DEFAULT_REDACTION_MARKER)
    findings: list[str] = []
    for name, pattern in (*FORBIDDEN_CONTENT_PATTERNS, *TOKEN_PATTERNS):
        if pattern.search(text):
            findings.append(f"Forbidden credential pattern '{name}' detected in {safe_label}")
    return findings


def redact_text(
    text: str,
    marker: str = DEFAULT_REDACTION_MARKER,
    *,
    extra_secrets: Sequence[str] = (),
    include_env: bool = False,
) -> str:
    """Replace all secret patterns, tokens, URL userinfo, and explicit secrets in ``text`` with ``marker``."""
    if not isinstance(text, str):
        raise SecretRedactionError(f"redaction input must be str, got {type(text).__name__}")
    safe_marker = _validate_marker(marker)
    literals = _normalize_extra_secrets(extra_secrets, include_env=include_env)
    result = PRIVATE_KEY_BLOCK.sub(safe_marker, text)
    for _, pattern in FORBIDDEN_CONTENT_PATTERNS:
        result = pattern.sub(safe_marker, result)
    for name, pattern in TOKEN_PATTERNS:
        if name == "json_secret_field":
            result = pattern.sub(lambda m: f"{m.group(1)}{safe_marker}{m.group(2)}", result)
        else:
            result = pattern.sub(safe_marker, result)
    result = _URL_USERINFO_RE.sub(lambda m: f"{m.group(1)}{safe_marker}@", result)
    for secret in literals:
        result = result.replace(secret, safe_marker)
    return result


def redact_value(
    value: Any,
    marker: str = DEFAULT_REDACTION_MARKER,
    *,
    extra_secrets: Sequence[str] = (),
    include_env: bool = False,
) -> Any:
    """Recursively redact strings inside structured mappings, lists, tuples, and sets."""
    safe_marker = _validate_marker(marker)
    literals = _normalize_extra_secrets(extra_secrets, include_env=include_env)
    return _redact_value_inner(value, safe_marker, literals)


def _redact_value_inner(value: Any, marker: str, literals: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return redact_text(value, marker, extra_secrets=literals, include_env=False)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            rk = _redact_value_inner(k, marker, literals) if isinstance(k, str) else k
            if (
                isinstance(k, str)
                and _SECRET_FIELD_KEY_RE.fullmatch(k.strip())
                and isinstance(v, str)
                and _SECRET_FIELD_VALUE_RE.fullmatch(v.strip())
            ):
                out[rk] = marker
            else:
                out[rk] = _redact_value_inner(v, marker, literals)
        return out
    if isinstance(value, list):
        return [_redact_value_inner(item, marker, literals) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value_inner(item, marker, literals) for item in value)
    if isinstance(value, set):
        return {_redact_value_inner(item, marker, literals) for item in value}
    raise SecretRedactionError(f"cannot redact unsupported value type {type(value).__name__}")


def redact_log_record(
    record: logging.LogRecord,
    marker: str = DEFAULT_REDACTION_MARKER,
    *,
    extra_secrets: Sequence[str] = (),
    include_env: bool = True,
) -> logging.LogRecord:
    """Redact message, formatted args, and exception traceback on a Python ``LogRecord`` in place."""
    if not isinstance(record, logging.LogRecord):
        raise SecretRedactionError(f"expected logging.LogRecord, got {type(record).__name__}")
    safe_marker = _validate_marker(marker)
    literals = _normalize_extra_secrets(extra_secrets, include_env=include_env)
    if record.args:
        try:
            rendered = record.getMessage()
        except (TypeError, ValueError) as exc:
            raise SecretRedactionError(f"invalid log record arguments: {exc}") from exc
        record.msg = redact_text(rendered, safe_marker, extra_secrets=literals, include_env=False)
        record.args = None
    else:
        record.msg = redact_text(str(record.msg), safe_marker, extra_secrets=literals, include_env=False)
    if record.exc_text:
        record.exc_text = redact_text(record.exc_text, safe_marker, extra_secrets=literals, include_env=False)
    elif isinstance(record.exc_info, tuple) and record.exc_info[0] is not None:
        tb_text = _EXCEPTION_FORMATTER.formatException(record.exc_info)
        record.exc_text = redact_text(tb_text, safe_marker, extra_secrets=literals, include_env=False)
    return record


class RedactingLogFilter(logging.Filter):
    """Logging filter that redacts secrets and tokens before emission."""

    def __init__(
        self,
        marker: str = DEFAULT_REDACTION_MARKER,
        *,
        extra_secrets: Sequence[str] = (),
        include_env: bool = True,
    ) -> None:
        super().__init__()
        self.marker = _validate_marker(marker)
        self.extra_secrets = tuple(extra_secrets)
        self.include_env = include_env

    def filter(self, record: logging.LogRecord) -> bool:
        redact_log_record(record, self.marker, extra_secrets=self.extra_secrets, include_env=self.include_env)
        return True


def install_log_redaction(marker: str = DEFAULT_REDACTION_MARKER, *, prefix: str = "architect_framework") -> None:
    """Install a package-wide idempotent ``LogRecord`` factory redacting ``prefix`` logger records."""
    global _BASE_LOG_FACTORY, _LOG_REDACTION_CONFIG
    safe_marker = _validate_marker(marker)
    if not isinstance(prefix, str) or not prefix.strip():
        raise SecretRedactionError("logger prefix must be a non-empty string")
    with _LOG_LOCK:
        _LOG_REDACTION_CONFIG = (safe_marker, prefix.strip())
        current = logging.getLogRecordFactory()
        if getattr(current, "_aaf_redacting_factory", False):
            return
        _BASE_LOG_FACTORY = current

        def _redacting_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
            assert _BASE_LOG_FACTORY is not None
            record = _BASE_LOG_FACTORY(*args, **kwargs)
            active_marker, active_prefix = _LOG_REDACTION_CONFIG
            if record.name == active_prefix or record.name.startswith(active_prefix + "."):
                redact_log_record(record, active_marker, include_env=True)
            return record

        _redacting_factory._aaf_redacting_factory = True  # type: ignore[attr-defined]
        logging.setLogRecordFactory(_redacting_factory)


def uninstall_log_redaction() -> None:
    """Restore the pre-install ``LogRecord`` factory when active."""
    global _BASE_LOG_FACTORY
    with _LOG_LOCK:
        current = logging.getLogRecordFactory()
        if getattr(current, "_aaf_redacting_factory", False) and _BASE_LOG_FACTORY is not None:
            logging.setLogRecordFactory(_BASE_LOG_FACTORY)
            _BASE_LOG_FACTORY = None


def redact_log_text(
    text: str,
    marker: str = DEFAULT_REDACTION_MARKER,
    *,
    extra_secrets: Sequence[str] = (),
    include_env: bool = True,
) -> str:
    """Redact multi-line plain log text line by line."""
    if not isinstance(text, str):
        raise SecretRedactionError(f"log text must be str, got {type(text).__name__}")
    safe_marker = _validate_marker(marker)
    literals = _normalize_extra_secrets(extra_secrets, include_env=include_env)
    return "\n".join(
        redact_text(line, safe_marker, extra_secrets=literals, include_env=False) for line in text.splitlines()
    ) + ("\n" if text.endswith("\n") else "")


def redact_jsonl_line(
    line: str,
    marker: str = DEFAULT_REDACTION_MARKER,
    *,
    extra_secrets: Sequence[str] = (),
    include_env: bool = True,
) -> str:
    """Parse one JSONL object line, redact all nested strings, and return compact JSON."""
    if not isinstance(line, str) or not line.strip():
        raise SecretRedactionError("JSONL log line must be a non-empty string")
    safe_marker = _validate_marker(marker)
    try:
        parsed = json.loads(line)
    except ValueError as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"JSONL log line is invalid JSON: {exc}") from exc
    if not isinstance(parsed, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "JSONL log line must decode to a JSON object")
    redacted = redact_value(parsed, safe_marker, extra_secrets=extra_secrets, include_env=include_env)
    return json.dumps(redacted, ensure_ascii=False)


def redact_transcript(
    transcript: Any,
    marker: str = DEFAULT_REDACTION_MARKER,
    *,
    extra_secrets: Sequence[str] = (),
    include_env: bool = True,
) -> Any:
    """Redact a structured transcript (list/dict) or JSON/text transcript; fail closed on invalid input."""
    safe_marker = _validate_marker(marker)
    if isinstance(transcript, str):
        stripped = transcript.lstrip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(transcript)
            except ValueError as exc:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Transcript JSON is corrupt: {exc}") from exc
            redacted = redact_value(parsed, safe_marker, extra_secrets=extra_secrets, include_env=include_env)
            return json.dumps(redacted, indent=2, ensure_ascii=False)
        return redact_text(transcript, safe_marker, extra_secrets=extra_secrets, include_env=include_env)
    if isinstance(transcript, (Mapping, list, tuple)):
        return redact_value(transcript, safe_marker, extra_secrets=extra_secrets, include_env=include_env)
    raise SecretRedactionError(f"unsupported transcript type {type(transcript).__name__}")


def redact_transcript_file(
    path: Path | str,
    *,
    out_path: Path | str | None = None,
    marker: str = DEFAULT_REDACTION_MARKER,
    extra_secrets: Sequence[str] = (),
    include_env: bool = True,
) -> str:
    """Read, redact, and optionally write a transcript file without following symlinks/junctions."""
    safe_marker = _validate_marker(marker)
    src = Path(path)
    if src.is_symlink() or getattr(src, "is_junction", lambda: False)():
        raise SecretRedactionError(f"refusing symlinked transcript path {src}")
    if not src.is_file():
        raise SecretRedactionError(f"transcript file does not exist or is not a regular file: {src}")
    try:
        raw = src.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError) as exc:
        raise SecretRedactionError(f"cannot read transcript {src}: {exc}") from exc
    redacted = redact_transcript(raw, safe_marker, extra_secrets=extra_secrets, include_env=include_env)
    out_text = redacted if isinstance(redacted, str) else json.dumps(redacted, indent=2, ensure_ascii=False)
    if out_path is not None:
        dst = Path(out_path)
        if dst.is_symlink() or getattr(dst, "is_junction", lambda: False)():
            raise SecretRedactionError(f"refusing symlinked transcript output path {dst}")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(out_text if out_text.endswith("\n") else out_text + "\n")
        except OSError as exc:
            raise SecretRedactionError(f"cannot write redacted transcript {dst}: {exc}") from exc
    return out_text


__all__ = [
    "DEFAULT_REDACTION_MARKER",
    "ENV_SECRET_NAMES",
    "RedactingLogFilter",
    "SecretRedactionError",
    "TOKEN_PATTERNS",
    "env_secrets",
    "install_log_redaction",
    "redact_jsonl_line",
    "redact_log_record",
    "redact_log_text",
    "redact_text",
    "redact_transcript",
    "redact_transcript_file",
    "redact_value",
    "scan_tokens",
    "uninstall_log_redaction",
]
