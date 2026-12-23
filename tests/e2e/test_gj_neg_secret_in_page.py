"""GJ-NEG-05: worker page or payload with a fake key is refused with ERR-SECRET-IN-ARTIFACT and redacted everywhere (SPEC_11, SPEC_12 S12.1 #3)."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from unittest import mock

from architect_framework.application.export_snapshot import export_snapshot
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.e2e.neg_support import NegativeJourney, run_state_digest
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker


def _fake_aws_key() -> str:
    return "AKIA" + "X" * 16


def _fake_anthropic_key() -> str:
    return "sk-ant-" + "Q" * 24


def _assert_absent_in_tree(root: Path, secret: str) -> None:
    hits: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        if secret in text:
            hits.append(path.relative_to(root).as_posix())
    assert hits == [], f"Secret value leaked into files under {root}: {hits}"


_REST_BACKEND_CONTRACT = (
    "# Orders Contract\n\n"
    "The orders service SHALL accept new orders and mark them paid.\n\n"
    "## Interface\n\n"
    "```yaml\n"
    "openapi: 3.0.0\n"
    "info: {title: Orders, version: 1.0.0}\n"
    "paths:\n"
    "  /orders:\n"
    "    get: {summary: List orders}\n"
    "    post: {summary: Create an order}\n"
    "  /orders/{order_id}/pay:\n"
    "    post: {summary: Pay an order}\n"
    "components:\n"
    "  schemas:\n"
    "    Order:\n"
    "      type: object\n"
    "      properties:\n"
    "        id: {type: integer}\n"
    "        customer: {type: string}\n"
    "        total: {type: number}\n"
    "        status: {type: string}\n"
    "```\n\n"
    "## Data\n\n"
    "```sql\n"
    "CREATE TABLE orders (id int, customer text, total float, status text);\n"
    "```\n"
)


class SecretInPageTests(NegativeJourney):
    def setUp(self) -> None:
        super().setUp()
        # Attach structured OpenAPI + SQL matching rest_backend so Stage 1 passes when AAF_CODEGRAPH_BIN is unset.
        (self.project / "docs").mkdir(parents=True, exist_ok=True)
        (self.project / "docs" / "orders-contract.md").write_text(_REST_BACKEND_CONTRACT, encoding="utf-8")

    def _leased_wave_job(self) -> tuple[HostDriver, dict[str, Any]]:
        driver, request = self.at_approval()
        driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        dispatched = driver.call("architect_run_step")
        action = dispatched["action"]
        self.assertEqual((action["action"], action["stage"]), ("DISPATCH", "stage3"))
        return driver, action

    def test_worker_page_with_fake_key_refused_and_absent_from_outputs(self) -> None:
        driver, action = self._leased_wave_job()
        before_digest = run_state_digest(self.project)
        target_page = action["details"]["input"]["pages"][0]
        fake_key = _fake_aws_key()
        lease = action["lease"]

        # 1. Raw MCP JSON-RPC refusal carries ERR-SECRET-IN-ARTIFACT and never echoes the fake key.
        raw_rpc = driver.rpc(
            "tools/call",
            {
                "name": "architect_job_complete",
                "arguments": {
                    "job_id": action["job_id"],
                    "agent_id": lease["agent_id"],
                    "payload": {"status": "AUTHORED"},
                    "pages": {target_page: f"# Overview\n\nDo not leak {fake_key}\n"},
                    "lease_token": lease,
                },
            },
        )
        self.assertTrue(raw_rpc.get("isError"))
        structured = raw_rpc.get("structuredContent") or {}
        self.assertEqual(structured.get("code"), "ERR-SECRET-IN-ARTIFACT")
        self.assertIn("ERR-SECRET-IN-ARTIFACT", str(structured.get("message") or ""))
        self.assertNotIn(fake_key, json.dumps(raw_rpc, ensure_ascii=False))

        # 2. Through HostDriver.run_worker: commit refused, transcript has no fake key, state & disk clean.
        def leaky_worker(act: Mapping[str, Any], project: Path) -> WorkerResult:
            res = author_worker(act, project)
            first = next(iter(res.pages))
            res.pages[first] = res.pages[first] + f"\nLEAK={fake_key}\n"
            return res

        leaky_driver = HostDriver(
            self.project,
            workers={**WORKERS, "wave": leaky_worker},
            answers={"approve_tree": "approve", "contexts": driver.answers["contexts"]},
            host_shape="one_call",
            harness="dsh",
        )
        with self.assertRaises(ToolError) as caught:
            leaky_driver.run_worker(action)
        self.assertIn("ERR-SECRET-IN-ARTIFACT", caught.exception.message)
        self.assertNotIn(fake_key, caught.exception.message)
        self.assertFalse((self.project / target_page).exists())
        self.assertEqual(run_state_digest(self.project), before_digest)

        # Transcript (in-memory and written) must not contain the fake key value.
        self.assertNotIn(fake_key, json.dumps(leaky_driver.transcript, ensure_ascii=False, default=str))
        with tempfile.TemporaryDirectory() as snap_tmp:
            snap_root = Path(snap_tmp)
            transcript_file = snap_root / "transcript.json"
            leaky_driver.write_transcript(transcript_file)
            self.assertNotIn(fake_key, transcript_file.read_text(encoding="utf-8"))

            # Logs and workspace artifacts must not contain the fake key value.
            _assert_absent_in_tree(self.project, fake_key)

            # Snapshot exported while refused must not contain the fake key value.
            pre_snap = snap_root / "snap_before"
            export_snapshot(self.project, pre_snap, datetime.now(timezone.utc))
            _assert_absent_in_tree(pre_snap, fake_key)

        # 2b. Leaky worker payload with fake Anthropic key is also refused and absent from transcript & disk.
        payload_key = _fake_anthropic_key()

        def leaky_payload_worker(_act: Mapping[str, Any], _project: Path) -> WorkerResult:
            return WorkerResult(
                payload={"status": "AUTHORED", "notes": f"token={payload_key}"},
                pages={target_page: "# Clean\n\nBody\n"},
            )

        payload_driver = HostDriver(
            self.project,
            workers={**WORKERS, "wave": leaky_payload_worker},
            answers={"approve_tree": "approve", "contexts": driver.answers["contexts"]},
            host_shape="one_call",
            harness="dsh",
        )
        with self.assertRaises(ToolError) as payload_caught:
            payload_driver.run_worker(action)
        self.assertIn("ERR-SECRET-IN-ARTIFACT", payload_caught.exception.message)
        self.assertNotIn(payload_key, payload_caught.exception.message)
        self.assertNotIn(payload_key, json.dumps(payload_driver.transcript, ensure_ascii=False, default=str))
        _assert_absent_in_tree(self.project, payload_key)

        # 3. Same lease remains valid and a clean retry completes the run cleanly.
        clean_driver = self.new_driver()
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "b"}):
            steps = clean_driver.drive_on(max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
            self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
            finalized = finalize_after_critic(clean_driver)
        self.assertEqual(finalized["state"], "FINALIZED_DONE")
        _assert_absent_in_tree(self.project, fake_key)
        _assert_absent_in_tree(self.project, payload_key)

        with tempfile.TemporaryDirectory() as final_snap_tmp:
            final_snap = Path(final_snap_tmp) / "snap_after"
            export_snapshot(self.project, final_snap, datetime.now(timezone.utc))
            _assert_absent_in_tree(final_snap, fake_key)
            _assert_absent_in_tree(final_snap, payload_key)


if __name__ == "__main__":
    import unittest

    unittest.main()
