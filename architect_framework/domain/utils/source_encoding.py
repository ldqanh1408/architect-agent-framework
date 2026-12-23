"""Source text decoding, BOM handling, binary/encoding classification, and line-ending normalization (SPEC_03 S03.0)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

REASON_BINARY = "binary"
REASON_ENCODING = "encoding"
SKIP_REASON_ENCODING = "encoding not supported; save it as UTF-8"
UNREAD_ENCODING_REASONS: frozenset[str] = frozenset({REASON_ENCODING, SKIP_REASON_ENCODING, "could not be read"})

_UTF8_BOM = b"\xef\xbb\xbf"
_UTF16_LE_BOM = b"\xff\xfe"
_UTF16_BE_BOM = b"\xfe\xff"
_UTF32_LE_BOM = b"\xff\xfe\x00\x00"
_UTF32_BE_BOM = b"\x00\x00\xfe\xff"


@dataclass(frozen=True, slots=True)
class DecodedSource:
    """Result of strict source decoding without guessing encodings (SPEC_03 S03.0)."""

    text: str | None
    encoding: str | None
    reason: str | None
    raw_sha256: str
    size_bytes: int

    @property
    def ok(self) -> bool:
        """True when raw bytes decoded cleanly under a supported encoding."""
        return self.text is not None and self.reason is None


def normalize_line_endings(text: str) -> str:
    """Normalise CRLF and CR line endings to LF for units and line anchors (SPEC_03 S03.0)."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def split_normalized_lines(text: str) -> list[str]:
    """Split text on normalised LF line boundaries without splitting on other Unicode separators."""
    normalized = normalize_line_endings(text)
    if not normalized:
        return []
    lines = normalized.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def skip_reason_for(reason: str | None) -> str:
    """Map a decode failure code to the plain user-facing inventory/RUN-REPORT reason (S03.0, S18.4)."""
    if reason == REASON_BINARY:
        return REASON_BINARY
    return SKIP_REASON_ENCODING


def decode_source_bytes(raw: bytes) -> DecodedSource:
    """Decode raw source bytes as UTF-8, UTF-8 BOM, or UTF-16 LE/BE BOM; fail closed on binary or other encodings.

    Ordering (SPEC_03 S03.0):
    1. UTF-32 BOM (contains NUL bytes and is unsupported) -> ``binary``.
    2. UTF-8 BOM -> reject NUL as ``binary``, decode UTF-8 strictly else ``encoding``.
    3. UTF-16 LE/BE BOM (checked BEFORE raw NUL detection) -> decode strictly else ``encoding``;
       decoded NUL codepoint -> ``binary``.
    4. No BOM -> raw NUL byte -> ``binary``; decode UTF-8 strictly else ``encoding``.
    ``raw_sha256`` always hashes the original raw bytes; decoded text has CR/CRLF normalised to LF.
    """
    raw_sha256 = hashlib.sha256(raw).hexdigest()
    size_bytes = len(raw)

    if raw.startswith((_UTF32_LE_BOM, _UTF32_BE_BOM)):
        return DecodedSource(None, None, REASON_BINARY, raw_sha256, size_bytes)

    if raw.startswith(_UTF8_BOM):
        if b"\x00" in raw:
            return DecodedSource(None, None, REASON_BINARY, raw_sha256, size_bytes)
        try:
            text = raw[len(_UTF8_BOM) :].decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return DecodedSource(None, None, REASON_ENCODING, raw_sha256, size_bytes)
        return DecodedSource(normalize_line_endings(text), "utf-8-sig", None, raw_sha256, size_bytes)

    if raw.startswith(_UTF16_LE_BOM):
        try:
            text = raw[len(_UTF16_LE_BOM) :].decode("utf-16-le", errors="strict")
        except UnicodeDecodeError:
            return DecodedSource(None, None, REASON_ENCODING, raw_sha256, size_bytes)
        if "\x00" in text:
            return DecodedSource(None, None, REASON_BINARY, raw_sha256, size_bytes)
        return DecodedSource(normalize_line_endings(text), "utf-16-le", None, raw_sha256, size_bytes)

    if raw.startswith(_UTF16_BE_BOM):
        try:
            text = raw[len(_UTF16_BE_BOM) :].decode("utf-16-be", errors="strict")
        except UnicodeDecodeError:
            return DecodedSource(None, None, REASON_ENCODING, raw_sha256, size_bytes)
        if "\x00" in text:
            return DecodedSource(None, None, REASON_BINARY, raw_sha256, size_bytes)
        return DecodedSource(normalize_line_endings(text), "utf-16-be", None, raw_sha256, size_bytes)

    if b"\x00" in raw:
        return DecodedSource(None, None, REASON_BINARY, raw_sha256, size_bytes)
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return DecodedSource(None, None, REASON_ENCODING, raw_sha256, size_bytes)
    return DecodedSource(normalize_line_endings(text), "utf-8", None, raw_sha256, size_bytes)


def read_source_file(path: Path) -> DecodedSource:
    """Read raw bytes from ``path`` and decode with :func:`decode_source_bytes`."""
    return decode_source_bytes(path.read_bytes())


__all__ = [
    "DecodedSource",
    "REASON_BINARY",
    "REASON_ENCODING",
    "SKIP_REASON_ENCODING",
    "UNREAD_ENCODING_REASONS",
    "decode_source_bytes",
    "normalize_line_endings",
    "read_source_file",
    "skip_reason_for",
    "split_normalized_lines",
]
