"""Tests for Markdown pipe table structural parsing and anchoring (SPEC_03 S03.1 step 2a, P08-10)."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.stages.stage1_anchors import (
    anchor_rehashes,
    anchored_clauses,
    row_candidate_line,
    structural_clauses,
    table_exclusions,
)
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService, SuPartitioner
from architect_framework.application.stages.stage1_ledger import merge_canonical_ledger
from architect_framework.application.stages.stage1_parsers import default_registry
from architect_framework.application.stages.stage1_parsers_md import MarkdownParser
from tests.e2e.projects import materialize

ROOT = Path(__file__).resolve().parents[1]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_md(file: str, text: str, line_offset: int = 0) -> list[Any]:
    parser = default_registry().for_path(file)
    assert isinstance(parser, MarkdownParser)
    return parser.parse(file, text, line_offset=line_offset)


def test_pipe_table_header_delimiter_rows_and_exact_anchors() -> None:
    doc = (
        "# Clinic\n"
        "\n"
        "## Booking Flows\n"
        "\n"
        "| ID | Actor | Action |\n"
        "| :--- | :---: | ---: |\n"
        "| UC-1 | Patient | Book appointment |\n"
        "| UC-2 | Staff | Cancel appointment |\n"
        "\n"
        "Trailing prose.\n"
    )
    items = _parse_md("docs/flows.md", doc)
    tables = [i for i in items if i.kind == "table"]
    rows = [i for i in items if i.kind == "table_row"]
    assert len(tables) == 1
    assert len(rows) == 2

    table = tables[0]
    assert table.file == "docs/flows.md"
    assert (table.line_start, table.line_end) == (5, 8)
    assert table.columns == ("ID", "Actor", "Action")
    assert table.heading_path == ("Clinic", "Booking Flows")
    assert table.anchor == "docs/flows.md#L5"
    assert table.table_class == "other"
    assert table.undecided_reason
    assert table.tokens == ()

    lines = doc.split("\n")
    assert table.sha256 == _sha("\n".join(lines[4:8]))

    r0, r1 = rows
    assert (r0.file, r0.line, r0.line_start, r0.line_end) == ("docs/flows.md", 7, 7, 7)
    assert r0.anchor == "docs/flows.md#L7"
    assert r0.table_anchor == table.anchor
    assert r0.table_class == "other"
    assert r0.undecided_reason
    assert r0.tokens == ()
    assert r0.heading_path == ("Clinic", "Booking Flows")
    assert r0.columns == ("ID", "Actor", "Action")
    assert r0.cells == {"ID": "UC-1", "Actor": "Patient", "Action": "Book appointment"}
    assert r0.row_index == 0
    assert r0.sha256 == _sha(lines[6])

    assert (r1.line, r1.anchor, r1.row_index) == (8, "docs/flows.md#L8", 1)
    assert r1.cells == {"ID": "UC-2", "Actor": "Staff", "Action": "Cancel appointment"}
    assert r1.sha256 == _sha(lines[7])

    row_dict = r0.to_dict()
    assert row_dict["anchor"] == "docs/flows.md#L7"
    assert row_dict["heading_path"] == ["Clinic", "Booking Flows"]
    assert row_dict["columns"] == ["ID", "Actor", "Action"]
    assert row_dict["cells"] == {"ID": "UC-1", "Actor": "Patient", "Action": "Book appointment"}
    assert row_dict["row_index"] == 0

    shifted = _parse_md("docs/flows.md", doc, line_offset=10)
    shifted_rows = [i for i in shifted if i.kind == "table_row"]
    assert (shifted_rows[0].line, shifted_rows[0].anchor) == (17, "docs/flows.md#L17")


def test_pipe_table_without_outer_pipes_header_only_and_adjacent_prose() -> None:
    doc = (
        "Lead prose.\n"
        "ColA | ColB\n"
        "--- | ---\n"
        "v1 | v2\n"
        "Tail prose.\n"
        "\n"
        "| H1 | H2 |\n"
        "| --- | --- |\n"
    )
    items = _parse_md("docs/edge.md", doc)
    tables = [i for i in items if i.kind == "table"]
    rows = [i for i in items if i.kind == "table_row"]
    prose = [i for i in items if i.kind == "prose"]
    assert len(tables) == 2
    assert (tables[0].line_start, tables[0].line_end, tables[0].columns) == (2, 4, ("ColA", "ColB"))
    assert (tables[1].line_start, tables[1].line_end, tables[1].columns) == (7, 8, ("H1", "H2"))
    assert len(rows) == 1
    assert rows[0].cells == {"ColA": "v1", "ColB": "v2"}
    assert [(p.line_start, p.line_end) for p in prose] == [(1, 1), (5, 5)]


def test_escaped_pipes_and_inline_code_do_not_split_cells() -> None:
    doc = (
        "# Syntax\n"
        "\n"
        "Inline pipe `alpha|beta` in prose is not a table.\n"
        "\n"
        "| Rule | Pattern | Note |\n"
        "| --- | --- | --- |\n"
        "| R-1 | a \\| b | `x|y` and ``m|n`` |\n"
    )
    items = _parse_md("docs/syntax.md", doc)
    tables = [i for i in items if i.kind == "table"]
    rows = [i for i in items if i.kind == "table_row"]
    assert len(tables) == 1
    assert len(rows) == 1
    assert rows[0].columns == ("Rule", "Pattern", "Note")
    assert rows[0].cells == {
        "Rule": "R-1",
        "Pattern": "a | b",
        "Note": "`x|y` and ``m|n``",
    }


def test_tables_inside_fenced_code_are_ignored() -> None:
    doc = (
        "# Fences\n"
        "\n"
        "```\n"
        "| Fake | Col |\n"
        "| --- | --- |\n"
        "| 1 | 2 |\n"
        "```\n"
        "\n"
        "```markdown\n"
        "| Nested | Md |\n"
        "| --- | --- |\n"
        "| a | b |\n"
        "```\n"
        "\n"
        "```md\n"
        "| ShortTag | Md |\n"
        "| --- | --- |\n"
        "| c | d |\n"
        "```\n"
        "\n"
        "~~~\n"
        "| Tilde | Fence |\n"
        "| --- | --- |\n"
        "| x | y |\n"
        "~~~\n"
        "\n"
        "| Real | Value |\n"
        "| --- | --- |\n"
        "| ok | yes |\n"
    )
    items = _parse_md("docs/fences.md", doc)
    tables = [i for i in items if i.kind == "table"]
    rows = [i for i in items if i.kind == "table_row"]
    assert len(tables) == 1
    assert len(rows) == 1
    assert rows[0].line == 29
    assert rows[0].cells == {"Real": "ok", "Value": "yes"}


def test_ragged_rows_kept_padded_or_truncated_with_err_table_shape() -> None:
    doc = (
        "| A | B | C |\n"
        "| --- | --- | --- |\n"
        "| short |\n"
        "| exact | mid | end |\n"
        "| one | two | three | extra1 | extra2 |\n"
    )
    items = _parse_md("docs/ragged.md", doc)
    tables = [i for i in items if i.kind == "table"]
    rows = [i for i in items if i.kind == "table_row"]
    assert len(tables) == 1
    assert len(rows) == 3
    assert "ERR-TABLE-SHAPE" in tables[0].warnings

    assert rows[0].cells == {"A": "short", "B": "", "C": ""}
    assert "ERR-TABLE-SHAPE" in rows[0].warnings
    assert rows[1].cells == {"A": "exact", "B": "mid", "C": "end"}
    assert rows[1].warnings == ()
    assert rows[2].cells == {"A": "one", "B": "two", "C": "three"}
    assert "ERR-TABLE-SHAPE" in rows[2].warnings

    catalog = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]
    assert "ERR-TABLE-SHAPE" in catalog
    assert catalog["ERR-TABLE-SHAPE"]["severity"] == "warning"


def test_stage1_anchors_candidate_lines_clauses_and_out_of_scope_exclusions(tmp_path: Path) -> None:
    md_text = (
        "# Specification\n"
        "\n"
        "## Mixed\n"
        "\n"
        "| Code | Statement |\n"
        "| --- | --- |\n"
        "| M-1 | System SHALL validate slot |\n"
        "| M-2 | Informative note only |\n"
        "\n"
        "## Journeys\n"
        "\n"
        "| ID | Actor | Goal |\n"
        "| --- | --- | --- |\n"
        "| UC-1 | Patient | Book appointment |\n"
        "| UC-2 | Staff | Confirm booking |\n"
        "\n"
        "## Constraints\n"
        "\n"
        "| Ref | Rule |\n"
        "| --- | --- |\n"
        "| RQ-1 | Zero double bookings |\n"
        "\n"
        "## Excluded\n"
        "\n"
        "| Item | Note |\n"
        "| --- | --- |\n"
        "| Billing | Payments SHALL remain out of scope |\n"
    )
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "spec.md").write_text(md_text, encoding="utf-8")

    units = SuPartitioner(tmp_path).partition_document("docs/spec.md", md_text, "tier1_authority")
    table_items = [it for u in units for it in u.structure if it["kind"] == "table"]
    assert len(table_items) == 4
    table_classes = {
        table_items[1]["anchor"]: "use_case",
        table_items[2]["anchor"]: "requirement",
        table_items[3]["anchor"]: "out_of_scope",
    }

    rows = [it for u in units for it in u.structure if it["kind"] == "table_row"]
    assert row_candidate_line(rows[0]) == "M-1 | System SHALL validate slot"

    unanchored: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    clauses, next_counter = anchored_clauses(
        tmp_path, "clinic", units, 1, unanchored, table_classes=table_classes, exclusions=exclusions
    )
    assert unanchored == []
    assert next_counter == 5

    summaries = [c["summary"] for c in clauses]
    assert summaries == [
        "M-1 | System SHALL validate slot",
        "UC-1 | Patient | Book appointment",
        "UC-2 | Staff | Confirm booking",
        "RQ-1 | Zero double bookings",
    ]
    expected_lines = [7, 14, 15, 21]
    for clause, line_no in zip(clauses, expected_lines):
        assert len(clause["anchors"]) == 1
        anchor = clause["anchors"][0]
        assert anchor["file"] == "docs/spec.md"
        assert (anchor["line_start"], anchor["line_end"]) == (line_no, line_no)
        assert anchor_rehashes(tmp_path, anchor)

    assert len(exclusions) == 1
    assert exclusions[0]["anchor_ref"] == "docs/spec.md#L27"
    assert exclusions[0]["candidate"] == "Billing | Payments SHALL remain out of scope"
    assert anchor_rehashes(tmp_path, exclusions[0]["anchors"][0])
    assert table_exclusions(tmp_path, "clinic", units, table_classes=table_classes) == exclusions

    structural, _ = structural_clauses(tmp_path, "clinic", units, next_counter, unanchored)
    assert [s for s in structural if s["fact_kind"] in ("table", "table_row")] == []

    # Verify Stage 1 harvest audit passes even with escaped pipes and ragged rows in Markdown tables
    special_md = (
        "# Clinic\n\n"
        "| Rule | Pattern |\n"
        "| --- | --- |\n"
        "| R-1 | System SHALL match a \\| b |\n"
        "| R-2 |\n"
    )
    (docs_dir / "special.md").write_text(special_md, encoding="utf-8")
    inventory = [{"path": "docs/special.md", "rel_path": "docs/special.md", "tier_role": "tier1_authority", "disposition": "included"}]
    svc = Stage1HarvestService(tmp_path)
    res = svc.execute_harvest(["clinic"], run_id="run-special", source_inventory=inventory, self_audit=False)
    assert res["status"] == "HARVESTED"
    assert svc.audit_harvest()["status"] == "PASS"

    # Verify merge_canonical_ledger collects exclusions when a table_row carries out_of_scope class
    oos_units = SuPartitioner(tmp_path).partition_document("docs/spec.md", md_text, "tier1_authority")
    for u in oos_units:
        for it in u.structure:
            if it.get("anchor") == table_items[3]["anchor"] or it.get("table_anchor") == table_items[3]["anchor"]:
                it["table_class"] = "out_of_scope"
    ledger = merge_canonical_ledger(tmp_path, tmp_path / ".aaf" / "ledger-oos.json", ["billing"], oos_units, [])
    assert len(ledger["exclusions"]) == 1
    assert ledger["exclusions"][0]["anchor_ref"] == "docs/spec.md#L27"
    assert not any("Payments SHALL remain out of scope" in c["summary"] for c in ledger["normative_clauses"])


def test_documents_only_brief_harvest_yields_clause_per_row_with_row_anchor(tmp_path: Path) -> None:
    root = materialize("documents_only_brief", tmp_path)
    inventory = [
        {"path": "docs/brief.md", "rel_path": "docs/brief.md", "tier_role": "tier1_authority", "disposition": "included"},
        {"path": "docs/glossary.md", "rel_path": "docs/glossary.md", "tier_role": "tier1_authority", "disposition": "included"},
        {
            "path": "docs/requirements.md",
            "rel_path": "docs/requirements.md",
            "tier_role": "tier1_authority",
            "disposition": "included",
        },
    ]
    service = Stage1HarvestService(root)
    result = service.execute_harvest(
        candidate_contexts=["appointments", "reminders"],
        run_id="run-brief-tables",
        source_inventory=inventory,
        self_audit=False,
    )
    assert result["status"] == "HARVESTED"
    assert result["coverage_status"] == "PASS"
    assert service.audit_harvest()["status"] == "PASS"

    units = json.loads((root / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
    table_rows = [it for u in units for it in u["structure"] if it["kind"] == "table_row"]
    assert len(table_rows) == 4

    ledger = json.loads((root / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
    assert ledger["tables"] == []

    clauses = ledger["normative_clauses"]
    for row in table_rows:
        matching = [
            c
            for c in clauses
            if any(
                a["file"] == row["file"] and a["line_start"] == row["line"] and a["line_end"] == row["line"]
                for a in c["anchors"]
            )
        ]
        assert matching, f"missing clause for row anchor {row['anchor']}"
        for c in matching:
            assert anchor_rehashes(root, c["anchors"][0])


def test_no_column_name_cue_list_in_python_parsers_or_anchors() -> None:
    cue_table_doc = (
        "| Use Case | Actor | Goal |\n"
        "| --- | --- | --- |\n"
        "| UC-1 | Patient | Book |\n\n"
        "| Entity | Field | Type |\n"
        "| --- | --- | --- |\n"
        "| Order | id | int |\n\n"
        "| Method | Path | Auth |\n"
        "| --- | --- | --- |\n"
        "| GET | /orders | jwt |\n"
    )
    items = _parse_md("docs/cues.md", cue_table_doc)
    tables = [i for i in items if i.kind == "table"]
    assert len(tables) == 3
    assert all(t.table_class == "other" and t.undecided_reason and t.tokens == () for t in tables)

    forbidden_cues = {"use case", "actor", "entity", "field", "method", "path", "goal", "outcome", "status"}
    stages_dir = ROOT / "architect_framework" / "application" / "stages"
    for filename in ("stage1_parsers_md.py", "stage1_anchors.py"):
        tree = ast.parse((stages_dir / filename).read_text(encoding="utf-8"), filename=filename)
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
                nodes = [*node.keys, *node.values] if isinstance(node, ast.Dict) else node.elts
                str_elts = {
                    el.value.strip().lower()
                    for el in nodes
                    if isinstance(el, ast.Constant) and isinstance(el.value, str)
                }
                overlap = str_elts & forbidden_cues
                assert overlap == set(), f"{filename} defines cue-like literal collection {overlap}"
