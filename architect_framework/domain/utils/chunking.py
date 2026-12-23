"""Chunking and bounded span extraction utilities."""

from __future__ import annotations


def extract_span(text: str, start: int, end: int) -> str:
    """Extracts bounded span without arbitrary token slicing."""
    return text[start:end]


__all__ = ["extract_span"]
