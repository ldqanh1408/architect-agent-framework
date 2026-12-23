"""Stage 1 source units: the unit, demand, clause and ledger records and the partitioner that cuts sources."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import AbstractSet, Any

from architect_framework.application import ports as app_ports
from architect_framework.application.evidence_vocabulary import evidence_kinds
from architect_framework.application.stages.stage1_parsers import (
    _SYNTAX_BY_FENCE,
    ParserRegistry,
    default_registry,
    make_item,
)
from architect_framework.application.stages.stage1_parsers_md import markdown_blocks
from architect_framework.domain.conditions import EvidenceVocabulary
from architect_framework.domain.utils.source_encoding import normalize_line_endings, split_normalized_lines


@dataclass(frozen=True)
class SourceUnit:
    """Discrete semantic block extracted from a source document."""

    unit_id: str
    source_path: str
    unit_type: str  # heading | table | ddl_code | test_surface | prose_block
    heading: str
    line_start: int
    line_end: int
    content: str
    digest: str
    tier_role: str
    evidence_tokens: list[str]
    disposition: str = "harvested"
    structure: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class HarvestDemand:
    """Architectural demand predicate for a bounded context."""

    demand_id: str
    context_slug: str
    field_path: str
    predicate: str
    status: str = "pending"  # pending | satisfied | unstated

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SuPartitioner:
    """Cuts sources into units and attaches the structure the registered parsers found in them."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        registry: ParserRegistry | None = None,
        evidence_vocabulary: EvidenceVocabulary | AbstractSet[str] | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.registry = registry or default_registry()
        if isinstance(evidence_vocabulary, EvidenceVocabulary):
            self.evidence_vocabulary = evidence_vocabulary
        else:
            declared = evidence_kinds() if evidence_vocabulary is None else frozenset(evidence_vocabulary)
            self.evidence_vocabulary = EvidenceVocabulary(declared=declared)
        self.evidence_tokens = sorted(self.evidence_vocabulary.declared)
        self._suffixes: dict[str, Any] | None = None  # DP-01 fact_vocabulary suffixes, read on the first unparsed file

    def partition_document(self, rel_path: str, content: str, tier_role: str, start_index: int = 1) -> list[SourceUnit]:
        normalized = normalize_line_endings(content)
        lines = split_normalized_lines(normalized)
        parser = self.registry.for_path(rel_path)
        items = parser.parse(rel_path, normalized) if parser else []
        unknown = {token for item in items for token in item.tokens} - self.evidence_vocabulary.declared
        if unknown:
            raise ValueError(f"{rel_path}: undeclared parser evidence: {sorted(unknown)}")
        reason = "" if parser else self._unparsed_reason(rel_path)
        markdown = rel_path.lower().endswith(_MARKDOWN_SUFFIXES)
        blocks = _markdown_blocks(lines) if markdown else _line_chunks(lines, rel_path)
        units: list[SourceUnit] = []
        for unit_type, heading, start, end in blocks:
            text = "\n".join(lines[start - 1 : end]).strip()
            if not text:
                continue
            if parser:
                found = [it for it in items if start <= it.line_start <= end]
            else:
                found = [make_item(rel_path, lines, start, end, "unparsed", rel_path, undecided=reason)]
            tokens = list(dict.fromkeys(t for it in found if not it.undecided_reason for t in it.tokens))
            units.append(
                SourceUnit(
                    unit_id=f"SU-{start_index + len(units):05d}",
                    source_path=rel_path,
                    unit_type=unit_type,
                    heading=heading,
                    line_start=start,
                    line_end=end,
                    content=text,
                    digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    tier_role=tier_role,
                    evidence_tokens=tokens,
                    disposition="harvested",
                    structure=[it.to_dict() for it in found],
                )
            )
        return units

    def _unparsed_reason(self, rel_path: str) -> str:
        """Why no Stage 1 parser read ``rel_path``, naming its DP-01 language when it has one (S25.20)."""
        suffix = Path(rel_path).suffix
        if not suffix:
            return "no Stage 1 parser for files without an extension"
        if self._suffixes is None:
            self._suffixes = self.contracts_repo.load_file("dp/DP-01.yml")["fact_vocabulary"]["suffixes"]
        entry = self._suffixes.get(suffix.lower())
        language = entry.get("language") if isinstance(entry, dict) else None
        if language:
            return f"no Stage 1 parser for `{suffix}` (language {language}) in 1.0.0"
        return f"no Stage 1 parser for `{suffix}`"


_MARKDOWN_SUFFIXES = (".md", ".markdown", ".txt", ".rst")


def _markdown_blocks(lines: list[str]) -> list[tuple[str, str, int, int]]:
    """Blocks as (unit_type, heading, first line, last line): prose up to a heading (levels 1-4), fenced code, front matter."""
    blocks: list[tuple[str, str, int, int]] = []
    heading, start = "root", 1
    for block in markdown_blocks("\n".join(lines)):
        if block.kind == "heading" and block.level <= 4:
            blocks.append(("prose_block", heading, start, block.start - 1))
            heading, start = block.title, block.start
        elif block.kind in ("fence", "front_matter"):
            blocks.append(("prose_block", heading, start, block.start - 1))
            if block.kind == "front_matter":
                unit_type = "front_matter"
            else:
                unit_type = "ddl_code" if _SYNTAX_BY_FENCE.get(block.lang) == "sql" else "code_block"
            blocks.append((unit_type, heading, block.start, block.end))
            start = block.end + 1
    blocks.append(("prose_block", heading, start, len(lines)))
    return [b for b in blocks if b[3] >= b[2]]


def _line_chunks(lines: list[str], rel_path: str, step: int = 60) -> list[tuple[str, str, int, int]]:
    unit_type = "test_surface" if "test" in rel_path.lower() else "ddl_code"
    return [
        (unit_type, Path(rel_path).stem, i + 1, min(len(lines), i + step)) for i in range(0, max(1, len(lines)), step)
    ]


__all__ = ["HarvestDemand", "SourceUnit", "SuPartitioner"]
