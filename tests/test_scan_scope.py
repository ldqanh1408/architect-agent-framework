"""P05-21: Derive scan scope (.gitignore + built-ins + credential_patterns) and evidence kind registry."""

from __future__ import annotations

import builtins
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from architect_framework.application.read_models.user_view import build_user_view
from architect_framework.application.stages.stage0_facts import EVIDENCE_KINDS
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.stages.stage1_units import SuPartitioner
from architect_framework.domain.conditions import condition_evidence_kinds, parse_condition
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from architect_framework.infrastructure.skills import catalog_deriver
from architect_framework.infrastructure.skills.frame_catalog_validation import FrameCatalogValidation
from architect_framework.infrastructure.skills.skill_roots import SkillRoot
from architect_framework.interfaces.cli import onboard_check

REPO_ROOT = Path(__file__).resolve().parents[1]
EXTERNAL_SKILLS_ROOT = Path(os.environ.get("AAF_OWNER_SKILLS_REPO") or (REPO_ROOT / "tests" / "fixtures" / "skill-roots" / "full_package_min"))
USER_MIN = REPO_ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"


class TestScanScope(unittest.TestCase):
    def test_gitignore_path_skipped_with_reason_in_scanner_onboard_and_user_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".gitignore").write_text("*.log\ndrafts/\n!important.log\n", encoding="utf-8")
            (ws / "notes.log").write_text("ignored log\n", encoding="utf-8")
            (ws / "important.log").write_text("kept log\n", encoding="utf-8")
            (ws / "drafts").mkdir()
            (ws / "drafts" / "spec.md").write_text("# Draft\n", encoding="utf-8")
            (ws / "docs").mkdir()
            (ws / "docs" / "arch.md").write_text("# Architecture\n", encoding="utf-8")
            (ws / "build").mkdir()
            (ws / "build" / "bundle.js").write_text("console.log(1);\n", encoding="utf-8")

            inv = SourceInventoryScanner(ws, contracts_repo=None).scan()
            included = {f["rel_path"] for f in inv["files"]}
            self.assertIn("docs/arch.md", included)
            self.assertIn("important.log", included)
            self.assertNotIn("notes.log", included)
            self.assertNotIn("drafts/spec.md", included)
            self.assertNotIn("build/bundle.js", included)

            skipped_reasons = {row["path"]: row["reason"] for row in inv["skipped"]}
            self.assertEqual(skipped_reasons.get("notes.log"), "ignored by .gitignore")
            self.assertEqual(skipped_reasons.get("drafts/spec.md"), "ignored by .gitignore")
            self.assertEqual(skipped_reasons.get("build/bundle.js"), "built-in skip list")

            (ws / ".aaf").mkdir(exist_ok=True)
            (ws / ".aaf" / "pipeline-state.json").write_text(
                json.dumps({"state": "STAGE1_HARVESTING", "current_state": "STAGE1_HARVESTING", "state_revision": 1}),
                encoding="utf-8",
            )
            (ws / ".aaf" / "source-inventory.json").write_text(json.dumps(inv), encoding="utf-8")
            view = build_user_view(ws, REPO_ROOT)
            self.assertIn("ignored by .gitignore", view["progress"])
            self.assertIn("notes.log", view["files"])

            fsm = yaml.safe_load((REPO_ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
            (ws / "architecture").mkdir(exist_ok=True)
            onboard_doc = onboard_check.check(ws, REPO_ROOT, fsm)
            onboard_skipped = {row["path"]: row["reason"] for row in onboard_doc["skipped"]}
            self.assertEqual(onboard_skipped.get("notes.log"), "ignored by .gitignore")
            self.assertEqual(onboard_skipped.get("drafts/spec.md"), "ignored by .gitignore")
            self.assertIn("notes.log (ignored by .gitignore)", onboard_doc["user_view"]["progress"])

    def test_secret_like_names_never_opened_and_listed_in_skipped(self) -> None:
        secret_names = (
            ".env",
            ".env.local",
            "id_rsa",
            "server.pem",
            "service.key",
            "aws_credentials.json",
            "secrets.json",
        )
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            for name in secret_names:
                (ws / name).write_text("TOP_SECRET_VALUE\n", encoding="utf-8")
            (ws / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
            (ws / "README.md").write_text("# App\n", encoding="utf-8")

            for name in secret_names:
                self.assertTrue(is_secret_path(ws / name), name)
            self.assertFalse(is_secret_path(ws / ".env.example"))

            opened: list[str] = []
            orig_builtin_open = builtins.open
            orig_path_open = Path.open
            orig_read_bytes = Path.read_bytes
            orig_read_text = Path.read_text

            def track(p: object) -> None:
                try:
                    resolved = Path(str(p)).resolve()
                except (OSError, ValueError):
                    return
                if resolved.parent == ws.resolve():
                    opened.append(resolved.name)

            def spy_builtin_open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
                track(file)
                return orig_builtin_open(file, *args, **kwargs)

            def spy_path_open(self_path: Path, *args, **kwargs):  # type: ignore[no-untyped-def]
                track(self_path)
                return orig_path_open(self_path, *args, **kwargs)

            def spy_read_bytes(self_path: Path) -> bytes:
                track(self_path)
                return orig_read_bytes(self_path)

            def spy_read_text(self_path: Path, *args, **kwargs) -> str:
                track(self_path)
                return orig_read_text(self_path, *args, **kwargs)

            with (
                mock.patch.object(builtins, "open", spy_builtin_open),
                mock.patch.object(Path, "open", spy_path_open),
                mock.patch.object(Path, "read_bytes", spy_read_bytes),
                mock.patch.object(Path, "read_text", spy_read_text),
            ):
                inv = SourceInventoryScanner(ws, contracts_repo=None).scan()
                findings = SecretScanner().scan_path(ws)
                survey = onboard_check.survey(ws)

            self.assertEqual(set(opened) & set(secret_names), set())
            self.assertEqual(len(findings), len(secret_names))

            included = {f["rel_path"] for f in inv["files"]}
            self.assertIn("README.md", included)
            self.assertIn(".env.example", included)

            inv_skipped = {row["path"]: row["reason"] for row in inv["skipped"]}
            survey_skipped = {row["path"]: row["reason"] for row in survey["skipped"]}
            for name in secret_names:
                self.assertEqual(inv_skipped.get(name), "secret-like name")
                self.assertEqual(survey_skipped.get(name), "secret-like name")

            (ws / ".aaf").mkdir(exist_ok=True)
            (ws / ".aaf" / "pipeline-state.json").write_text(
                json.dumps({"state": "STAGE1_HARVESTING", "current_state": "STAGE1_HARVESTING", "state_revision": 1}),
                encoding="utf-8",
            )
            (ws / ".aaf" / "source-inventory.json").write_text(json.dumps(inv), encoding="utf-8")
            view = build_user_view(ws, REPO_ROOT)
            self.assertIn(".env (secret-like name)", view["progress"])
            self.assertIn(".env", view["files"])

    def test_all_when_kinds_in_bundled_and_external_skills_in_registry_and_unknown_rejected(self) -> None:
        package = REPO_ROOT / "tests/fixtures/skill-roots/full_package_min"
        roots_to_check = [package]
        if EXTERNAL_SKILLS_ROOT != package and EXTERNAL_SKILLS_ROOT.is_dir():
            roots_to_check.append(EXTERNAL_SKILLS_ROOT)

        found_tree_kinds: set[str] = set()
        tree = catalog_deriver.assemble_document_tree_from_root(
            REPO_ROOT / "exported_skills",
            REPO_ROOT / "contracts" / "schemas" / "document-tree.schema.json",
        )
        for band in tree["bands"]:
            for slot in band["slots"]:
                found_tree_kinds.update(condition_evidence_kinds(str(slot["when"])))
        raw_module_slots = tree.get("module_slots")
        if raw_module_slots is None:
            bsc = yaml.safe_load((package / "_shared" / "contracts" / "base-skill-contract.yml").read_text(encoding="utf-8")) or {}
            raw_module_slots = bsc.get("module_slots", [])
        for slot in raw_module_slots:
            found_tree_kinds.update(condition_evidence_kinds(str(slot["when"])))

        self.assertTrue(found_tree_kinds)
        self.assertEqual(sorted(found_tree_kinds - EVIDENCE_KINDS), [])

        # Every slot/interaction `when:` across bundled and external skills must parse cleanly under the condition grammar
        parsed_leaf_conditions = 0
        for root in roots_to_check:
            for yml in sorted(root.rglob("workspace-template.yml")):
                doc = yaml.safe_load(yml.read_text(encoding="utf-8")) or {}
                for section in ("slots", "output_modules"):
                    for item in doc.get(section) or []:
                        if isinstance(item, dict) and item.get("when") is not None:
                            parse_condition(str(item["when"]))
                            condition_evidence_kinds(str(item["when"]))
                            parsed_leaf_conditions += 1
            for yml in sorted(root.rglob("skill-contract.yml")):
                doc = yaml.safe_load(yml.read_text(encoding="utf-8")) or {}
                for item in doc.get("interactions") or []:
                    if isinstance(item, dict) and item.get("when") is not None:
                        parse_condition(str(item["when"]))
                        condition_evidence_kinds(str(item["when"]))
                        parsed_leaf_conditions += 1
        self.assertGreater(parsed_leaf_conditions, 0)

        from architect_framework.domain.conditions import EvidenceVocabulary

        repo = mock.Mock()
        partitioner = SuPartitioner(REPO_ROOT, contracts_repo=repo)
        repo.load.assert_not_called()
        self.assertEqual(set(partitioner.evidence_tokens), set(EVIDENCE_KINDS))
        custom_vocab = EvidenceVocabulary(declared=EVIDENCE_KINDS | frozenset({"custom_skill_signal"}))
        custom_part = SuPartitioner(REPO_ROOT, contracts_repo=repo, evidence_vocabulary=custom_vocab)
        self.assertIn("custom_skill_signal", custom_part.evidence_tokens)

        with tempfile.TemporaryDirectory() as tmp:
            user = Path(tmp) / "user"
            shutil.copytree(USER_MIN, user)
            shutil.copytree(package / "_shared", user / "_shared")
            tpl_path = user / "domains" / "11-game-architecture" / "game-architect" / "workspace-template.yml"
            tpl_data = yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
            tpl_data["slots"][0]["when"] = "not a valid condition grammar"
            tpl_path.write_text(yaml.safe_dump(tpl_data, sort_keys=False), encoding="utf-8")

            derived = catalog_deriver.derive(
                [SkillRoot(str(package), "bundled", None), SkillRoot(str(user), "config", None)],
                REPO_ROOT,
            )
            manifest = json.loads(derived["files"]["manifest.json"])
            rejected = [r for r in manifest["rejected"] if r.get("skill_id") == "game-architect"]
            self.assertEqual(len(rejected), 1)
            self.assertEqual(rejected[0]["code"], "ERR-FRAME-INVALID")
            self.assertIn("not a valid condition grammar", rejected[0]["reason"])

            with self.assertRaises(Exception) as ctx:
                FrameCatalogValidation._check_when(
                    {"rel_path": "domains/11-game-architecture/game-architect"},
                    {"when": "not a valid condition grammar"},
                )
            self.assertEqual(getattr(ctx.exception, "code", None), "ERR-FRAME-INVALID")

    def test_deleted_contracts_absent_with_zero_non_frozen_references(self) -> None:
        self.assertFalse((REPO_ROOT / "contracts" / "scan-ignore.yml").exists())
        self.assertFalse((REPO_ROOT / "contracts" / "srs-evidence-vocabulary.v2.yml").exists())
        self.assertFalse((REPO_ROOT / "contracts" / "document-tree.yml").exists())
        self.assertFalse((REPO_ROOT / "contracts" / "evidence-vocabulary.yml").exists())
        self.assertFalse((REPO_ROOT / "contracts" / "page-classes.yml").exists())

        index_data = yaml.safe_load((REPO_ROOT / "contracts" / "index.yml").read_text(encoding="utf-8"))
        self.assertNotIn("scan-ignore", index_data.get("contracts", {}))
        self.assertNotIn("srs-evidence-vocabulary-v2", index_data.get("contracts", {}))
        self.assertNotIn("document-tree", index_data.get("contracts", {}))
        self.assertNotIn("evidence-vocabulary", index_data.get("contracts", {}))
        self.assertNotIn("page-classes", index_data.get("contracts", {}))

        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("scan-ignore", policy_schema.get("$defs", {}))
        self.assertNotIn("scan-ignore.yml", policy_schema.get("x-contract-schema-bindings", {}))

        needles = re.compile(r"scan-ignore|srs-evidence-vocabulary")
        scan_roots = ("architect_framework", "contracts", "scripts", "commands", "agents", "skills", "docs/operator")
        hits: list[str] = []
        for rel_root in scan_roots:
            root = REPO_ROOT / rel_root
            if not root.exists():
                continue
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(REPO_ROOT).as_posix()
                if rel.startswith("architect_framework/console/"):
                    continue
                if path.suffix.lower() in (".pyc", ".png", ".jpg", ".gif", ".ico", ".woff2"):
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                if needles.search(text):
                    hits.append(rel)
        self.assertEqual(hits, [], f"Leftover references found: {hits}")
