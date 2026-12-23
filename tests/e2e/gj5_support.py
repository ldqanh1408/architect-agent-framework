"""GJ-5 support (SPEC_11 S11.3, tier T2): one scripted run observed through MCP and the CLI.

``journey`` drives a sample project with the HostDriver and snapshots the workspace at every point the host is told
something. ``observe_all`` then reads one snapshot through the two v1 surfaces: the MCP tools (a fresh in-process server)
and the CLI (a real ``scripts/architect_runtime.py`` process, JSON on stdout). The ``step`` operation mutates, so it
runs on its own copies of a snapshot, never on the snapshot.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.state_seal import StateSealManager
from architect_framework.interfaces.cli.main import build_server
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "architect_runtime.py"
SAMPLES = ("rest_backend", "documents_only_brief")


@contextmanager
def _with_key_store(key_store: Path | None) -> Iterator[None]:
    if key_store is None:
        yield
        return
    prev = os.environ.get("AAF_KEY_STORE")
    os.environ["AAF_KEY_STORE"] = str(key_store)
    KeyProvider.reset()
    try:
        yield
    finally:
        KeyProvider.reset()
        if prev is None:
            os.environ.pop("AAF_KEY_STORE", None)
        else:
            os.environ["AAF_KEY_STORE"] = prev


def contexts_of(sample: str) -> str:
    return scripted_contexts(next(p for p in load_corpus() if p.id == sample))


def cli_json(project: Path, *argv: str, key_store: Path | None = None) -> tuple[int, dict[str, Any]]:
    """Run the CLI as a real process; exactly one JSON document on stdout."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if key_store is not None:
        env["AAF_KEY_STORE"] = str(key_store)
    done = subprocess.run(
        [sys.executable, str(CLI), "--workspace", str(project), *argv],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        cwd=str(ROOT),
        env=env,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def aaf_tree(project: Path) -> dict[str, str]:
    root = project / ".aaf"
    return {
        p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def disk_json(project: Path, rel: str) -> Any:
    path = project / ".aaf" / rel
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


@dataclass
class Checkpoint:
    label: str
    state: str
    told: dict[str, Any]  # the envelope the host was handed at this point
    snapshot: Path
    facts: dict[str, Any] = field(default_factory=dict)
    live_path: Path | None = None
    key_store: Path | None = None


def _snapshot(project: Path, base: Path, tag: str) -> Path:
    target = base / f"s{tag}"
    shutil.copytree(project, target)
    StateSealManager(target).release_run_lock()
    return target


def _restore(snapshot: Path, target: Path) -> Path:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(snapshot, target)
    return target


def journey(sample: str, base: Path, *, through_finalize: bool = True) -> list[Checkpoint]:
    """Drive ``sample`` to FINALIZED_DONE, snapshotting each envelope the host is told (before it responds)."""
    key_store = base / "ks"
    project = materialize(sample, base / "l")
    answers = {"approve_tree": "approve", "contexts": contexts_of(sample)}
    points: list[Checkpoint] = []

    def mark(response: dict[str, Any]) -> None:
        action = response.get("action") or {}
        idx = len(points)
        label = f"{idx:02d}-{response['state']}-{action.get('action')}"
        points.append(
            Checkpoint(label, response["state"], response, _snapshot(project, base, f"{idx:02d}"), live_path=project, key_store=key_store)
        )

    with _with_key_store(key_store):
        driver = HostDriver(
            project,
            server=build_server("mcp", project, harness="dsh"),
            workers={**WORKERS, "review": critic_worker()},
            answers=answers,
        )
        response = driver.call("architect_run_start", goal="document this project", profile="standard")
        mark(response)
        for _ in range(30):
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            driver.respond(response["action"])
            response = driver.call("architect_run_step")
            mark(response)
        leased = driver.call("architect_run_step")  # Stage 4: the critic job is dispatched under a lease
        mark(leased)
        driver.run_worker(leased["action"])
        after_critic = driver.call("architect_run_step")
        mark(after_critic)
        if through_finalize:
            final = driver.call("architect_run_finalize")
            points.append(
                Checkpoint(
                    f"{len(points):02d}-FINALIZED_DONE",
                    final["state"],
                    final,
                    _snapshot(project, base, "fn"),
                    live_path=project,
                    key_store=key_store,
                )
            )
    return points


def mcp_call(project: Path, tool: str, *, key_store: Path | None = None, **arguments: Any) -> dict[str, Any]:
    """A fresh MCP server (the binding a host starts) over ``project``, one public tool call."""
    with _with_key_store(key_store):
        if key_store is not None:
            return HostDriver(project, server=build_server("mcp", project)).call(tool, **arguments)
        return HostDriver(project, harness=None).call(tool, **arguments)


def copy_of(snapshot: Path, base: Path, name: str) -> Path:
    target = base / name
    shutil.copytree(snapshot, target)
    return target


def observe_all(point: Checkpoint, base: Path) -> dict[str, Any]:
    """Read one snapshot through MCP and the CLI, plus the step answer of MCP and CLI on identical workspace paths."""
    snap = point.snapshot
    ks = point.key_store
    step_target = point.live_path or (base / f"w{snap.name}")
    facts: dict[str, Any] = {
        "mcp_observe": mcp_call(snap, "architect_runs_observe", key_store=ks),
    }
    facts["cli_observe_code"], facts["cli_observe"] = cli_json(snap, "observe", key_store=ks)
    try:
        facts["mcp_step"] = mcp_call(_restore(snap, step_target), "architect_run_step", key_store=ks)
    except ToolError as error:
        facts["mcp_step"] = {"status": "ERROR", "code": error.message}
    facts["cli_step_code"], facts["cli_step"] = cli_json(_restore(snap, step_target), "step", key_store=ks)
    if (snap / ".aaf" / "completion-receipt.json").is_file():
        facts["cli_verify_code"], facts["cli_verify"] = cli_json(_restore(snap, step_target), "verify", key_store=ks)
    point.facts = facts
    return facts


# -- facts both surfaces (CLI and MCP) must agree on ----------------------------------------------------------------

STAGE_FILES = {
    "stage0": (".aaf/source-inventory.json", ".aaf/source-snapshot.json", ".aaf/project-passport.json"),
    "stage1": (
        ".aaf/source-units.json",
        ".aaf/harvest-demand.json",
        ".aaf/canonical-architecture-ledger.json",
        ".aaf/coverage-ledger.json",
        ".aaf/harvest-audit-report.json",
    ),
    "stage2": (".aaf/tree-preview.json",),
    "stage4": (".aaf/completion-receipt.json",),
}


def artifact_exists(observe: dict[str, Any]) -> dict[str, bool]:
    entries = [e for group in observe["artifacts"]["stage_artifacts"].values() for e in group]
    return {e["path"]: bool(e["exists"]) for e in entries}


def stage_present(observe: dict[str, Any]) -> dict[str, bool]:
    """Which stages left artifacts, read from the stage-artifact facts of ``architect_runs_observe``."""
    exists = artifact_exists(observe)
    present = {stage: all(exists[p] for p in paths) for stage, paths in STAGE_FILES.items()}
    present["stage3"] = exists[".aaf/waves/"] and exists[".aaf/jobs/"]
    return present


def next_action_kind(response: dict[str, Any]) -> str | None:
    """CLI says WAIT where MCP says DISPATCH: the same dispatch, only the lease differs (D-08)."""
    kind = (response.get("action") or {}).get("action")
    return "DISPATCH" if kind == "WAIT" else kind  # type: ignore[no-any-return]


def per_point(check: Callable[[Any, Checkpoint], None]) -> Callable[[Any], None]:
    """Turn ``check(self, point)`` into a test that runs it at every checkpoint, each in its own subTest."""

    def test(self: Any) -> None:
        for point in self.points:
            with self.subTest(sample=self.sample, point=point.label):
                check(self, point)

    test.__name__ = check.__name__
    return test


class ParityChecks:
    """CLI vs MCP parity assertions over ``self.points``; mixed into one TestCase per sample project."""

    points: list[Checkpoint]

    def test_the_journey_visits_every_stage_and_the_end(self) -> None:
        states = [p.state for p in self.points]
        for needed in (
            "STAGE0_AWAITING_CLARIFICATION",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
            "STAGE4_VERIFICATION_AND_JEV",
            "FINALIZED_DONE",
        ):
            self.assertIn(needed, states)  # type: ignore[attr-defined]

    @per_point
    def test_fsm_state_version_and_legal_next_states_are_the_same_on_mcp_and_cli(self, p: Checkpoint) -> None:
        eq = self.assertEqual  # type: ignore[attr-defined]
        f = p.facts
        mcp, cli = f["mcp_observe"], f["cli_observe"]
        eq(f["cli_observe_code"], 0)
        eq(mcp, cli)  # the whole observe answer, not a selection
        eq(mcp["current_state"], p.state)
        self.assertIsInstance(mcp.get("user_view"), dict)  # type: ignore[attr-defined]
        eq(mcp["user_view"], cli["user_view"])

    @per_point
    def test_the_next_action_of_mcp_and_cli_is_the_same(self, p: Checkpoint) -> None:
        eq = self.assertEqual  # type: ignore[attr-defined]
        f = p.facts
        mcp_step, cli_step = f["mcp_step"], f["cli_step"]
        eq(
            (mcp_step["state"], next_action_kind(mcp_step), (mcp_step.get("action") or {}).get("job_id")),
            (cli_step["state"], next_action_kind(cli_step), (cli_step.get("action") or {}).get("job_id")),
        )
        mcp_q = dict((mcp_step.get("action") or {}).get("question") or {})
        cli_q = dict((cli_step.get("action") or {}).get("question") or {})
        for dynamic_key in ("request_id", "created_at", "opened_at", "expires_at", "idempotency_key"):
            mcp_q.pop(dynamic_key, None)
            cli_q.pop(dynamic_key, None)
        eq(mcp_q, cli_q)
        question = (mcp_step.get("action") or {}).get("question") or {}
        if question.get("question_id") == "approve_tree":
            eq(question.get("type"), "APPROVAL")
            self.assertIn("approve", [o["option_id"] for o in question.get("options") or []])  # type: ignore[attr-defined]

    @per_point
    def test_stage_statuses_and_artifacts_are_the_same_on_mcp_and_cli(self, p: Checkpoint) -> None:
        eq = self.assertEqual  # type: ignore[attr-defined]
        f = p.facts
        present = stage_present(f["mcp_observe"])
        eq(present, stage_present(f["cli_observe"]))
        eq(f["mcp_observe"]["artifacts"].get("last_execution"), f["cli_observe"]["artifacts"].get("last_execution"))
        preview = disk_json(p.snapshot, "tree-preview.json")
        eq(preview is not None, artifact_exists(f["mcp_observe"])[".aaf/tree-preview.json"])
        if preview is not None:
            sha = hashlib.sha256((p.snapshot / ".aaf" / "tree-preview.json").read_bytes()).hexdigest()
            for observed in (f["mcp_observe"], f["cli_observe"]):
                entry = next(
                    e for e in observed["artifacts"]["stage_artifacts"]["stage2"] if e["path"].endswith("tree-preview.json")
                )
                eq(entry["sha256"], sha)
            self.assertIsInstance(preview.get("approved"), bool)  # type: ignore[attr-defined]

    @per_point
    def test_completion_receipt_and_cli_verify_agree_with_observed_state(self, p: Checkpoint) -> None:
        eq = self.assertEqual  # type: ignore[attr-defined]
        f = p.facts
        receipt = disk_json(p.snapshot, "completion-receipt.json")
        for observed in (f["mcp_observe"], f["cli_observe"]):
            eq(artifact_exists(observed)[".aaf/completion-receipt.json"], receipt is not None)
        if receipt is None:
            return
        eq(receipt["receipt_id"], p.told["receipt_id"])
        eq(receipt["core_assurance"], p.told["core_assurance"])
        eq(f["cli_verify_code"], 0)
        eq(f["cli_verify"]["receipt"]["status"], "VERIFIED")
        eq(f["cli_verify"]["gate"]["status"], "PASS")
