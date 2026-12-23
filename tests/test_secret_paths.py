"""SPEC_12 S12.1 #2: secret-like paths classified by name only, never opened, excluded across inventory/harvest/prompts/snapshots/logs."""

from __future__ import annotations

import builtins
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import architect_framework.interfaces.hook_protocol as hook_protocol
from architect_framework.application.export_snapshot import export_snapshot
from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.kernel.session_audit import SessionLogAuditor
from architect_framework.application.kernel.state_seal import StateSealManager
from architect_framework.application.run_identity import RunJournal
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage3_envelope import _collect_job_inputs
from architect_framework.domain.errors import SecurityError
from architect_framework.domain.utils.credential_patterns import is_secret_path, redact_credentials
from architect_framework.infrastructure.llm.key_store import KeyStore
from architect_framework.infrastructure.security.secret_scanner import SecretScanner

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_fake_token() -> str:
    return "AKIA" + "Z" * 16


def _spy_opens(root: Path, recorded: list[str]):
    orig_builtin_open = builtins.open
    orig_io_open = io.open
    orig_path_open = Path.open
    orig_read_bytes = Path.read_bytes
    orig_read_text = Path.read_text
    resolved_root = root.resolve()

    def track(target: object) -> None:
        try:
            cand = Path(os.fspath(target) if isinstance(target, (str, os.PathLike)) else str(target)).resolve()
        except (OSError, ValueError, TypeError):
            return
        try:
            rel = cand.relative_to(resolved_root).as_posix()
        except ValueError:
            return
        if is_secret_path(cand):
            recorded.append(rel)

    def spy_builtin_open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        track(file)
        return orig_builtin_open(file, *args, **kwargs)

    def spy_io_open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        track(file)
        return orig_io_open(file, *args, **kwargs)

    def spy_path_open(self_path: Path, *args, **kwargs):  # type: ignore[no-untyped-def]
        track(self_path)
        return orig_path_open(self_path, *args, **kwargs)

    def spy_read_bytes(self_path: Path) -> bytes:
        track(self_path)
        return orig_read_bytes(self_path)

    def spy_read_text(self_path: Path, *args, **kwargs) -> str:
        track(self_path)
        return orig_read_text(self_path, *args, **kwargs)

    return (
        mock.patch.object(builtins, "open", spy_builtin_open),
        mock.patch.object(io, "open", spy_io_open),
        mock.patch.object(Path, "open", spy_path_open),
        mock.patch.object(Path, "read_bytes", spy_read_bytes),
        mock.patch.object(Path, "read_text", spy_read_text),
    )


