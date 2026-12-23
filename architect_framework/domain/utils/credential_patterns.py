"""Credential patterns shared by the secret scanner (infrastructure) and the Console's read redaction.

One definition, so what the scanner refuses to commit is exactly what the Console refuses to echo.
Pure standard library only (domain-pure).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any

FORBIDDEN_NAME_PATTERNS: Sequence[re.Pattern[str]] = (
    re.compile(r"^\.env(?:\.(?!example$|.*\.example$).*)?$", re.IGNORECASE),
    re.compile(r"^.*_rsa$", re.IGNORECASE),
    re.compile(r"^id_(?:rsa|dsa|ecdsa|ed25519|xmss)(?!.*\.pub$)(?:[_.-].*)?$", re.IGNORECASE),
    re.compile(r"^id_[^.]+$", re.IGNORECASE),
    re.compile(r"^id_.*\.(?:pem|key|priv|ppk|p12|pfx|secret|sk|bak|old|tmp)$", re.IGNORECASE),
    re.compile(r"^.*\.(?:pem|key|p12|pfx|secret)$", re.IGNORECASE),
    re.compile(r"^.*credentials.*$", re.IGNORECASE),
    re.compile(r"^.*token[_-]?store.*$", re.IGNORECASE),
    re.compile(r"^.*tokenstore.*$", re.IGNORECASE),
    re.compile(
        r"^\.?tokens?(?:\.(?:json|ya?ml|toml|ini|cfg|conf|txt|db|sqlite|dat|bin|secret))?$",
        re.IGNORECASE,
    ),
    re.compile(r"^.*\.(?:token|tokens)$", re.IGNORECASE),
    re.compile(
        r"^(?:.*[_-])?(?:oauth|auth|access|refresh|api|bearer|session)[_-]?tokens?"
        r"(?:\.(?:json|ya?ml|toml|ini|cfg|conf|txt|db|sqlite|dat|bin))?$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:[._]netrc|\.npmrc|\.pypirc|\.git-credentials|\.dockercfg)$", re.IGNORECASE),
    re.compile(r"^secrets\.json$", re.IGNORECASE),  # the decision key store (S04.3): classified by name, never opened
)

_FORBIDDEN_DIR_PATTERNS: Sequence[re.Pattern[str]] = (
    re.compile(r"^.*token[_-]?store.*$", re.IGNORECASE),
    re.compile(r"^.*tokenstore.*$", re.IGNORECASE),
    re.compile(r"^\.tokens?$", re.IGNORECASE),
)
_UNEXPANDED_ENV_PLACEHOLDER = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")


def clean_env_secret(value: Any) -> str:
    """Return stripped secret string, treating unexpanded host ``${VAR}`` placeholders as empty."""
    stripped = str(value or "").strip()
    if _UNEXPANDED_ENV_PLACEHOLDER.match(stripped):
        return ""
    return stripped

FORBIDDEN_CONTENT_PATTERNS: Sequence[tuple[str, re.Pattern[str]]] = (
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z0-9_-]+ )?PRIVATE KEY-----")),
    ("populated_api_key", re.compile(r"\b[A-Z][A-Z0-9_]*_API_KEY\s*=\s*(?:\\?['\"])?[a-zA-Z0-9_\-]{20,}")),
    (
        "generic_secret_token",
        re.compile(
            r"(?:api[_-]?key|secret|password|token)\s*=\s*(?:\\?['\"])[a-zA-Z0-9_\-]{32,}(?:\\?['\"])",
            re.IGNORECASE,
        ),
    ),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("openai_api_key", re.compile(r"\bsk-proj-[A-Za-z0-9_-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("stripe_live_key", re.compile(r"\bsk_live_[A-Za-z0-9]{24,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)

PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN (?:[A-Z0-9_-]+ )?PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z0-9_-]+ )?PRIVATE KEY-----|\Z)"
)


def is_secret_path(path: object) -> bool:
    """Return True if ``path`` has a secret-like filename or token-store path (checked by name only, never opened)."""
    raw = str(path).replace("\\", "/")
    posix = PurePosixPath(raw)
    name = posix.name
    if not name:
        return False
    if any(pattern.match(name) for pattern in FORBIDDEN_NAME_PATTERNS):
        return True
    return any(pattern.match(part) for part in posix.parts[:-1] for pattern in _FORBIDDEN_DIR_PATTERNS)


def redact_credentials(text: str, marker: str) -> str:
    """``text`` with every credential match replaced by ``marker`` (a private key block is replaced whole)."""
    text = PRIVATE_KEY_BLOCK.sub(marker, text)
    for _, pattern in FORBIDDEN_CONTENT_PATTERNS:
        text = pattern.sub(marker, text)
    return text


def redact_value(value: Any, marker: str = "[credential removed by the secret scanner]") -> Any:
    """Recursively redact credential patterns across strings, mappings, lists, tuples, and sets."""
    if isinstance(value, str):
        return redact_credentials(value, marker)
    if isinstance(value, list):
        return [redact_value(item, marker) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item, marker) for item in value)
    if isinstance(value, set):
        return {redact_value(item, marker) for item in value}
    if isinstance(value, Mapping):
        return {
            (redact_credentials(k, marker) if isinstance(k, str) else k): redact_value(v, marker)
            for k, v in value.items()
        }
    return value
