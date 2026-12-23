"""Workspace document language configuration and Stage 0 helpers (SPEC_03 S03.0, SPEC_07 S07.3, P06-40).

Stores ``document_language`` in the workspace runtime config (``workspace_config_path``), keeping all other
keys intact. Validates BCP-47-style language tags fail-closed and never touches the user home config.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.decision_rail import workspace_config_path
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.utils.aaf_dir import ensure_aaf_dir

DOCUMENT_LANGUAGE_KEY = "document_language"
DEFAULT_DOCUMENT_LANGUAGE = "en"
DOCUMENT_LANGUAGE_QUESTION_ID = "document_language"
DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID = "document_language_custom"
DOCUMENT_LANGUAGE_CHOICES = frozenset({"en", "vi", "other"})
_TAG_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}$")


def normalize_language_tag(raw: Any) -> str:
    """Validate and normalize a BCP-47 language tag (e.g. ``en``, ``vi``, ``pt-br``); fail closed on bad values."""
    if not isinstance(raw, str):
        raise PipelineError(
            "ERR-CONFIG-VALUE-INVALID",
            f"document-language must be a BCP-47 language tag string, not {type(raw).__name__}",
        )
    cleaned = raw.strip().lower()
    if not cleaned or len(cleaned) > 35 or not _TAG_RE.fullmatch(cleaned):
        raise PipelineError(
            "ERR-CONFIG-VALUE-INVALID",
            f"document-language must be a valid BCP-47 language tag (e.g. 'en', 'vi', 'fr', 'pt-br'), not {raw!r}",
        )
    return cleaned


def _read_workspace_config(path: Path, *, error_code: str) -> dict[str, Any]:
    if path.is_symlink():
        raise PipelineError(error_code, f"Workspace config {path} must not be a symlink")
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError(error_code, f"Workspace config {path} is unreadable JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PipelineError(error_code, f"Workspace config {path} must be a JSON object")
    return data


def read_document_language(workspace: Path | str) -> str | None:
    """Return the configured workspace document language tag, or ``None`` if unset. Fails closed on corrupt config."""
    path = workspace_config_path(Path(workspace).resolve())
    data = _read_workspace_config(path, error_code="ERR-STATE-CORRUPT")
    if DOCUMENT_LANGUAGE_KEY not in data or data[DOCUMENT_LANGUAGE_KEY] is None:
        return None
    return normalize_language_tag(data[DOCUMENT_LANGUAGE_KEY])


def resolve_document_language(workspace: Path | str, *, default: str = DEFAULT_DOCUMENT_LANGUAGE) -> str:
    """Return the configured workspace document language tag, or ``default`` when none is configured."""
    configured = read_document_language(workspace)
    return configured if configured is not None else default


def write_document_language(tag: str, workspace: Path | str) -> Path:
    """Write ``document_language`` to the workspace config atomically, preserving all other keys."""
    chosen = normalize_language_tag(tag)
    path = workspace_config_path(Path(workspace).resolve())
    data = _read_workspace_config(path, error_code="ERR-CONFIG-VALUE-INVALID")
    data[DOCUMENT_LANGUAGE_KEY] = chosen
    ensure_aaf_dir(path.parent)
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def document_language_options() -> list[dict[str, str]]:
    """SELECTION options for the Stage 0 one-time document language request (SPEC_03 S03.0)."""
    return [
        {
            "option_id": "en",
            "key": "en",
            "label": "English",
            "detail": "Write prose in English; template headings and ids stay byte-equal to the template.",
        },
        {
            "option_id": "vi",
            "key": "vi",
            "label": "Tiếng Việt",
            "detail": "Write prose in Vietnamese; template headings and ids stay byte-equal to the template.",
        },
        {
            "option_id": "other",
            "key": "other",
            "label": "Other language",
            "detail": "Enter another BCP-47 language tag (for example: fr, ja, de, pt-br).",
        },
    ]


def document_language_subject(workspace: Path | str) -> str:
    """Stable subject digest for the per-workspace document language question."""
    payload = [DOCUMENT_LANGUAGE_QUESTION_ID, str(Path(workspace).resolve())]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def document_language_question_spec(custom: bool = False) -> tuple[str, str, str, list[dict[str, str]] | None, list[str], int]:
    """Return ``Question`` constructor fields for the Stage 0 document language selection or custom tag prompt."""
    if custom:
        return (
            DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID,
            "document_language_custom",
            "Enter the BCP-47 language tag for the architecture documents (for example: fr, ja, de, pt-br).",
            None,
            ["selected 'other' for workspace document language"],
            1,
        )
    return (
        DOCUMENT_LANGUAGE_QUESTION_ID,
        "document_language",
        "Which language should the architecture documents be written in?",
        document_language_options(),
        ["no document_language is configured for this workspace"],
        1,
    )


def apply_document_language_answer(workspace: Path | str, answer: str, *, custom: bool = False) -> tuple[str | None, list[str]]:
    """Validate and apply a Stage 0 document language answer; returns ``(value, reasons)``."""
    if custom:
        try:
            tag = normalize_language_tag(answer)
        except PipelineError as exc:
            return None, [str(exc)]
        write_document_language(tag, workspace)
        return tag, []
    choice = str(answer or "").strip().lower()
    if choice not in DOCUMENT_LANGUAGE_CHOICES:
        return None, ["choose 'en', 'vi', or 'other' for document language"]
    if choice != "other":
        write_document_language(choice, workspace)
    return choice, []


def append_pending_language(clar: Any, wanted: list[Any], question_cls: Any, *, skill: Any) -> str:
    """Append the one-time document language question (or custom tag follow-up) after DP-01 when unset (S03.0)."""
    lang_subj = document_language_subject(clar.workspace_root)
    if skill is None and read_document_language(clar.workspace_root) is None:
        live = clar._live_answers(DOCUMENT_LANGUAGE_QUESTION_ID)
        is_custom = bool(live and live[-1].get("value") == "other")
        wanted.append(question_cls(*document_language_question_spec(custom=is_custom)))
    return lang_subj


def record_language_answer(clar: Any, answer: str, *, custom: bool = False) -> tuple[str | None, list[str]]:
    """Validate, persist to workspace config when resolved, and append to the Stage 0 clarification log."""
    value, reasons = apply_document_language_answer(clar.workspace_root, answer, custom=custom)
    if value is not None:
        qid = DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID if custom else DOCUMENT_LANGUAGE_QUESTION_ID
        clar.record_answer(qid, value, document_language_subject(clar.workspace_root), value=value)
    return value, reasons


def subject_for_question(
    q: Any,
    *,
    contexts_subject: str,
    depth_subject: str,
    lang_subject: str,
    unknown_subjects: Mapping[str, str],
    skill_subject: str,
) -> str:
    """Resolve the clarification-log subject hash for any Stage 0 question kind."""
    if q.kind in ("document_language", "document_language_custom"):
        return lang_subject
    if q.kind == "contexts":
        return contexts_subject
    if q.kind == "depth":
        return depth_subject
    return unknown_subjects.get(q.id, skill_subject)


__all__ = [
    "DEFAULT_DOCUMENT_LANGUAGE",
    "DOCUMENT_LANGUAGE_CHOICES",
    "DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID",
    "DOCUMENT_LANGUAGE_KEY",
    "DOCUMENT_LANGUAGE_QUESTION_ID",
    "append_pending_language",
    "apply_document_language_answer",
    "document_language_options",
    "document_language_question_spec",
    "document_language_subject",
    "normalize_language_tag",
    "read_document_language",
    "record_language_answer",
    "resolve_document_language",
    "subject_for_question",
    "write_document_language",
]
