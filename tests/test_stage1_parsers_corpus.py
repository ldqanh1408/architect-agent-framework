"""Stage 1 parser corpus verification (P06-12, SPEC_03 S03.1)."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.stages.stage1_harvest import Stage1HarvestService, SuPartitioner
from architect_framework.application.stages.stage1_parsers import default_registry

PARSERS_CORPUS = Path(__file__).resolve().parent / "fixtures" / "corpus" / "parsers"
EXPECTED_PATH = PARSERS_CORPUS / "expected.json"


def _load_expected() -> dict[str, dict[str, Any]]:
    return json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _sha_lines(lines: list[str], start: int, end: int) -> str:
    return hashlib.sha256("\n".join(lines[start - 1 : end]).encode("utf-8")).hexdigest()


class ParserCorpusTests(unittest.TestCase):
    def test_every_corpus_file_matches_expected_units_and_anchors(self) -> None:
        expected = _load_expected()
        on_disk = {p.name for p in PARSERS_CORPUS.iterdir() if p.is_file() and p.name != "expected.json"}
        self.assertEqual(set(expected), on_disk)
        target_suffixes = {Path(spec.get("target_path", name)).suffix.lower() for name, spec in expected.items()}
        self.assertTrue({".py", ".ts", ".tsx", ".sql", ".md", ".yaml", ".json", ".avsc"} <= target_suffixes)

        registry = default_registry()
        with tempfile.TemporaryDirectory() as tmp:
            partitioner = SuPartitioner(tmp)
            for filename, spec in sorted(expected.items()):
                target_path = str(spec.get("target_path", filename))
                text = (PARSERS_CORPUS / filename).read_text(encoding="utf-8")
                lines = text.split("\n")
                parser = registry.for_path(target_path)
                self.assertIsNotNone(parser, target_path)
                assert parser is not None
                items = parser.parse(target_path, text)
                actual = [
                    {
                        "kind": item.kind,
                        "name": item.name,
                        "line_start": item.line_start,
                        "line_end": item.line_end,
                        "tokens": list(item.tokens),
                        "members": list(item.members),
                        "undecided": bool(item.undecided_reason),
                    }
                    for item in items
                ]
                self.assertEqual(actual, spec["items"], filename)
                for item in items:
                    self.assertEqual(item.file, target_path, filename)
                    self.assertEqual(item.sha256, _sha_lines(lines, item.line_start, item.line_end), (filename, item))

                units = partitioner.partition_document(target_path, text, "tier2_implementation")
                self.assertTrue(units, filename)
                attached = [s for u in units for s in u.structure]
                self.assertEqual(len(attached), len(items), filename)
                for s in attached:
                    self.assertEqual(s["file"], target_path, filename)
                    self.assertEqual(s["sha256"], _sha_lines(lines, s["line_start"], s["line_end"]), (filename, s))

    def test_malformed_corpus_files_yield_parse_error_without_crash(self) -> None:
        expected = _load_expected()
        registry = default_registry()
        malformed = [(name, spec) for name, spec in sorted(expected.items()) if not spec["valid"]]
        self.assertTrue(malformed)
        for filename, spec in malformed:
            target_path = str(spec.get("target_path", filename))
            text = (PARSERS_CORPUS / filename).read_text(encoding="utf-8")
            parser = registry.for_path(target_path)
            assert parser is not None
            items = parser.parse(target_path, text)
            errors = [item for item in items if item.kind == "parse_error"]
            self.assertTrue(errors, filename)
            for err in errors:
                self.assertTrue(err.undecided_reason, filename)
                self.assertEqual(err.tokens, (), filename)

    def test_parser_error_is_unestablished_demand_state_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copy(PARSERS_CORPUS / "broken_sql_table.sql", root / "broken_sql_table.sql")
            inventory = [
                {
                    "path": "broken_sql_table.sql",
                    "rel_path": "broken_sql_table.sql",
                    "tier_role": "tier2_implementation",
                    "disposition": "included",
                }
            ]
            result = Stage1HarvestService(root).execute_harvest(
                ["orders"], source_inventory=inventory, self_audit=False
            )
            self.assertEqual(result["status"], "HARVESTED")
            coverage = json.loads((root / ".aaf" / "coverage-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(coverage["demand_states"]["DEM-0001"], "absent_unestablished")


if __name__ == "__main__":
    unittest.main()
