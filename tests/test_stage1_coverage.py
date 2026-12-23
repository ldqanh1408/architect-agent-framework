"""Stage 1 coverage: which absences count as established (task K1)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage1_coverage import calculate_coverage
from architect_framework.application.stages.stage1_parsers import default_registry
from architect_framework.application.stages.stage1_units import HarvestDemand, SourceUnit, SuPartitioner

_CORPUS = Path(__file__).resolve().parent / "fixtures" / "corpus" / "parsers"


def _unit(path: str, kind: str = "table") -> SourceUnit:
    item = {"kind": kind, "file": path, "name": "x", "tokens": [], "members": [], "undecided_reason": ""}
    return SourceUnit(
        unit_id="SU-00001", source_path=path, unit_type="code", heading="h", line_start=1, line_end=1,
        content="x", digest="d", tier_role="code", evidence_tokens=[], disposition="harvested", structure=[item],
    )  # fmt: skip


def _demand() -> HarvestDemand:
    return HarvestDemand(
        demand_id="DEM-0001", context_slug="orders", field_path="modules.orders.persistence_schema",
        predicate="p", status="pending",
    )  # fmt: skip


def _clause(**extra: object) -> dict[str, object]:
    return {"clause_id": "FR-0001", "summary": "s", "source_unit_ids": ["SU-00001"], **extra}


class CoverageHonestyTests(unittest.TestCase):
    def _cover(self, units: list[SourceUnit], clauses: list[dict[str, object]]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            return calculate_coverage(Path(tmp), {"files": []}, units, [_demand()], {"normative_clauses": clauses})

    def test_unparsed_manifest_does_not_make_demands_unread(self) -> None:
        states = self._cover([_unit("pyproject.toml", "unparsed")], [])["demand_states"]
        self.assertEqual(states["DEM-0001"], "absent_established")

    def test_unparsed_source_file_still_makes_demands_unread(self) -> None:
        states = self._cover([_unit("src/Main.kt", "unparsed")], [])["demand_states"]
        self.assertEqual(states["DEM-0001"], "absent_unestablished")

    def test_structural_clauses_do_not_excuse_unsatisfied_demands(self) -> None:
        c5 = self._cover([_unit("a.tf")], [_clause(kind="structural")])["metrics"]["C5_demand_satisfaction"]
        self.assertEqual((c5["denominator"], c5["status"]), (1, "SCORED"))

    def test_a_stated_clause_excuses_demands_nothing_structural_answers(self) -> None:
        c5 = self._cover([_unit("a.md")], [_clause()])["metrics"]["C5_demand_satisfaction"]
        self.assertEqual(c5["status"], "NOT_APPLICABLE")


class UnparsedLanguageTests(unittest.TestCase):
    """S25.20: an unread source is named by its DP-01 language, counted, and leaves the absence unestablished."""

    def _states_and_metrics(self, files: dict[str, str]) -> tuple[str, dict]:
        # persistence_schema applies on a decided table (a read-in-full basis), and no module answers it.
        demand = HarvestDemand("DEM-0001", "billing", "modules.billing.persistence_schema", "persistence_schema")
        with tempfile.TemporaryDirectory() as tmp:
            partitioner = SuPartitioner(tmp)
            units = [_unit("schema.sql", "table")]
            for rel, text in files.items():
                units += partitioner.partition_document(rel, text, "code", start_index=len(units) + 1)
            cov = calculate_coverage(Path(tmp), {"files": []}, units, [demand], {"normative_clauses": []})
        return cov["demand_states"]["DEM-0001"], cov["metrics"]

    def test_unparsed_below_cut_source_leaves_the_absence_unestablished(self) -> None:
        self.assertEqual(self._states_and_metrics({})[0], "absent_established")
        self.assertEqual(self._states_and_metrics({"lib/main.dart": "void main() {}\n"})[0], "absent_unestablished")

    def test_unparsed_rust_and_html_are_sources_not_presentation(self) -> None:
        for path in ("src/main.rs", "web/index.html", "web/index.htm"):
            states = CoverageHonestyTests()._cover([_unit(path, "unparsed")], [])["demand_states"]
            self.assertEqual(states["DEM-0001"], "absent_unestablished", path)

    def test_scripts_and_templates_do_not_make_sources_unread(self) -> None:
        state, _ = self._states_and_metrics({"deploy.sh": "echo hi\n", "views/index.erb": "<%= 1 %>\n"})
        self.assertEqual(state, "absent_established")

    def test_unparsed_reason_names_the_language_and_the_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partitioner = SuPartitioner(tmp)
            dart = partitioner.partition_document("lib/main.dart", "void main() {}\n", "code")
            other = partitioner.partition_document("notes.xyz", "x\n", "code")
        self.assertEqual(
            dart[0].structure[0]["undecided_reason"], "no Stage 1 parser for `.dart` (language dart) in 1.0.0"
        )
        self.assertEqual(other[0].structure[0]["undecided_reason"], "no Stage 1 parser for `.xyz`")

    def test_metrics_count_unparsed_files_per_language(self) -> None:
        long_dart = "".join(f"// line {i}\n" for i in range(130))  # three units, still one file
        _, metrics = self._states_and_metrics({"lib/main.dart": long_dart, "src/App.scala": "object App\n"})
        self.assertEqual(metrics["unparsed_by_language"], {"dart": 1, "scala": 1})
        self.assertEqual(self._states_and_metrics({})[1]["unparsed_by_language"], {})

    def test_engine_unparsed_items_are_counted(self) -> None:
        # The code index reports an unread file as an `unparsed` item too (CodeGraph missing or the file not indexed).
        metrics = CoverageHonestyTests()._cover([_unit("src/main.rs", "unparsed")], [])["metrics"]
        self.assertEqual(metrics["unparsed_by_language"], {"rust": 1})


class MarkdownUnitTests(unittest.TestCase):
    """S25.18: units and the Markdown parser read one CommonMark block list."""

    def _units(self, rel_path: str, text: str) -> list[tuple[str, str, int, int]]:
        with tempfile.TemporaryDirectory() as tmp:
            units = SuPartitioner(tmp).partition_document(rel_path, text, "tier1_authority")
        return [(u.unit_type, u.heading, u.line_start, u.line_end) for u in units]

    def test_upper_case_and_markdown_suffixes_are_cut_as_markdown(self) -> None:
        text = "# Alpha\ntext\n\n# Beta\nmore\n"
        for rel_path in ("README.MD", "docs/guide.markdown"):
            self.assertEqual(
                self._units(rel_path, text), [("prose_block", "Alpha", 1, 3), ("prose_block", "Beta", 4, 5)], rel_path
            )

    def test_fences_setext_and_exact_sql_language(self) -> None:
        text = (_CORPUS / "markdown_fences.md").read_text(encoding="utf-8")
        self.assertEqual(
            self._units("docs/markdown_fences.md", text),
            [
                ("prose_block", "Title", 1, 5),
                ("code_block", "Title", 6, 10),
                ("ddl_code", "Title", 12, 14),
                ("code_block", "Title", 16, 22),
                ("prose_block", "Title", 23, 25),
                ("code_block", "Title", 26, 28),
                ("ddl_code", "Title", 30, 33),
            ],
        )

    def test_front_matter_is_its_own_unit_and_never_a_heading(self) -> None:
        text = (_CORPUS / "markdown_front_matter.md").read_text(encoding="utf-8")
        self.assertEqual(
            self._units("docs/markdown_front_matter.md", text),
            [("front_matter", "root", 1, 3), ("prose_block", "Real", 4, 6)],
        )

    def test_java_fence_is_recorded_undecided_with_its_reason(self) -> None:
        # P06-64 (S25.60 section 8) unregisters JvmParser; until a code reader exists for fences, a java fence is
        # recorded as an undecided code_fence that names why, never read as a type and never dropped.
        items = default_registry().for_path("a.md").parse("a.md", "~~~java\npublic class Invoice {\n}\n~~~\n")
        self.assertEqual(
            [(i.kind, i.name, i.line_start, i.line_end, i.undecided_reason) for i in items],
            [("code_fence", "java", 1, 4, "code fence language 'java' has no parser")],
        )


if __name__ == "__main__":
    unittest.main()
