"""Branch tests for stage4_attestations.py refusal paths (CF-32 / P06-61)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

import architect_framework
from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage4_attestations import (
    find_contracts_root,
    verify_canonical_ledger,
    verify_source_snapshot,
    verify_tree_preview,
)
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.identity import canonical_json
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.e2e_support import materialize_valid_pipeline_evidence

REPO_ROOT = Path(architect_framework.__file__).resolve().parents[1]


class TestStage4AttestationsBranches(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._base_tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-s4a-base-")
        cls.addClassCleanup(cls._base_tmp.cleanup)
        cls.template_ws = Path(cls._base_tmp.name).resolve() / "template_ws"
        cls.template_ws.mkdir(parents=True, exist_ok=True)
        KeyProvider.reset()
        cls.key_provider = KeyProvider.get_run_key()
        cls.contracts_repo = ContractRepository(REPO_ROOT)
        cls.gateway = UnifiedJevGateway(rail_a=False)
        cls.frame_catalog = FrameCatalog(cls.template_ws, plugin_root=REPO_ROOT)
        cls.asset_resolver = AssetResolver(cls.template_ws, plugin_root=REPO_ROOT)
        prev = app_ports.bind_ports(frame_catalog=cls.frame_catalog)
        try:
            materialize_valid_pipeline_evidence(
                cls.template_ws,
                contracts_repo=cls.contracts_repo,
                jev_gateway=cls.gateway,
                frame_catalog=cls.frame_catalog,
                asset_resolver=cls.asset_resolver,
                run_id="run-cf32",
            )
        finally:
            if prev.get("frame_catalog") is not None:
                app_ports.bind_ports(frame_catalog=prev["frame_catalog"])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-s4a-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve() / "ws"
        shutil.copytree(self.template_ws, self.ws)
        KeyProvider.reset()
        KeyProvider.install(self.key_provider)
        self.addCleanup(KeyProvider.reset)

    def _service(self, *, active_key: bool = True) -> Stage4VerificationService:
        if not active_key:
            KeyProvider.reset()
            return Stage4VerificationService(
                self.ws,
                contracts_repo=self.contracts_repo,
                gateway=self.gateway,
            )
        return Stage4VerificationService(
            self.ws,
            contracts_repo=self.contracts_repo,
            gateway=self.gateway,
            key_provider=self.key_provider,
        )

    def _read_aaf(self, name: str) -> Any:
        return json.loads((self.ws / ".aaf" / name).read_text(encoding="utf-8"))

    def _write_aaf(self, name: str, payload: Any) -> None:
        (self.ws / ".aaf" / name).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _resign_ledger(self, ledger: dict[str, Any]) -> dict[str, Any]:
        unsigned = {k: v for k, v in ledger.items() if k not in {"ledger_signature", "ledger_sha256"}}
        digest = hashlib.sha256(canonical_json(unsigned).encode("utf-8")).hexdigest()
        signed = dict(unsigned)
        signed["ledger_sha256"] = digest
        signed["ledger_signature"] = self.key_provider.sign(f"aaf-canonical-ledger/v1|{digest}")
        return signed

    # --- find_contracts_root ---

    def test_find_contracts_root_workspace_local_and_parent_walk(self) -> None:
        local_contracts = self.ws / "contracts"
        local_contracts.mkdir(parents=True, exist_ok=True)
        (local_contracts / "index.yml").write_text("version: 1\n", encoding="utf-8")
        self.assertEqual(find_contracts_root(self.ws), self.ws)

        # When neither workspace nor cwd contains contracts/index.yml, parent walk finds repo root.
        other_dir = Path(self._tmp.name).resolve() / "no-contracts"
        other_dir.mkdir(parents=True, exist_ok=True)
        old_cwd = Path.cwd()
        try:
            os.chdir(other_dir)
            found = find_contracts_root(other_dir)
        finally:
            os.chdir(old_cwd)
        self.assertTrue((found / "contracts" / "index.yml").is_file())

    # --- verify_tree_preview ---

    def test_verify_tree_preview_happy_path_and_file_level_refusals(self) -> None:
        svc = self._service()
        ok, data, reason = verify_tree_preview(svc)
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "verified")
        self.assertTrue(data["nodes"])

        tree_path = self.ws / ".aaf" / "tree-preview.json"

        # Malformed JSON
        tree_path.write_text("{bad-json", encoding="utf-8")
        ok, payload, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertEqual(payload, {})
        self.assertIn("malformed", reason)

        # Non-object top-level
        tree_path.write_text("[]", encoding="utf-8")
        ok, _, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertIn("nodes array", reason)

        # Mismatched node_count
        bad_count = dict(data, node_count=999)
        self._write_aaf("tree-preview.json", bad_count)
        ok, _, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertIn("node_count", reason)

        # Missing file
        tree_path.unlink()
        ok, _, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertIn("missing or unsafe", reason)

    def test_verify_tree_preview_node_validation_refusals(self) -> None:
        svc = self._service()
        base = self._read_aaf("tree-preview.json")
        first_node = dict(base["nodes"][0])

        cases: list[tuple[str, list[Any], str]] = [
            ("non_dict_node", ["not-a-dict"], "non-object node"),
            ("invalid_path", [{**first_node, "path": "docs/not-arch.txt"}], "invalid path"),
            ("escape_path", [{**first_node, "path": "architecture/../../escape.md"}], "escapes workspace"),
            ("duplicate_path", [first_node, dict(first_node)], "duplicate path"),
            ("missing_owner", [{**first_node, "owner_skill": "  ", "owner_skill_id": ""}], "no owner_skill"),
        ]
        for label, nodes, expected in cases:
            with self.subTest(case=label):
                mutated = dict(base, nodes=nodes, node_count=len(nodes))
                self._write_aaf("tree-preview.json", mutated)
                ok, _, reason = verify_tree_preview(svc)
                self.assertFalse(ok)
                self.assertIn(expected, reason)

    def test_verify_tree_preview_approval_and_signature_refusals(self) -> None:
        svc = self._service()
        base = self._read_aaf("tree-preview.json")

        # Unapproved plan
        self._write_aaf("tree-preview.json", dict(base, approved=False))
        ok, _, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertIn("tree approval is not valid", reason)

        # Missing approval_signature
        no_sig = dict(base)
        no_sig.pop("approval_signature", None)
        self._write_aaf("tree-preview.json", no_sig)
        ok, _, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertIn("signature is missing", reason)

        # Invalid approval_signature
        self._write_aaf("tree-preview.json", dict(base, approval_signature="0" * 64))
        ok, _, reason = verify_tree_preview(svc)
        self.assertFalse(ok)
        self.assertIn("signature is invalid", reason)

        # Key unavailable at service construction
        self._write_aaf("tree-preview.json", base)
        svc_no_key = self._service(active_key=False)
        ok, _, reason = verify_tree_preview(svc_no_key)
        self.assertFalse(ok)
        self.assertIn("key is unavailable", reason)

    # --- verify_source_snapshot ---

    def test_verify_source_snapshot_file_schema_and_key_refusals(self) -> None:
        svc = self._service()
        ok, reason = verify_source_snapshot(svc)
        self.assertTrue(ok, reason)

        snap = self._read_aaf("source-snapshot.json")
        snap_path = self.ws / ".aaf" / "source-snapshot.json"

        # Key unavailable at construction
        svc_no_key = self._service(active_key=False)
        ok, reason = verify_source_snapshot(svc_no_key)
        self.assertFalse(ok)
        self.assertIn("key is unavailable", reason)

        # Malformed JSON
        snap_path.write_text("{broken", encoding="utf-8")
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("malformed", reason)

        # Wrong schema_version
        self._write_aaf("source-snapshot.json", dict(snap, schema_version="aaf-source-snapshot/v99"))
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("schema is missing or unsupported", reason)

        # Wrong source_count
        self._write_aaf("source-snapshot.json", dict(snap, source_count=99))
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("accurately counted sources array", reason)

        # Aggregate digest mismatch
        self._write_aaf("source-snapshot.json", dict(snap, snapshot_sha256="f" * 64))
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("aggregate digest", reason)

        # Missing signature
        no_sig = dict(snap)
        no_sig.pop("snapshot_signature", None)
        self._write_aaf("source-snapshot.json", no_sig)
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("signature is missing", reason)

        # Invalid signature
        self._write_aaf("source-snapshot.json", dict(snap, snapshot_signature="0" * 64))
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("signature is invalid", reason)

        # Missing file
        snap_path.unlink()
        ok, reason = verify_source_snapshot(svc)
        self.assertFalse(ok)
        self.assertIn("missing or unsafe", reason)

    def test_verify_source_snapshot_source_record_refusals(self) -> None:
        svc = self._service()
        snap = self._read_aaf("source-snapshot.json")
        first = dict(snap["sources"][0])

        cases: list[tuple[str, list[Any], str]] = [
            ("non_dict", ["bad"], "malformed record"),
            ("missing_fields", [{"rel_path": ""}], "lacks rel_path or sha256"),
            ("duplicate", [first, dict(first)], "duplicate source"),
            ("escape", [{**first, "rel_path": "../outside.md"}], "escapes workspace"),
            ("missing_file", [{**first, "rel_path": "requirements/gone.md"}], "missing or unsafe"),
            ("drift", [{**first, "size_bytes": int(first["size_bytes"]) + 10}], "drift detected"),
        ]
        for label, sources, expected in cases:
            with self.subTest(case=label):
                mutated = dict(snap, sources=sources, source_count=len(sources))
                self._write_aaf("source-snapshot.json", mutated)
                ok, reason = verify_source_snapshot(svc)
                self.assertFalse(ok)
                self.assertIn(expected, reason)

    # --- verify_canonical_ledger ---

    def test_verify_canonical_ledger_header_refusals(self) -> None:
        svc = self._service()
        ok, clauses, reason = verify_canonical_ledger(svc)
        self.assertTrue(ok, reason)
        self.assertTrue(clauses)

        ledger = self._read_aaf("canonical-architecture-ledger.json")
        ledger_path = self.ws / ".aaf" / "canonical-architecture-ledger.json"

        # Key unavailable at construction
        svc_no_key = self._service(active_key=False)
        ok, _, reason = verify_canonical_ledger(svc_no_key)
        self.assertFalse(ok)
        self.assertIn("key is unavailable", reason)

        # Malformed JSON
        ledger_path.write_text("{broken", encoding="utf-8")
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("malformed", reason)

        # Unsupported schema
        self._write_aaf("canonical-architecture-ledger.json", dict(ledger, schema_version="bad/v0"))
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("schema is missing or unsupported", reason)

        # Digest/signature mismatch
        self._write_aaf("canonical-architecture-ledger.json", dict(ledger, ledger_sha256="0" * 64))
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("digest or signature is missing/invalid", reason)

        # Valid digest, invalid signature
        self._write_aaf("canonical-architecture-ledger.json", dict(ledger, ledger_signature="0" * 64))
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("signature is invalid", reason)

        # Validly signed ledger with empty clauses
        empty_clauses = self._resign_ledger({**ledger, "clauses": [], "normative_clauses": []})
        self._write_aaf("canonical-architecture-ledger.json", empty_clauses)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("non-empty source-backed clauses", reason)

        # Missing file
        ledger_path.unlink()
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("missing or unsafe", reason)

    def test_verify_canonical_ledger_source_units_loading_and_unit_refusals(self) -> None:
        svc = self._service()
        units_path = self.ws / ".aaf" / "source-units.json"
        raw_units = self._read_aaf("source-units.json")
        unit_list = raw_units["units"] if isinstance(raw_units, dict) else raw_units
        first = dict(unit_list[0])

        # Dict form {"units": [...]} verifies cleanly
        self._write_aaf("source-units.json", {"units": unit_list})
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertTrue(ok, reason)

        # Malformed JSON
        units_path.write_text("{broken", encoding="utf-8")
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("malformed", reason)

        # Empty list
        self._write_aaf("source-units.json", [])
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("non-empty source units", reason)

        # Non-object unit
        self._write_aaf("source-units.json", ["not-a-dict"])
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("non-object unit", reason)

        # Duplicate unit_id
        self._write_aaf("source-units.json", [first, dict(first)])
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("non-empty and unique", reason)

        # Individual _source_unit_error branches
        unit_cases: list[tuple[str, dict[str, Any], str]] = [
            ("no_source_path", {**first, "source_path": ""}, "has no source path"),
            ("unsafe_source_path", {**first, "source_path": "../escape.md"}, "unsafe source path"),
            ("outside_snapshot", {**first, "source_path": "requirements/unlisted.md"}, "outside the Stage 0 source snapshot"),
            ("invalid_lines", {**first, "line_start": 0, "line_end": 1}, "invalid line coordinates"),
            ("line_exceeds", {**first, "line_end": 9999}, "line range exceeds"),
            ("content_mismatch", {**first, "content": "fabricated content"}, "exact source-line reconstruction"),
            ("digest_mismatch", {**first, "digest": "0" * 64}, "digest does not match"),
        ]
        for label, mutated_unit, expected in unit_cases:
            with self.subTest(case=label):
                self._write_aaf("source-units.json", [mutated_unit])
                ok, _, reason = verify_canonical_ledger(svc)
                self.assertFalse(ok)
                self.assertIn(expected, reason)

        # PathGuard ADS escape (passes PurePosixPath check, fails PathGuard.assert_within_root)
        snap = self._read_aaf("source-snapshot.json")
        ads_rel = "requirements/core-system-brief.md:stream"
        snap_with_ads = dict(
            snap,
            sources=[*snap["sources"], {**snap["sources"][0], "rel_path": ads_rel}],
        )
        self._write_aaf("source-snapshot.json", snap_with_ads)
        self._write_aaf("source-units.json", [{**first, "source_path": ads_rel}])
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("escapes the workspace", reason)

        # Restore snapshot; test source bytes drift and missing source file
        self._write_aaf("source-snapshot.json", snap)
        self._write_aaf("source-units.json", unit_list)
        src_file = self.ws / first["source_path"]
        orig_bytes = src_file.read_bytes()
        src_file.write_bytes(orig_bytes + b"\ndrift\n")
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("bytes differ from the signed Stage 0 snapshot", reason)

        src_file.unlink()
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("source is missing or unsafe", reason)
        src_file.write_bytes(orig_bytes)

        # Missing source-snapshot.json while loading source units
        (self.ws / ".aaf" / "source-snapshot.json").unlink()
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("cannot read source snapshot", reason)

        # Missing source-units.json
        units_path.unlink()
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("source-units.json is missing or unsafe", reason)

    def test_verify_canonical_ledger_clause_and_rehash_refusals(self) -> None:
        svc = self._service()
        base_ledger = self._read_aaf("canonical-architecture-ledger.json")
        first_clause = dict(base_ledger["clauses"][0])

        # Malformed clause identity / summary
        bad_id = self._resign_ledger({**base_ledger, "clauses": [{**first_clause, "clause_id": ""}]})
        self._write_aaf("canonical-architecture-ledger.json", bad_id)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("malformed clause identity or summary", reason)

        # Clause with no source_unit_ids
        no_ids = self._resign_ledger({**base_ledger, "clauses": [{**first_clause, "source_unit_ids": []}]})
        self._write_aaf("canonical-architecture-ledger.json", no_ids)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("no source-unit anchor", reason)

        # Clause referencing unknown source unit
        unknown_uid = self._resign_ledger(
            {**base_ledger, "clauses": [{**first_clause, "source_unit_ids": ["unit-does-not-exist"]}]}
        )
        self._write_aaf("canonical-architecture-ledger.json", unknown_uid)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("unknown source unit", reason)

        # Clause summary not contained in anchored unit content
        unanchored_summary = self._resign_ledger(
            {**base_ledger, "clauses": [{**first_clause, "summary": "COMPLETELY FABRICATED REQUIREMENT"}]}
        )
        self._write_aaf("canonical-architecture-ledger.json", unanchored_summary)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("summary is not contained", reason)

        # Malformed modules (non-dict)
        bad_modules = self._resign_ledger({**base_ledger, "modules": ["not-a-dict"]})
        self._write_aaf("canonical-architecture-ledger.json", bad_modules)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("modules are malformed", reason)

        # Module with no anchors
        no_mod_anchors = self._resign_ledger({**base_ledger, "modules": {"core": {"anchors": []}}})
        self._write_aaf("canonical-architecture-ledger.json", no_mod_anchors)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("has no source anchor", reason)

        # Module with anchor failing re-hash
        bad_anchor = {
            "source_path": "requirements/core-system-brief.md",
            "line_start": 1,
            "line_end": 1,
            "sha256": "0" * 64,
        }
        bad_mod_anchor = self._resign_ledger({**base_ledger, "modules": {"core": {"anchors": [bad_anchor]}}})
        self._write_aaf("canonical-architecture-ledger.json", bad_mod_anchor)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("anchor does not re-hash", reason)

        # Clause with no line-range anchors
        no_clause_anchors = self._resign_ledger(
            {**base_ledger, "modules": {}, "clauses": [{**first_clause, "anchors": []}]}
        )
        self._write_aaf("canonical-architecture-ledger.json", no_clause_anchors)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("has no line-range anchor", reason)

        # Clause with line-range anchor failing re-hash
        bad_clause_anchor = self._resign_ledger(
            {**base_ledger, "modules": {}, "clauses": [{**first_clause, "anchors": [bad_anchor]}]}
        )
        self._write_aaf("canonical-architecture-ledger.json", bad_clause_anchor)
        ok, _, reason = verify_canonical_ledger(svc)
        self.assertFalse(ok)
        self.assertIn("anchor does not re-hash", reason)


if __name__ == "__main__":
    unittest.main()
