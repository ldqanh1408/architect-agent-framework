"""Run and job trace correlation, catalog error normalization, and log redaction (SPEC_12 S12.1 #13, SPEC_02 S02.1)."""

from __future__ import annotations

import logging
import re
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.domain.utils.credential_patterns import redact_credentials

REDACTION_MARKER = "[credential removed by the secret scanner]"
DEFAULT_ERROR_CODE = "ERR-STAGE-PRECONDITION-FAILED"
_CODE_PATTERN = re.compile(r"\bERR-[A-Z0-9]+(?:-[A-Z0-9]+)+\b")
_POLICY_TO_CODE: dict[str, str] = {
    "POL-HOOK-UNJUDGEABLE": "ERR-HOOK-INPUT-INVALID",
    "POL-RUN-STOPPED": "ERR-RUN-STOPPED",
    "POL-LEADER-NO-JOB": "ERR-UNAUTHORIZED-WRITE",
    "POL-JOB-SCOPE": "ERR-UNAUTHORIZED-WRITE",
    "POL-RUN-GUARD": "ERR-UNAUTHORIZED-WRITE",
}
_CATALOG_CACHE: frozenset[str] | None = None


def new_trace_id() -> str:
    """Return a fresh 128-bit trace identifier ``tr-<32 hex>`` (SPEC_12 S12.1 #13)."""
    return f"tr-{secrets.token_hex(16)}"


def redact_log_text(text: str) -> str:
    """Redact credentials from diagnostic and log text via bound scanner port or domain patterns."""
    try:
        return app_ports.get_scanner().redact_text(text, REDACTION_MARKER)
    except RuntimeError:
        return redact_credentials(text, REDACTION_MARKER)


def redact_value(value: Any) -> Any:
    """Recursively redact credentials in strings, mappings, and sequences."""
    if isinstance(value, str):
        return redact_log_text(value)
    if isinstance(value, Mapping):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    return value


def catalog_error_codes() -> frozenset[str]:
    """Return the canonical error codes declared in ``contracts/error-catalog.yml``."""
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        from architect_framework.application import ports as app_ports

        catalog_path = Path(__file__).resolve().parents[2] / "contracts" / "error-catalog.yml"
        data = app_ports.get_yaml_parser().safe_load(catalog_path.read_text(encoding="utf-8")) or {}
        errors = data.get("errors") if isinstance(data, Mapping) else {}
        _CATALOG_CACHE = frozenset(str(code) for code in (errors or {}))
    return _CATALOG_CACHE


def is_catalog_error_code(code: Any) -> bool:
    """Return True when ``code`` is a string declared in ``contracts/error-catalog.yml``."""
    return isinstance(code, str) and code in catalog_error_codes()


def resolve_catalog_code(code: Any, *, default: str = DEFAULT_ERROR_CODE) -> str:
    """Return ``code`` when it exists in the error catalog, otherwise ``default``."""
    if is_catalog_error_code(code):
        return str(code)
    if is_catalog_error_code(default):
        return default
    return DEFAULT_ERROR_CODE


def extract_catalog_code(text: str | None, *, policy_id: str | None = None, default: str = DEFAULT_ERROR_CODE) -> str:
    """Extract a catalog error code from ``text`` or map a hook ``policy_id`` to its catalog code."""
    if text:
        for match in _CODE_PATTERN.findall(text):
            if is_catalog_error_code(match):
                return match
    if policy_id and policy_id in _POLICY_TO_CODE:
        return _POLICY_TO_CODE[policy_id]
    return resolve_catalog_code(None, default=default)


def stage_event_code(output: Mapping[str, Any], outcome: str) -> str | None:
    """Return a catalog error code for blocked/failed stage outcomes, or ``None`` for non-error outcomes."""
    raw = output.get("code")
    if outcome == "BLOCKED" or output.get("status") in ("BLOCKED", "FAILED", "ERROR"):
        return resolve_catalog_code(raw, default="ERR-STAGE-EVIDENCE-BLOCKED")
    return str(raw) if raw else None


def _redact_record(record: logging.LogRecord) -> None:
    if isinstance(record.msg, str):
        record.msg = redact_log_text(record.msg)
    if isinstance(record.args, tuple):
        record.args = tuple(redact_value(a) for a in record.args)
    elif isinstance(record.args, Mapping):
        record.args = {str(k): redact_value(v) for k, v in record.args.items()}
    if record.exc_text:
        record.exc_text = redact_log_text(record.exc_text)