class SecretPathClassificationAndExclusionTests(unittest.TestCase):
    def test_secret_paths_classified_by_name_only_and_never_opened(self) -> None:
        secret_rels = (
            ".env",
            ".env.local",
            ".env.production",
            "config/prod.pem",
            "certs/server.key",
            "keys/id_rsa",
            "keys/id_ed25519_sk",
            "keys/id_custom",
            "creds/aws_credentials.json",
            "auth/token_store.json",
            "auth/tokens.json",
            "auth/oauth_tokens.json",
            ".netrc",
            ".aaf/secrets.json",
            "home/.aaf/secrets.json",
        )
        safe_rels = (
            ".env.example",
            ".env.local.example",
            "design/tokens/design-tokens.json",
            "design/tokens/generated/tokens.css",
            "docs/architecture.md",
            "src/app.py",
            "domain/syntax/id_convention.py",
        )
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            sentinel = "CANARY_SECRET_" + _make_fake_token()
            for rel in secret_rels:
                p = ws / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(sentinel + "\n", encoding="utf-8")
                self.assertTrue(is_secret_path(rel), f"expected secret path: {rel}")
                self.assertTrue(is_secret_path(p), f"expected secret path: {p}")
            for rel in safe_rels:
                p = ws / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# benign\n", encoding="utf-8")
                self.assertFalse(is_secret_path(rel), f"unexpected secret classification: {rel}")

            opened_secret_paths: list[str] = []
            patches = _spy_opens(ws, opened_secret_paths)
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                inv = SourceInventoryScanner(ws, contracts_repo=None).scan()
                explicit_inv = SourceInventoryScanner(ws, contracts_repo=None).scan(list(secret_rels) + ["docs/architecture.md"])
                findings = SecretScanner().scan_path(ws)

            self.assertEqual(opened_secret_paths, [], f"secret path(s) opened: {opened_secret_paths}")
            self.assertEqual({f["rel_path"] for f in inv["files"]} & set(secret_rels), set())
            self.assertEqual({f["rel_path"] for f in explicit_inv["files"]}, {"docs/architecture.md"})
            self.assertEqual(len(findings), len(secret_rels), findings)

    def test_secret_paths_excluded_from_inventory_harvest_prompts_snapshots_and_logs(self) -> None:
        from architect_framework.infrastructure.contracts.repository import ContractRepository

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            home = root / "home"
            (ws / "docs").mkdir(parents=True)
            (ws / "src").mkdir(parents=True)
            (ws / "architecture").mkdir(parents=True)
            home.mkdir(parents=True)

            canary = "CANARY_" + _make_fake_token()
            (ws / "docs" / "guide.md").write_text("# Guide\n\nThe service SHALL process orders.\n", encoding="utf-8")
            (ws / "src" / "main.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            secret_files = [
                ws / ".env",
                ws / "docs" / "aws_credentials.md",
                ws / "src" / "token_store.json",
                ws / "src" / "id_custom",
                ws / "architecture" / "service_credentials.md",
                home / ".aaf" / "tokens.json",
            ]
            for sf in secret_files:
                sf.parent.mkdir(parents=True, exist_ok=True)
                sf.write_text(f"# Secret\n{canary}\n", encoding="utf-8")
            KeyStore(ws, home).set("decision", canary, here=True)
            KeyStore(ws, home).set("decision", canary, here=False)

            leaf_dir = root / "leaf_root" / "domains" / "01_test" / "test-leaf"
            (leaf_dir / "references").mkdir(parents=True)
            (leaf_dir / "skill-contract.yml").write_text(
                "context_loading:\n  always_load:\n    - .env\n    - references/guide.md\n", encoding="utf-8"
            )
            (leaf_dir / ".env").write_text(canary + "\n", encoding="utf-8")
            (leaf_dir / "references" / "guide.md").write_text("# Ref\nClean reference.\n", encoding="utf-8")
            (leaf_dir / "references" / "aws_credentials.md").write_text(canary + "\n", encoding="utf-8")
            derived = {"manifest": {"leaves": [{"key": "domain:01_test/test-leaf", "skill_id": "test-leaf", "kind": "domain", "origin_root": str(root / "leaf_root")}]}}

            opened_secret_paths: list[str] = []
            patches = _spy_opens(root, opened_secret_paths)
            repo = ContractRepository(REPO_ROOT)

            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                # 1. Inventory & source digest & facts
                inv = SourceInventoryScanner(ws, contracts_repo=repo).scan()
                digest = StateSealManager(ws).compute_source_digest([ws / "docs", ws / "src", ws / ".env"])
                self.assertTrue(digest)
                facts = FactExtractor(ws, repo).extract(
                    ["docs/guide.md", "src/main.py", ".env", "src/token_store.json", "docs/aws_credentials.md"]
                )
                self.assertFalse(any(is_secret_path(f.path) for f in facts))

                # 2. Harvest (including direct inventory injection)
                harvest = Stage1HarvestService(ws, contracts_repo=repo)
                units = harvest.partition_inventory(
                    {
                        "files": [
                            {"rel_path": "docs/guide.md", "path": str(ws / "docs" / "guide.md"), "tier_role": "tier1_authority"},
                            {"rel_path": ".env", "path": str(ws / ".env"), "tier_role": "tier2_implementation"},
                            {"rel_path": "src/token_store.json", "path": str(ws / "src" / "token_store.json"), "tier_role": "tier2_implementation"},
                        ]
                    }
                )
                self.assertEqual([u.source_path for u in units], ["docs/guide.md"])
                self.assertNotIn(canary, json.dumps([u.to_dict() for u in units]))

                # 3. Prompts / job inputs / leaf context
                inputs = _collect_job_inputs(ws, {"input": {"secret": ".env", "tokens": "src/token_store.json", "doc": "docs/guide.md"}})
                self.assertEqual([item["path"] for item in inputs], ["docs/guide.md"])

                ctx = SkillContextBroker().resolve_leaf_context(
                    node={"path": "architecture/02-domains/01_test/test-leaf/overview.md", "owner_skill": "test-leaf", "kind": "domain"},
                    workspace_root=ws,
                    derived=derived,
                )
                ctx_dump = json.dumps(ctx)
                self.assertNotIn(".env", ctx_dump)
                self.assertNotIn("aws_credentials", ctx_dump)

                # 4. Snapshots
                (ws / ".aaf" / "pipeline-state.json").write_text(json.dumps({"state": "STAGE3_WAVE_AUTHORING"}), encoding="utf-8")
                (ws / "architecture" / "overview.md").write_text("# Overview\n\nClean page.\n", encoding="utf-8")
                snap_out = root / "snap"
                export_snapshot(ws, snap_out, datetime.now(timezone.utc))
                snap_text = "".join(p.read_text(encoding="utf-8") for p in snap_out.rglob("*") if p.is_file())
                self.assertNotIn(canary, snap_text)
                self.assertFalse((snap_out / "pages" / "service_credentials.md.html").exists())

                # 5. Logs & session auditor
                auditor = SessionLogAuditor(REPO_ROOT / "contracts", home=home, signature_verifier=lambda _e: True)
                with mock.patch.object(auditor, "harness_log_patterns", return_value=[".aaf/*.json", ".aaf/tokens.json"]):
                    self.assertFalse(auditor.has_valid_session_log("claude"))
                journal = RunJournal.for_workspace(ws)
                journal.append("stage_ended", "run-1", blocked_reason=f"leaked {_make_fake_token()}")
                hook_protocol._journal(
                    hook_protocol.HookEvent("claude", "PreToolUse", "tool_pre", "s1", "a1", None, True, "Write", {}, str(ws), None, "native"),
                    ws,
                    REPO_ROOT,
                    note=f"err {_make_fake_token()}",
                )

            self.assertEqual(opened_secret_paths, [], f"secret path(s) opened: {opened_secret_paths}")
            self.assertNotIn(canary, json.dumps(inv))
            events_txt = (ws / ".aaf" / "events.jsonl").read_text(encoding="utf-8")
            harness_txt = (ws / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn(_make_fake_token(), events_txt)
            self.assertNotIn(_make_fake_token(), harness_txt)

    def test_compose_pack_refuses_secret_path_with_typed_error_without_opening(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            env_file = ws / ".env"
            env_file.write_text(f"SECRET={_make_fake_token()}\n", encoding="utf-8")
            opened: list[str] = []
            patches = _spy_opens(ws, opened)
            with patches[0], patches[1], patches[2], patches[3], patches[4]:
                with self.assertRaises(SecurityError) as ctx:
                    SkillContextBroker().compose_pack(
                        job_id="wave-1",
                        agent_id="system-architect-agent",
                        sources={"env": env_file},
                        selectors=["overview"],
                    )
            self.assertEqual(ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")
            self.assertEqual(opened, [], f"compose_pack opened secret file: {opened}")

    def test_json_escaped_quotes_are_redacted(self) -> None:
        secret_val = "v" * 36
        payload = json.dumps({"note": f'api_key = "{secret_val}"'})
        redacted = redact_credentials(payload, "[REDACTED]")
        self.assertNotIn(secret_val, redacted)
        self.assertIn("[REDACTED]", redacted)


if __name__ == "__main__":
    unittest.main()
