"""GJ-VARIANT-01: Document variants in versioned API (SPEC_10 S10.9, SPEC_11 S11.3, P04-12)."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage0_variants import (
    expand_variant_slots,
    extract_variants,
)
from architect_framework.application.stages.stage2_materialize import (
    materialize_nodes,
)
from tests.e2e.projects import materialize


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestGjVariantVersionedApi(unittest.TestCase):
    sample = "versioned_api"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.project = materialize(self.sample, self.tmp_dir)

    def test_gj_variant_versioned_api_ac1(self) -> None:
        """AC1 GJ-VARIANT-01: versioned_api -> api/v1/ and api/v2/."""
        # Extract variants from versioned_api source evidence
        version_variants = extract_variants(self.project, "version", default="v1")
        self.assertEqual(version_variants["values"], ["v1", "v2"])
        self.assertFalse(version_variants["assumption"])

        # Plan slot with {variant}
        slots = [
            {
                "id": "API-SPEC",
                "path": "api/{variant}/api-spec.md",
                "page_class": "api_contract",
                "obligation": "M",
                "when": "always",
                "variant_key": "version",
                "variant_default": "v1",
            }
        ]
        expanded = expand_variant_slots(slots, {"version": version_variants})
        self.assertEqual(len(expanded), 2)
        paths = [s["path"] for s in expanded]
        self.assertEqual(paths, ["api/v1/api-spec.md", "api/v2/api-spec.md"])

        # Materialize into workspace
        staging = self.project / ".aaf" / "staging"
        created, preserved = materialize_nodes(self.project, expanded, staging)

        self.assertEqual(sorted(created), ["api/v1/api-spec.md", "api/v2/api-spec.md"])
        self.assertEqual(preserved, [])

        # Sibling folders api/v1/ and api/v2/ exist
        v1_page = self.project / "api" / "v1" / "api-spec.md"
        v2_page = self.project / "api" / "v2" / "api-spec.md"
        self.assertTrue(v1_page.is_file())
        self.assertTrue(v2_page.is_file())

    def test_gj_variant_versioned_api_ac2_change_loop(self) -> None:
        """AC2: adding /v3/ and running the change loop -> api/v3/ created, v1/v2 bytes, links and stable IDs unchanged."""
        staging = self.project / ".aaf" / "staging"

        # Round 1: Materialize v1 and v2
        slots = [
            {
                "id": "API-SPEC",
                "path": "api/{variant}/api-spec.md",
                "page_class": "api_contract",
                "obligation": "M",
                "when": "always",
                "variant_key": "version",
                "variant_default": "v1",
            }
        ]
        var_r1 = extract_variants(self.project, "version", default="v1")
        expanded_r1 = expand_variant_slots(slots, {"version": var_r1})
        materialize_nodes(self.project, expanded_r1, staging)

        # Author content with stable IDs and links on v1 and v2
        v1_page = self.project / "api" / "v1" / "api-spec.md"
        v2_page = self.project / "api" / "v2" / "api-spec.md"

        v1_content = (
            "# API v1 Specification\n\n"
            "<!-- id: SPEC-API-V1 revision: 1 -->\n"
            "*Page Class: api_contract*\n\n"
            "## 1. Endpoints\n\n"
            "- FR-001: List books (deprecated plain list)\n"
            "- See also [v2 Documentation](../../api/v2/api-spec.md)\n"
        )
        v2_content = (
            "# API v2 Specification\n\n"
            "<!-- id: SPEC-API-V2 revision: 1 -->\n"
            "*Page Class: api_contract*\n\n"
            "## 1. Endpoints\n\n"
            "- FR-002: Paged book list with cursor\n"
            "- FR-003: Single book lookup\n"
            "- See also [v1 Documentation](../../api/v1/api-spec.md)\n"
        )
        v1_page.write_text(v1_content, encoding="utf-8")
        v2_page.write_text(v2_content, encoding="utf-8")

        v1_sha = _sha256(v1_page)
        v2_sha = _sha256(v2_page)

        # Add /v3/ to server source code
        server_py = self.project / "app" / "server.py"
        code = server_py.read_text(encoding="utf-8")
        v3_snippet = (
            '        if url.path == "/v3/books":\n'
            '            return self._send(200, {"v3_books": store.BOOKS})\n'
        )
        server_py.write_text(code.replace('if url.path == "/v1/books":', v3_snippet + '        if url.path == "/v1/books":'), encoding="utf-8")

        # Change loop: re-extract variants from modified sources
        var_r2 = extract_variants(self.project, "version", default="v1")
        self.assertEqual(var_r2["values"], ["v1", "v2", "v3"])

        # Re-expand slots and re-materialize
        expanded_r2 = expand_variant_slots(slots, {"version": var_r2})
        created2, preserved2 = materialize_nodes(self.project, expanded_r2, staging)

        # api/v3/ created
        self.assertEqual(created2, ["api/v3/api-spec.md"])
        self.assertEqual(sorted(preserved2), ["api/v1/api-spec.md", "api/v2/api-spec.md"])
        v3_page = self.project / "api" / "v3" / "api-spec.md"
        self.assertTrue(v3_page.is_file())

        # v1 and v2 bytes, links, and stable IDs remain unchanged
        self.assertEqual(_sha256(v1_page), v1_sha)
        self.assertEqual(_sha256(v2_page), v2_sha)
        self.assertEqual(v1_page.read_text(encoding="utf-8"), v1_content)
        self.assertEqual(v2_page.read_text(encoding="utf-8"), v2_content)

    def test_gj_variant_no_evidence_ac3(self) -> None:
        """AC3: no evidence -> variant_default used and marked assumption."""
        empty_ws = self.tmp_dir / "no_version_evidence"
        empty_ws.mkdir()
        (empty_ws / "README.md").write_text("# Project without version evidence\n", encoding="utf-8")

        # Extraction finds no version evidence
        extracted = extract_variants(empty_ws, "version", default="v1")
        self.assertEqual(extracted["values"], ["v1"])
        self.assertTrue(extracted["assumption"])
        self.assertEqual(extracted["evidence"], {})

        # Slot expanded with variant_default
        slots = [
            {
                "id": "API-SPEC",
                "path": "api/{variant}/spec.md",
                "page_class": "api_contract",
                "obligation": "M",
                "when": "always",
                "variant_key": "version",
                "variant_default": "v1",
            }
        ]
        expanded = expand_variant_slots(slots, {"version": extracted})
        self.assertEqual(len(expanded), 1)
        node = expanded[0]
        self.assertEqual(node["path"], "api/v1/spec.md")
        self.assertEqual(node["variant"], "v1")
        self.assertTrue(node.get("assumption", False))

        # Materialization creates api/v1/ folder
        staging = empty_ws / ".aaf" / "staging"
        created, _ = materialize_nodes(empty_ws, expanded, staging)
        self.assertEqual(created, ["api/v1/spec.md"])
        self.assertTrue((empty_ws / "api" / "v1" / "spec.md").is_file())


if __name__ == "__main__":
    unittest.main()
