"""Tests for package content injection at dispatch (SPEC_10 S10.8, SPEC_04 S04.6; task P04-13)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.context_broker import (
    SkillContextBroker,
    check_package_integrity,
    is_forbidden_package_path,
)
from architect_framework.application.read_models.user_view import doctor_lines
from architect_framework.application.stages.stage3_envelope import assemble_envelope
from architect_framework.domain.errors import SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parent.parent
REAL_SKILLS = Path(os.environ.get("AAF_OWNER_SKILLS_REPO") or (ROOT / "tests" / "fixtures" / "skill-roots" / "full_package_min"))


def _build_hermetic_skills_root(tmp_dir: Path) -> Path:
    fixture = ROOT / "tests" / "fixtures" / "skill-roots" / "full_package_min"
    root = tmp_dir / "skills"
    shutil.copytree(fixture / "_shared", root / "_shared")
    (root / "_shared" / "references" / "blueprint-concerns-and-probes.md").write_text(
        "# Blueprint Concerns and Probes\n\nHermetic fixture reference.\n",
        encoding="utf-8",
        newline="\n",
    )
    dom = root / "domains" / "01-business" / "business-architect"
    shutil.copytree(fixture / "domains" / "03-application" / "backend-service-architect", dom)
    bundled_dom = ROOT / "exported_skills" / "domains" / "01-business" / "business-architect"
    shutil.copy2(bundled_dom / "skill-contract.yml", dom / "skill-contract.yml")
    shutil.copy2(bundled_dom / "workspace-template.yml", dom / "workspace-template.yml")
    tsk = root / "tasks" / "01-discovery" / "context-discovery"
    shutil.copytree(fixture / "tasks" / "08-api-design" / "rest-api-design", tsk)
    bundled_tsk = ROOT / "exported_skills" / "tasks" / "01-discovery" / "context-discovery"
    shutil.copy2(bundled_tsk / "skill-contract.yml", tsk / "skill-contract.yml")
    return root


class PackageInjectionTests(unittest.TestCase):
    _orig_real_skills: Path
    _hermetic_tmp: tempfile.TemporaryDirectory[str] | None = None

    @classmethod
    def setUpClass(cls) -> None:
        global REAL_SKILLS
        cls._orig_real_skills = REAL_SKILLS
        cls._hermetic_tmp = None
        env_root = os.environ.get("AAF_OWNER_SKILLS_REPO")
        if env_root:
            REAL_SKILLS = Path(env_root)
        else:
            cls._hermetic_tmp = tempfile.TemporaryDirectory()
            REAL_SKILLS = _build_hermetic_skills_root(Path(cls._hermetic_tmp.name))

    @classmethod
    def tearDownClass(cls) -> None:
        global REAL_SKILLS
        REAL_SKILLS = cls._orig_real_skills
        if cls._hermetic_tmp is not None:
            cls._hermetic_tmp.cleanup()
            cls._hermetic_tmp = None

    def setUp(self) -> None:
        self.repo = ContractRepository(ROOT)
        self.broker = SkillContextBroker()

    def test_package_copies_and_references_index(self) -> None:
        """AC1: Leaf from D:/dev/architect-agent-skills: job points to run copies of SKILL.md, _shared prompt-contract.md, and references index."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "workspace"
            ws.mkdir()
            environ = {"AAF_SKILL_ROOTS": str(REAL_SKILLS)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

            node = {
                "path": "architecture/02-domains/01-business/business-architect/00-overview/overview.md",
                "page_class": "overview",
                "owner_skill": "business-architect",
                "kind": "domain",
            }
            context = self.broker.resolve_leaf_context(node=node, workspace_root=ws, environ=environ)
            env = assemble_envelope(
                job_id="test-job-01",
                node=node,
                template_identity="output-template-overview.md",
                write_scopes=[node["path"]],
                clauses=[],
                frame_contract="owns: 01-business",
                budget=8000,
                context=context,
            )

            ctx = env.get("context")
            self.assertIsNotNone(ctx)
            self.assertEqual(ctx["leaf_key"], "domain:01-business/business-architect")

            always_paths = [p["path"] for p in ctx["always_load"]]
            self.assertTrue(any("SKILL.md" in p for p in always_paths), f"SKILL.md missing in {always_paths}")
            self.assertTrue(any("prompt-contract.md" in p for p in always_paths), f"prompt-contract.md missing in {always_paths}")

            # Verify files exist in workspace derived copies
            for entry in ctx["always_load"]:
                target = ws / entry["path"]
                self.assertTrue(target.is_file(), f"Target copy does not exist: {target}")
                self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), entry["sha256"])

            # References index present
            ref_idx = ctx.get("references_index") or []
            self.assertGreater(len(ref_idx), 0)
            for r in ref_idx:
                self.assertIn("path", r)
                self.assertIn("first_heading", r)
                self.assertIn("bytes", r)
                target = ws / r["path"]
                self.assertTrue(target.is_file(), f"Reference copy does not exist: {target}")
                self.assertGreater(r["bytes"], 0)
                self.assertNotIn("prompt-contract.md", r["path"])

    def test_no_pointer_leaves_workspace(self) -> None:
        """AC2: no pointer leaves the workspace."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "workspace"
            ws.mkdir()
            environ = {"AAF_SKILL_ROOTS": str(REAL_SKILLS)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

            node = {
                "path": "architecture/02-domains/01-business/business-architect/00-overview/overview.md",
                "page_class": "overview",
                "owner_skill": "business-architect",
                "kind": "domain",
            }
            context = self.broker.resolve_leaf_context(node=node, workspace_root=ws, environ=environ)
            pointers = [context["root"]] + [e["path"] for e in context["always_load"]] + [e["path"] for e in context["references_index"]]
            for ptr in pointers:
                p = Path(ptr)
                self.assertFalse(p.is_absolute(), f"Pointer must be relative: {ptr}")
                resolved = (ws / p).resolve()
                self.assertTrue(str(resolved).startswith(str(ws.resolve())), f"Pointer {ptr} resolves outside workspace: {resolved}")
                self.assertNotIn("..", Path(ptr).parts)

    def test_forbidden_package_files_never_listed(self) -> None:
        """AC3: evaluations/agents/scripts never listed."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "workspace"
            ws.mkdir()
            environ = {"AAF_SKILL_ROOTS": str(REAL_SKILLS)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

            node = {
                "path": "architecture/02-domains/01-business/business-architect/00-overview/overview.md",
                "page_class": "overview",
                "owner_skill": "business-architect",
                "kind": "domain",
            }
            context = self.broker.resolve_leaf_context(node=node, workspace_root=ws, environ=environ)
            all_listed = [e["path"] for e in context["always_load"]] + [e["path"] for e in context["references_index"]]
            for forbidden in ("evaluations", "agents", "scripts", "README.md", "package.yml"):
                for path in all_listed:
                    parts = Path(path).parts
                    self.assertNotIn(forbidden, parts, f"Forbidden file/dir {forbidden} found in path: {path}")

    def test_edited_reference_shows_modified_in_doctor(self) -> None:
        """AC4: an edited reference shows as modified in doctor."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            # Copy a leaf to temporary user root from repo-local LF fixture
            user_root = tmp_path / "user_skills"
            fixture_root = ROOT / "tests" / "fixtures" / "skill-roots" / "full_package_min"
            leaf_src = fixture_root / "domains" / "03-application" / "backend-service-architect"
            leaf_dest = user_root / "domains" / "03-application" / "backend-service-architect"
            leaf_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(leaf_src, leaf_dest)
            shutil.copytree(fixture_root / "_shared", user_root / "_shared")

            import os

            old_env = os.environ.get("AAF_SKILL_ROOTS")
            try:
                os.environ["AAF_SKILL_ROOTS"] = str(user_root)
                # Before edit: package is verified
                status, modified = check_package_integrity(leaf_dest)
                self.assertEqual(status, "verified")
                self.assertEqual(modified, [])

                # Edit a reference file
                ref_file = leaf_dest / "references" / "domain-rules.md"
                self.assertTrue(ref_file.is_file())
                ref_file.write_text("Edited rule text\n", encoding="utf-8")

                # After edit: package is modified
                status_after, modified_after = check_package_integrity(leaf_dest)
                self.assertEqual(status_after, "modified")
                self.assertIn("references/domain-rules.md", [p.replace("\\", "/") for p in modified_after])

                # In doctor
                server = ArchitectMcpServer(ws, ROOT / "contracts", harness="generic")
                report = server.architect_doctor()
                self.assertIn("package_status", report)
                leaf_key = "domain:03-application/backend-service-architect"
                self.assertIn(leaf_key, report["package_status"])
                self.assertEqual(report["package_status"][leaf_key]["status"], "modified")

                # Doctor lines shows modified warning
                lines = doctor_lines(report)
                failing = [(what, fix) for ok, what, fix in lines if not ok]
                self.assertTrue(any("package" in fix.lower() or "package" in what.lower() for what, fix in failing))
            finally:
                if old_env is None:
                    os.environ.pop("AAF_SKILL_ROOTS", None)
                else:
                    os.environ["AAF_SKILL_ROOTS"] = old_env

    def test_bundled_descriptor_only_leaf_missing_context(self) -> None:
        """AC5: bundled descriptor-only leaf gets missing_context entries, no failure."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "workspace"
            ws.mkdir()
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

            node = {
                "path": "architecture/02-domains/01-business/business-architect/00-overview/overview.md",
                "page_class": "overview",
                "owner_skill": "business-architect",
                "kind": "domain",
            }
            # Resolving bundled leaf should not fail
            context = self.broker.resolve_leaf_context(node=node, workspace_root=ws)
            self.assertEqual(context["leaf_key"], "domain:01-business/business-architect")
            self.assertEqual(context["package_status"], "absent")
            missing = context.get("missing_context") or []
            self.assertIn("SKILL.md", missing)

    def test_pointer_outside_leaf_or_root_refused(self) -> None:
        """AC6: pointer outside the leaf/root refused."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            user_root = tmp_path / "user_skills"
            leaf_dest = user_root / "domains" / "01-business" / "bad-leaf"
            leaf_dest.mkdir(parents=True, exist_ok=True)
            (leaf_dest / "skill-contract.yml").write_text(
                "schema_version: '2026.07'\n"
                "skill: bad-leaf\n"
                "kind: domain\n"
                "cluster_id: 01-business\n"
                "context_loading:\n"
                "  always_load:\n"
                "  - ../../../secret.txt\n",
                encoding="utf-8",
            )
            node = {
                "path": "architecture/02-domains/01-business/bad-leaf/overview.md",
                "page_class": "overview",
                "owner_skill": "bad-leaf",
                "kind": "domain",
            }
            with self.assertRaises(SecurityError):
                self.broker.resolve_leaf_context(node=node, workspace_root=ws, leaf_dir=leaf_dest, origin_root=user_root)

    def test_domain_task_global_page_owning_leaf(self) -> None:
        """AC7: domain/task/global pages each get the right owning leaf."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "workspace"
            ws.mkdir()
            environ = {"AAF_SKILL_ROOTS": str(REAL_SKILLS)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

            # 1. Domain page
            d_node = {
                "path": "architecture/02-domains/01-business/business-architect/overview.md",
                "page_class": "overview",
                "owner_skill": "business-architect",
                "kind": "domain",
            }
            d_ctx = self.broker.resolve_leaf_context(node=d_node, workspace_root=ws, environ=environ)
            self.assertEqual(d_ctx["leaf_key"], "domain:01-business/business-architect")

            # 2. Task page
            t_node = {
                "path": "architecture/00-system-views/discovery-report.md",
                "page_class": "overview",
                "owner_skill": "context-discovery",
                "kind": "task",
            }
            t_ctx = self.broker.resolve_leaf_context(node=t_node, workspace_root=ws, environ=environ)
            self.assertTrue(t_ctx["leaf_key"].startswith("task:"), f"Expected task leaf, got {t_ctx['leaf_key']}")

            # 3. Global page
            g_node = {
                "path": "architecture/00-plan/index.md",
                "page_class": "plan_summary",
                "owner_skill": "system-architect-agent",
            }
            g_ctx = self.broker.resolve_leaf_context(node=g_node, workspace_root=ws, environ=environ)
            self.assertEqual(g_ctx["leaf_key"], "")
            self.assertEqual(g_ctx["always_load"], [])
            self.assertEqual(g_ctx["references_index"], [])

    def test_owns_gj_skills_02_contract(self) -> None:
        """AC8: GJ-SKILLS-02 verification contract invariant."""
        for path in ("evaluations/x.md", "agents/a.md", "scripts/s.py", "README.md", "package.yml"):
            self.assertTrue(is_forbidden_package_path(path), f"Expected {path} to be forbidden")
        self.assertFalse(is_forbidden_package_path("references/r.md"), "Expected references/r.md to be allowed")

    def test_text_matches_deleted_from_stage2_solver(self) -> None:
        """AC1: The unused function _text_matches in stage2_solver is deleted."""
        from architect_framework.application.stages import stage2_solver

        self.assertFalse(hasattr(stage2_solver, "_text_matches"))


if __name__ == "__main__":
    unittest.main()
