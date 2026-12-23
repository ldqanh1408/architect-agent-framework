"""DTG-08 near-duplicate detection tests (SPEC_14 S14.6, task P08-17)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application.stages import stage4_dag
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import SchemaError

REPO_ROOT = Path(__file__).resolve().parent.parent

_BASE_PROSE = (
    "The {ctx} service validates every inbound {ent} request against schema constraints "
    "before persisting immutable audit events. Every {ent} record in {ctx} carries a "
    "deterministic identifier, an ownership tag, and an explicit retention schedule that "
    "downstream consumers verify prior to replicating state across region boundaries."
)

_DISTINCT_PROSE = (
    "Telemetry collectors sample histogram buckets over rolling thirty-second windows and "
    "emit compressed protobuf batches toward long-term object storage. Alert evaluators "
    "compare trailing error budgets against static SLO targets while routing paging "
    "notifications through redundant webhook queues with exponential backoff."
)


def _fill_domain_template(replacements: dict[str, str]) -> str:
    template = (REPO_ROOT / "exported_skills" / "_shared" / "assets" / "output-template-domain.md").read_text(encoding="utf-8")
    return re.sub(r"\{\{([A-Z0-9_-]+)\}\}", lambda m: replacements.get(m.group(1), m.group(1).lower()), template)


def _write_page(ws: Path, rel: str, text: str) -> Path:
    target = ws / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _write_ledger(ws: Path, entities: list[str], contexts: list[str]) -> None:
    aaf = ws / ".aaf"
    aaf.mkdir(parents=True, exist_ok=True)
    modules = {
        ctx: {
            "context_slug": ctx,
            "tables": [],
            "states": [],
            "anchors": [{"file": "spec.md", "line_start": 1, "line_end": 1, "sha256": "a" * 64}],
        }
        for ctx in contexts
    }
    clauses = [
        {
            "clause_id": f"FR-{idx:04d}",
            "kind": "structural",
            "fact_kind": "entity",
            "name": ent,
            "context_slug": contexts[0] if contexts else "default",
            "summary": f"entity {ent}",
        }
        for idx, ent in enumerate(entities, start=1)
    ]
    payload = {
        "schema_version": "aaf-canonical-ledger/v1",
        "modules": modules,
        "tables": [],
        "clauses": clauses,
        "normative_clauses": clauses,
    }
    (aaf / "canonical-architecture-ledger.json").write_text(json.dumps(payload), encoding="utf-8")


def _write_tree_preview(ws: Path, nodes: list[dict[str, str]]) -> None:
    aaf = ws / ".aaf"
    aaf.mkdir(parents=True, exist_ok=True)
    (aaf / "tree-preview.json").write_text(
        json.dumps({"node_count": len(nodes), "nodes": nodes}),
        encoding="utf-8",
    )


class _FailIfJevCalledGateway:
    def evaluate_decision(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("DTG-08 must not invoke JEV language gate")


class TestStage4NearDuplicates(unittest.TestCase):
    def test_renamed_copy_flagged_with_ledger_names_at_1_0(self) -> None:
        """AC1: v4 probe — orders->invoices and billing->ledger flagged at 1.0 with entity names, [] without."""
        self.assertEqual(stage4_dag.SHINGLE_SIZE, 5)
        self.assertEqual(stage4_dag.SHINGLE_JACCARD_THRESHOLD, 0.85)
        self.assertEqual(stage4_dag.SHINGLE_MIN_WORDS, 30)
        text_a = _BASE_PROSE.format(ent="orders", ctx="billing")
        text_b = _BASE_PROSE.format(ent="invoices", ctx="ledger")
        pages_only = [
            ("a.md", stage4_dag.PageScope("a.md"), text_a),
            ("b.md", stage4_dag.PageScope("b.md"), text_b),
        ]
        # Without entity names or differing module scope, the check is blind.
        self.assertEqual(stage4_dag.near_duplicate_pairs(pages_only), [])

        # With entity names (orders, invoices, billing, ledger), pair is flagged at 1.0.
        flagged = stage4_dag.near_duplicate_pairs(
            pages_only,
            entity_names=["orders", "invoices", "billing", "ledger"],
        )
        self.assertEqual(flagged, [("a.md", "b.md", 1.0)])

        # End-to-end via Stage4VerificationService.verify_dag() using Stage 1 ledger + page module names (no JEV).
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/a.md", text_a)
            _write_page(ws, "architecture/b.md", text_b)
            _write_tree_preview(
                ws,
                [
                    {"path": "architecture/a.md", "owner_skill": "arch", "page_class": "domain", "module": "billing"},
                    {"path": "architecture/b.md", "owner_skill": "arch", "page_class": "domain", "module": "ledger"},
                ],
            )
            # Without Stage 1 ledger entities (orders/invoices), check does not match renamed entities.
            svc = Stage4VerificationService(ws, gateway=_FailIfJevCalledGateway())
            blind_report = svc.verify_dag()
            self.assertTrue(blind_report.checks["DTG-08_no_clones"]["passed"])

            # With Stage 1 ledger entities and contexts + page module names, DTG-08 flags both pages and score 1.0.
            _write_ledger(ws, entities=["orders", "invoices"], contexts=["billing", "ledger"])
            report = svc.verify_dag()
            self.assertEqual(report.status, "FAIL")
            dtg08 = report.checks["DTG-08_no_clones"]
            self.assertFalse(dtg08["passed"])
            self.assertEqual(dtg08["count"], 1)
            hits = [v for v in report.violations if v.startswith("DTG-08 ")]
            self.assertEqual(len(hits), 1)
            self.assertIn("architecture/a.md", hits[0])
            self.assertIn("architecture/b.md", hits[0])
            self.assertIn("1.0", hits[0])

            # When ledger omits page module/domain names (context="shared"), each page's module/domain scope still unmasks the copy.
            _write_ledger(ws, entities=["orders", "invoices"], contexts=["shared"])
            domain_report = svc.verify_dag()
            self.assertFalse(domain_report.checks["DTG-08_no_clones"]["passed"])
            self.assertEqual(domain_report.checks["DTG-08_no_clones"]["pairs"], [{"pages": ["architecture/a.md", "architecture/b.md"], "score": 1.0}])

            # Malformed canonical ledger fails closed on DTG-08 instead of silently yielding [].
            (ws / ".aaf" / "canonical-architecture-ledger.json").write_text("{corrupt", encoding="utf-8")
            corrupt_report = svc.verify_dag()
            self.assertFalse(corrupt_report.checks["DTG-08_no_clones"]["passed"])
            self.assertTrue(any(v.startswith("DTG-08 ") for v in corrupt_report.violations))

    def test_distinct_page_not_flagged(self) -> None:
        """AC2: a distinct page is never flagged; 5-word shingles and Jaccard >= 0.85 boundary behave as specified."""
        text_a = _BASE_PROSE.format(ent="orders", ctx="billing")
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/a.md", text_a)
            _write_page(ws, "architecture/c.md", _DISTINCT_PROSE)
            _write_ledger(ws, entities=["orders", "invoices"], contexts=["billing", "ledger"])
            _write_tree_preview(
                ws,
                [
                    {"path": "architecture/a.md", "owner_skill": "arch", "page_class": "domain", "module": "billing"},
                    {"path": "architecture/c.md", "owner_skill": "arch", "page_class": "domain", "module": "telemetry"},
                ],
            )
            svc = Stage4VerificationService(ws, gateway=_FailIfJevCalledGateway())
            report = svc.verify_dag()
            self.assertTrue(report.checks["DTG-08_no_clones"]["passed"])
            self.assertEqual(report.checks["DTG-08_no_clones"]["count"], 0)
            self.assertFalse(any(v.startswith("DTG-08 ") for v in report.violations))

        # Behavioural threshold check: 32/40=0.80 (< 0.85) is not flagged, 34/38=0.8947 (>= 0.85) IS flagged, and 4-word reordered chunks are not flagged at 5-word shingles.
        base_40 = [f"tok{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(40)]
        below_threshold = base_40[:36] + [f"beta{chr(97 + i)}" for i in range(4)]
        above_threshold = base_40[:38] + [f"gamma{chr(97 + i)}" for i in range(2)]
        self.assertEqual(
            stage4_dag.near_duplicate_pairs(
                [
                    ("p1.md", stage4_dag.PageScope("p1.md"), " ".join(base_40)),
                    ("p2.md", stage4_dag.PageScope("p2.md"), " ".join(below_threshold)),
                ]
            ),
            [],
        )
        self.assertEqual(
            stage4_dag.near_duplicate_pairs(
                [
                    ("p1.md", stage4_dag.PageScope("p1.md"), " ".join(base_40)),
                    ("p3.md", stage4_dag.PageScope("p3.md"), " ".join(above_threshold)),
                ]
            ),
            [("p1.md", "p3.md", 0.8947)],
        )
        chunks = [f"w{chr(97 + i)}a w{chr(97 + i)}b w{chr(97 + i)}c w{chr(97 + i)}d" for i in range(8)]
        self.assertEqual(
            stage4_dag.near_duplicate_pairs(
                [
                    ("f1.md", stage4_dag.PageScope("f1.md"), " ".join(chunks)),
                    ("f2.md", stage4_dag.PageScope("f2.md"), " ".join(reversed(chunks))),
                ]
            ),
            [],
        )

    def test_short_pages_skipped(self) -> None:
        """AC3: pages shorter than 30 words are skipped even when identical or renamed copies."""
        vocab = [f"term{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(30)]
        short_29 = " ".join(vocab[:29])
        short_29_b = short_29.replace("termaa", "orders")
        short_29_a = short_29.replace("termaa", "invoices")
        self.assertEqual(
            stage4_dag.near_duplicate_pairs(
                [
                    ("s1.md", stage4_dag.PageScope("s1.md"), short_29_a),
                    ("s2.md", stage4_dag.PageScope("s2.md"), short_29_b),
                ],
                entity_names=["orders", "invoices"],
            ),
            [],
        )

        # Boundary: 30 words identical ARE flagged, while 29 words (>100 chars) via verify_dag ARE skipped.
        exact_30 = " ".join(vocab)
        self.assertEqual(
            stage4_dag.near_duplicate_pairs(
                [
                    ("t1.md", stage4_dag.PageScope("t1.md"), exact_30),
                    ("t2.md", stage4_dag.PageScope("t2.md"), exact_30),
                ]
            ),
            [("t1.md", "t2.md", 1.0)],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            short_prose = "The billing orders pipeline checks schema limits safely on every inbound event payload today."
            self.assertLess(len(short_prose.split()), 30)
            _write_page(ws, "architecture/s1.md", short_prose)
            _write_page(ws, "architecture/s2.md", short_prose)
            _write_ledger(ws, entities=["orders"], contexts=["billing"])
            svc = Stage4VerificationService(ws, gateway=_FailIfJevCalledGateway())
            report = svc.verify_dag()
            self.assertTrue(report.checks["DTG-08_no_clones"]["passed"])
            self.assertEqual(report.checks["DTG-08_no_clones"]["count"], 0)

    def test_same_template_different_content_not_flagged(self) -> None:
        """AC4: two concise pages rendered from one template with different content are not flagged."""
        page_checkout = _fill_domain_template(
            {
                "SKILL_ID": "checkout-domain",
                "TITLE": "Checkout Domain",
                "STABLE_ID": "DOM-001",
                "THE_DECISION_ITS_SCOPE_AND_WHAT_IT_RULES_OUT": "Owns cart pricing rules and discount stacking across regional catalogs.",
                "FORCES_MECHANISM_AND_BOUNDARY": "Locks itemized tax quotes prior to payment capture and settlement.",
                "OPTION": "Recalculate at settlement",
                "REASON": "Causes price drift",
                "REVERSAL_TRIGGER": "Zero latency quote API",
                "INVARIANT_NAME": "CartTotal",
                "ID": "001",
                "WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT": "Grand total equals line sum plus tax.",
                "CONCERN": "Taxation",
                "OWNER": "tax-engine",
                "TYPED_REQUEST": "TaxQuoteReq",
                "CONDITION": "Cart frozen",
                "CLAIM": "Rates cached locally",
                "PATH_OR_ID": "checkout.py",
                "HASH_OR_DATE": "aaa111",
                "GATE": "unit",
                "ARGV": "pytest checkout",
                "EXIT": "0",
                "TIME": "2026-11-22",
                "REQUEST_PAYLOADS_OR_NONE": "None",
            }
        )
        page_shipping = _fill_domain_template(
            {
                "SKILL_ID": "shipping-domain",
                "TITLE": "Shipping Domain",
                "STABLE_ID": "DOM-002",
                "THE_DECISION_ITS_SCOPE_AND_WHAT_IT_RULES_OUT": "Manages parcel routing labels and carrier manifests for warehouses.",
                "FORCES_MECHANISM_AND_BOUNDARY": "Dispatches asynchronous label webhooks with bounded retry queues.",
                "OPTION": "Synchronous carrier call",
                "REASON": "Blocks warehouse scan",
                "REVERSAL_TRIGGER": "Sub-50ms carrier SLA",
                "INVARIANT_NAME": "ManifestId",
                "ID": "002",
                "WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT": "Every parcel belongs to one manifest.",
                "CONCERN": "Customs",
                "OWNER": "customs-adapter",
                "TYPED_REQUEST": "ClearanceReq",
                "CONDITION": "Weight verified",
                "CLAIM": "HS codes mapped",
                "PATH_OR_ID": "shipping.py",
                "HASH_OR_DATE": "bbb222",
                "GATE": "unit",
                "ARGV": "pytest shipping",
                "EXIT": "0",
                "TIME": "2026-11-22",
                "REQUEST_PAYLOADS_OR_NONE": "Awaiting carrier credentials",
            }
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/02-domains/checkout/domain.md", page_checkout)
            _write_page(ws, "architecture/02-domains/shipping/domain.md", page_shipping)
            _write_ledger(ws, entities=["CartQuote", "ParcelManifest"], contexts=["checkout", "shipping"])
            _write_tree_preview(
                ws,
                [
                    {
                        "path": "architecture/02-domains/checkout/domain.md",
                        "owner_skill": "checkout-domain",
                        "page_class": "domain",
                        "context": "checkout",
                        "module": "checkout",
                    },
                    {
                        "path": "architecture/02-domains/shipping/domain.md",
                        "owner_skill": "shipping-domain",
                        "page_class": "domain",
                        "context": "shipping",
                        "module": "shipping",
                    },
                ],
            )
            svc = Stage4VerificationService(ws, gateway=_FailIfJevCalledGateway())
            report = svc.verify_dag()
            self.assertTrue(report.checks["DTG-08_no_clones"]["passed"])
            self.assertEqual(report.checks["DTG-08_no_clones"]["count"], 0)
            self.assertFalse(any(v.startswith("DTG-08 ") for v in report.violations))

            # Negative control: two pages from the same template with copied (entity-renamed) content ARE flagged.
            copied_shipping = _fill_domain_template(
                {
                    "SKILL_ID": "shipping-domain",
                    "TITLE": "Shipping Domain",
                    "STABLE_ID": "DOM-002",
                    "THE_DECISION_ITS_SCOPE_AND_WHAT_IT_RULES_OUT": "Owns parcel pricing rules and discount stacking across regional catalogs.",
                    "FORCES_MECHANISM_AND_BOUNDARY": "Locks itemized tax quotes prior to payment capture and settlement.",
                    "OPTION": "Recalculate at settlement",
                    "REASON": "Causes price drift",
                    "REVERSAL_TRIGGER": "Zero latency quote API",
                    "INVARIANT_NAME": "ParcelTotal",
                    "ID": "002",
                    "WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT": "Grand total equals line sum plus tax.",
                    "CONCERN": "Taxation",
                    "OWNER": "tax-engine",
                    "TYPED_REQUEST": "TaxQuoteReq",
                    "CONDITION": "Parcel frozen",
                    "CLAIM": "Rates cached locally",
                    "PATH_OR_ID": "shipping.py",
                    "HASH_OR_DATE": "aaa111",
                    "GATE": "unit",
                    "ARGV": "pytest shipping",
                    "EXIT": "0",
                    "TIME": "2026-11-22",
                    "REQUEST_PAYLOADS_OR_NONE": "None",
                }
            )
            _write_ledger(ws, entities=["cart", "parcel", "CartTotal", "ParcelTotal"], contexts=["checkout", "shipping"])
            _write_page(ws, "architecture/02-domains/shipping/domain.md", copied_shipping)
            dup_report = svc.verify_dag()
            self.assertFalse(dup_report.checks["DTG-08_no_clones"]["passed"])
            self.assertEqual(dup_report.checks["DTG-08_no_clones"]["count"], 1)

    def test_unsafe_or_non_file_ledger_fails_closed(self) -> None:
        """F1 regression: directory, symlink, or junction canonical ledger fails DTG-08 closed."""
        text_a = _BASE_PROSE.format(ent="orders", ctx="billing")
        text_b = _BASE_PROSE.format(ent="invoices", ctx="ledger")
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/a.md", text_a)
            _write_page(ws, "architecture/b.md", text_b)
            _write_tree_preview(
                ws,
                [
                    {"path": "architecture/a.md", "owner_skill": "arch", "page_class": "domain"},
                    {"path": "architecture/b.md", "owner_skill": "arch", "page_class": "domain"},
                ],
            )
            ledger_path = ws / ".aaf" / "canonical-architecture-ledger.json"
            svc = Stage4VerificationService(ws, gateway=_FailIfJevCalledGateway())

            # Control: absent ledger returns [] without error.
            self.assertEqual(stage4_dag.load_ledger_entity_names(ledger_path), [])

            # Case 1: ledger path is a directory -> SchemaError + DTG-08_no_clones fails closed.
            ledger_path.mkdir(parents=True, exist_ok=True)
            with self.assertRaises(SchemaError) as ctx_dir:
                stage4_dag.load_ledger_entity_names(ledger_path)
            self.assertEqual(ctx_dir.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
            dir_report = svc.verify_dag()
            self.assertFalse(dir_report.checks["DTG-08_no_clones"]["passed"])
            self.assertTrue(any(v.startswith("DTG-08 ") for v in dir_report.violations))
            ledger_path.rmdir()

            # Case 2: ledger path is a symlink -> SchemaError + DTG-08_no_clones fails closed.
            _write_ledger(ws, entities=["orders", "invoices"], contexts=["billing", "ledger"])
            with mock.patch.object(Path, "is_symlink", lambda p: p == ledger_path):
                with self.assertRaises(SchemaError) as ctx_sym:
                    stage4_dag.load_ledger_entity_names(ledger_path)
                self.assertEqual(ctx_sym.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
                sym_report = svc.verify_dag()
                self.assertFalse(sym_report.checks["DTG-08_no_clones"]["passed"])
                self.assertTrue(any(v.startswith("DTG-08 ") for v in sym_report.violations))

            # Case 3: ledger path is an NTFS junction (Python 3.12+) -> SchemaError + DTG-08 fails closed.
            if hasattr(Path, "is_junction"):
                with mock.patch.object(Path, "is_junction", lambda p: p == ledger_path):
                    with self.assertRaises(SchemaError) as ctx_junc:
                        stage4_dag.load_ledger_entity_names(ledger_path)
                    self.assertEqual(ctx_junc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
                    junc_report = svc.verify_dag()
                    self.assertFalse(junc_report.checks["DTG-08_no_clones"]["passed"])
                    self.assertTrue(any(v.startswith("DTG-08 ") for v in junc_report.violations))

    def test_frontmatter_and_tree_preview_scope_merged(self) -> None:
        """F2 regression: frontmatter bounded_context does not discard tree-preview module/domain scope."""
        scope = stage4_dag.PageScope.from_frontmatter(
            "architecture/p1.md",
            {"bounded_context": "alpha", "domain": "orders"},
            module="billing",
        )
        vocab = scope.vocabulary()
        self.assertTrue({"alpha", "orders", "billing"}.issubset(vocab))

        body_template = (
            "---\n"
            "bounded_context: {bc}\n"
            "---\n"
            "The {bc} gateway routes {mod} commands for every {dom} aggregate through immutable "
            "validation pipelines before persisting snapshots. Downstream consumers verify {bc} "
            "ownership tags, {mod} sequence counters, and {dom} retention windows across regional "
            "replication boundaries without mutating historical records.\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/p1.md", body_template.format(bc="alpha", mod="billing", dom="orders"))
            _write_page(ws, "architecture/p2.md", body_template.format(bc="beta", mod="ledger", dom="invoices"))
            _write_ledger(ws, entities=[], contexts=["shared"])
            _write_tree_preview(
                ws,
                [
                    {
                        "path": "architecture/p1.md",
                        "owner_skill": "arch",
                        "page_class": "domain",
                        "module": "billing",
                        "domain": "orders",
                    },
                    {
                        "path": "architecture/p2.md",
                        "owner_skill": "arch",
                        "page_class": "domain",
                        "module": "ledger",
                        "domain": "invoices",
                    },
                ],
            )
            svc = Stage4VerificationService(ws, gateway=_FailIfJevCalledGateway())
            report = svc.verify_dag()
            dtg08 = report.checks["DTG-08_no_clones"]
            self.assertFalse(dtg08["passed"])
            self.assertEqual(dtg08["count"], 1)
            self.assertEqual(dtg08["pairs"], [{"pages": ["architecture/p1.md", "architecture/p2.md"], "score": 1.0}])
            hits = [v for v in report.violations if v.startswith("DTG-08 ")]
            self.assertEqual(len(hits), 1)
            self.assertIn("architecture/p1.md", hits[0])
            self.assertIn("architecture/p2.md", hits[0])
            self.assertIn("1.0", hits[0])
