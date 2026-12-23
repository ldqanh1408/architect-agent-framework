"""Loader for the labelled benchmark corpus (task M2-01). Labels live in ``tests/fixtures/corpus/labels.yml``."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_ROOT = REPO_ROOT / "tests" / "fixtures" / "corpus"
LABELS = CORPUS_ROOT / "labels.yml"
FRAMES = REPO_ROOT / "exported_skills" / "domains"


@dataclass(frozen=True)
class CorpusProject:
    id: str
    kind: str
    goal: str
    decision: str
    skills: tuple[str, ...]
    contexts: tuple[str, ...]
    source: Path
    raw: dict[str, Any]

    @property
    def primary(self) -> str | None:
        return self.skills[0] if self.skills else None


def load_labels() -> dict[str, Any]:
    return yaml.safe_load(LABELS.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def load_corpus() -> list[CorpusProject]:
    projects = []
    for entry in load_labels()["projects"]:
        source = (
            REPO_ROOT / entry["fixture_ref"] if "fixture_ref" in entry else CORPUS_ROOT / "projects" / entry["path"]
        )
        projects.append(
            CorpusProject(
                id=entry["id"],
                kind=entry["kind"],
                goal=entry["goal"],
                decision=entry["decision"],
                skills=tuple(item["skill"] for item in entry.get("skills") or []),
                contexts=tuple(item["name"] for item in entry.get("contexts") or []),
                source=source,
                raw=entry,
            )
        )
    return projects


def materialize(project: CorpusProject, destination: Path) -> Path:
    """Copy one corpus project into a fresh directory (it starts with no ``.aaf``) and return its root."""
    root = Path(destination) / project.id
    shutil.copytree(project.source, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return root


def frame_names() -> set[str]:
    return {p.name for p in FRAMES.glob("*/*") if (p / "skill-contract.yml").is_file()}


def scripted_contexts(project: CorpusProject) -> str:
    """The `contexts` answer a person who knows the project would give: the labelled context names."""
    return ", ".join(project.contexts) or "none"