def _sanitize_record(record: logging.LogRecord) -> None:
    _redact_record(record)
    for attr, default in (("trace_id", ""), ("run_id", ""), ("job_id", ""), ("error_code", None)):
        if not hasattr(record, attr):
            setattr(record, attr, default)


class RedactingLogFilter(logging.Filter):
    """Logging filter redacting credentials and attaching default trace/error attributes."""

    def filter(self, record: logging.LogRecord) -> bool:
        _sanitize_record(record)
        return True


def install_log_redaction(logger_name: str = "architect_framework") -> logging.Logger:
    """Attach ``RedactingLogFilter`` and respect any active ``_aaf_redacting_factory`` (P09-08)."""
    base_factory = logging.getLogRecordFactory()
    if not getattr(base_factory, "_aaf_redacting_factory", False):

        def _redacting_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
            record = base_factory(*args, **kwargs)
            if record.name == "architect_framework" or record.name.startswith("architect_framework."):
                _redact_record(record)
            return record

        _redacting_factory._aaf_redacting_factory = True  # type: ignore[attr-defined]
        logging.setLogRecordFactory(_redacting_factory)
    logger = logging.getLogger(logger_name)
    if not any(isinstance(flt, RedactingLogFilter) for flt in logger.filters):
        logger.addFilter(RedactingLogFilter())
    return logger


def emit_structured_log(
    logger: logging.Logger,
    level: int,
    event: str,
    *,
    run_id: str = "",
    trace_id: str = "",
    job_id: str = "",
    code: str | None = None,
    message: str = "",
    **fields: Any,
) -> dict[str, Any]:
    """Emit a redacted structured log record carrying run/job trace ids and catalog error code."""
    install_log_redaction()
    resolved_code = resolve_catalog_code(code) if code is not None else None
    clean_msg = redact_log_text(message)
    clean_fields = redact_value(fields)
    payload: dict[str, Any] = {
        "event": event,
        "run_id": run_id,
        "trace_id": trace_id,
        "job_id": job_id,
        "code": resolved_code,
        "message": clean_msg,
        **clean_fields,
    }
    logger.log(
        level,
        "%s trace_id=%s run_id=%s job_id=%s code=%s %s",
        event,
        trace_id or "-",
        run_id or "-",
        job_id or "-",
        resolved_code or "-",
        clean_msg,
        extra={
            "trace_id": trace_id,
            "run_id": run_id,
            "job_id": job_id,
            "error_code": resolved_code,
            "structured_event": payload,
        },
    )
    return payload


def build_decision_records(
    verdict: Mapping[str, Any],
    *,
    run_id: str,
    trace_id: str,
    timestamp: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build redacted decision-trace and JEV-telemetry records with ``run_id`` and ``trace_id``."""
    trace = redact_value(
        {
            "schema_version": "aaf-decision-trace/v1",
            "run_id": run_id,
            "trace_id": trace_id,
            "decision_point": verdict.get("decision_point"),
            "subject": verdict.get("subject"),
            "rail": verdict.get("rail"),
            "choice": verdict.get("choice"),
            "verified": bool(verdict.get("verified")),
            "confidence": verdict.get("confidence"),
            "source": "UnifiedJevGateway.evaluate_decision",
            "recorded_at": timestamp,
        }
    )
    telemetry = redact_value(
        {
            "schema_version": "aaf-jev-telemetry/v1",
            "run_id": run_id,
            "trace_id": trace_id,
            "decision_point": verdict.get("decision_point"),
            "rail": verdict.get("rail"),
            "verified": bool(verdict.get("verified")),
            "confidence": verdict.get("confidence"),
            "recorded_at": timestamp,
        }
    )
    return trace, telemetry


install_log_redaction()

__all__ = [
    "DEFAULT_ERROR_CODE",
    "REDACTION_MARKER",
    "RedactingLogFilter",
    "build_decision_records",
    "catalog_error_codes",
    "emit_structured_log",
    "extract_catalog_code",
    "install_log_redaction",
    "is_catalog_error_code",
    "new_trace_id",
    "redact_log_text",
    "redact_value",
    "resolve_catalog_code",
    "stage_event_code",
]
