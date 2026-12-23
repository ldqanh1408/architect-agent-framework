"""Two small rules shared by every layer that touches the control folder or a decision endpoint (SPEC_04 S04.3)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit


def ensure_aaf_dir(path: Path | str) -> Path:
    """Create a control folder (``.aaf``) and, when it is new, a ``.gitignore`` of ``*`` so nothing in it can be committed by accident.

    A key file may live in a workspace folder (SPEC_04 S04.3), so every place that creates the folder goes through here.
    """
    folder = Path(path)
    new = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if new and not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return folder


def base_url_problem(url: str) -> str:
    """Why ``url`` cannot be a decision endpoint, or "": https only, http only for a model on this machine."""
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        return "malformed decision URL"
    if parts.username is not None or parts.password is not None or "?" in url or "#" in url:
        return "userinfo, query and fragment are forbidden in a decision URL"
    if not parts.netloc or parts.scheme not in ("http", "https"):
        return "decision URL is not an http(s) URL with a host"
    if parts.scheme == "http" and (parts.hostname or "") not in ("localhost", "127.0.0.1", "::1"):
        return "decision URL is http: only https, or http on localhost, may carry a decision"
    return ""


__all__ = ["base_url_problem", "ensure_aaf_dir"]
