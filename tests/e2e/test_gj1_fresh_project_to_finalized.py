"""GJ-1: a fresh project goes to FINALIZED_DONE through the public MCP tools only (task M1-10, tier T2).

The host is scripted (``tests/e2e/host_driver.py``): reviewer, auditor and page author are scripted workers
that run under the leases the server hands out; the human approves with a real signature under a test trust
root. Nothing in the product is patched. The workspace starts with no ``.aaf`` and every artifact is made by
the runtime.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, WorkerResult
from tests.e2e.projects import PROJECT_NAMES, materialize
from tests.e2e.test_decision_ladder_flow import verdict_worker
from tests.e2e.test_stage1_audit_flow import ORDERS, audit_worker

SECTIONS = (
    "Purpose",
    "Scope",
    "Context",
    "Responsibilities",
    "Interfaces",
    "Data",
    "Behaviour",
    "Quality",
    "Risks",
    "Sources",
)

_TOPIC_WORDS = (
    "ingress", "quorum", "snapshot", "dispatch", "throttle", "circuit", "replica", "topology",
    "partition", "codec", "backoff", "gateway", "horizon", "conduit", "lattice", "sentinel",
    "relay", "broker", "archive", "vector", "stream", "beacon", "signal", "cursor",
    "buffer", "channel", "worker", "scheduler", "pipeline", "adapter", "registry", "validator",
)


def _section_prose(path: str, title: str) -> str:
    """Deterministic per-(path, section) prose so distinct pages stay well below DTG-08's 0.85 threshold."""
    d = hashlib.sha256(f"{path}:{title}".encode("utf-8")).digest()
    words = [_TOPIC_WORDS[(b + idx * 7) % len(_TOPIC_WORDS)] for idx, b in enumerate(d[:10])]
    tag_a = "".join(chr(97 + b % 26) for b in d[10:16])
    tag_b = "".join(chr(97 + b % 26) for b in d[16:22])
    return (
        f"Component {tag_a} governs {words[0]} {words[1]} transitions across {words[2]} {words[3]} boundaries for {path}. "
        f"Policy {tag_b} coordinates {words[4]} {words[5]} checks, {words[6]} {words[7]} isolation, and {words[8]} {words[9]} recovery."
    )


def author_worker(action: Mapping[str, Any], project: Path) -> WorkerResult:
    """A scripted page author: one page per planned path, each carrying the clauses of the harvest ledger."""
    job_input = action["details"]["input"]
    ledger = json.loads((project / job_input["ledger"]).read_text(encoding="utf-8"))
    clauses = ledger["normative_clauses"]
    evidence = "\n".join(f"- {c['clause_id']}: {c['summary']}" for c in clauses)
    pages = {}
    for index, path in enumerate(job_input["pages"]):
        sections = [
            f"## {n}. {title}\n\n{_section_prose(path, title)}\n"
            for n, title in enumerate(SECTIONS, 1)
        ]
        pages[path] = f"# Page {index}: {path}\n\n" + "\n".join(sections) + f"\n### Evidence\n\n{evidence}\n"
    return WorkerResult(
        pages=pages, payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(pages)}
    )


WORKERS = {"decide": verdict_worker(), "audit": audit_worker(), "wave": author_worker, "review": critic_worker()}


def tree_of(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class Gj1Base(unittest.TestCase):
    host_shape: str | None = None  # P03-02: which host takes the jobs; None keeps the plain driver
    contexts = "orders"  # M2-04: the person confirms the bounded contexts; the ORDERS document project has one

    def answers(self) -> dict[str, str]:
        return {"approve_tree": "approve", "contexts": self.contexts}

    def make_project(self) -> Path:
        raise NotImplementedError

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = self.make_project()
        self.before = tree_of(self.project)

    def run_journey(self) -> tuple[HostDriver, list[Any]]:
        driver = HostDriver(self.project, workers=WORKERS, answers=self.answers(), host_shape=self.host_shape)
        steps = driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        return driver, steps


class DocumentedProjectJourneyTests(Gj1Base):
    def make_project(self) -> Path:
        root = Path(self._tmp.name) / "orders"
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        return root

    def test_a_fresh_project_reaches_finalized_done_with_a_verified_receipt(self) -> None:
        self.assertFalse((self.project / ".aaf").exists())
        driver, steps = self.run_journey()
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self.assertEqual(finalized["core_assurance"], "PASS")
        self.assertTrue(finalized["receipt_id"] and finalized["seal_signature"], finalized)
        self.assertIn("FINALIZED_DONE", json.dumps(driver.call("architect_runs_observe")))

    def test_the_run_visits_every_stage_in_order(self) -> None:
        _, steps = self.run_journey()
        order = []
        for step in steps:
            if step.state not in order:
                order.append(step.state)
        self.assertEqual(
            order,
            [
                "STAGE0_PROBING",
                "STAGE0_AWAITING_CLARIFICATION",  # M2-04: the contexts question is part of the journey
                "STAGE1_HARVESTING",
                "STAGE2_TREE_PROPOSED",
                "STAGE2_AWAITING_TREE_APPROVAL",
                "STAGE3_WAVE_AUTHORING",
                "STAGE4_VERIFICATION_AND_JEV",
            ],
        )

    def test_every_artifact_was_produced_by_the_runtime(self) -> None:
        driver, _ = self.run_journey()
        finalize_after_critic(driver)
        after = tree_of(self.project)
        changed = {p for p in after if self.before.get(p) != after[p]}
        outside = {
            p
            for p in changed
            if not p.startswith((".aaf/", "architecture/")) and p not in (".gitignore", "COMPLETION-STATUS.md")
        }
        self.assertEqual(
            outside,
            set(),
            "the run must only write under .aaf/, architecture/, the completion status and the .gitignore entry",
        )
        committed = sum(
            t["response"]["pages_committed"]
            for t in driver.transcript
            if t["tool"] == "architect_job_complete" and not t["is_error"]
        )
        pages = [p for p in after if p.startswith("architecture/") and p != "architecture/RUN-REPORT.md"]
        self.assertIn("architecture/RUN-REPORT.md", after)
        self.assertEqual(len(pages), committed, "each page came through a leased job_complete")
        self.assertTrue(pages)

    def test_stage3_does_not_advance_while_no_page_was_authored(self) -> None:
        idle = {**WORKERS, "wave": lambda action, project: WorkerResult()}
        driver = HostDriver(self.project, workers=idle, answers=self.answers())
        with self.assertRaises(DriverError):
            driver.drive(goal="document this project", max_steps=14, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        again = driver.call("architect_run_step")
        self.assertEqual((again["state"], again["action"]["job_id"]), ("STAGE3_WAVE_AUTHORING", "wave:batch_1"))
        self.assertTrue(again["action"]["lease"])
        self.assertFalse((self.project / "architecture").exists())

    def test_starting_again_changes_nothing_the_first_start_wrote(self) -> None:
        driver = HostDriver(self.project, workers=WORKERS)
        driver.call("architect_run_start", goal="document this project")
        first = tree_of(self.project)
        again = HostDriver(self.project, workers=WORKERS)
        again.call("architect_run_start", goal="document this project")
        second = tree_of(self.project)
        identity = [
            p for p in first if p.startswith(".aaf/") and ("identity" in p or "config" in p) or p == ".gitignore"
        ]
        self.assertTrue(identity)
        self.assertEqual({p: first[p] for p in identity}, {p: second[p] for p in identity})


def _shape_case(shape: str) -> type[DocumentedProjectJourneyTests]:
    class Case(DocumentedProjectJourneyTests):
        host_shape = shape

        def test_every_worker_job_went_through_the_hosts_own_call(self) -> None:
            driver, _ = self.run_journey()
            tool = {"per_job": "Task", "one_call": "workflow"}[shape]
            jobs = [t for t in driver.transcript if t["tool"] == "architect_job_complete" and not t["is_error"]]
            self.assertTrue(driver.host_calls and {name for name, _ in driver.host_calls} == {tool})
            self.assertEqual(len(driver.host_calls), len(jobs))

    Case.__name__ = Case.__qualname__ = f"DocumentedProject_{shape}_JourneyTests"
    return Case


for _shape in ("per_job", "one_call"):
    globals()[f"DocumentedProject_{_shape}_JourneyTests"] = _shape_case(_shape)


def _sample_case(name: str) -> type[Gj1Base]:
    class Case(Gj1Base):
        contexts = scripted_contexts(
            next(p for p in load_corpus() if p.id == name)
        )  # the labelled contexts of the sample

        def make_project(self) -> Path:
            return materialize(name, Path(self._tmp.name))

        def test_the_sample_reaches_stage4(self) -> None:
            _, steps = self.run_journey()
            self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV", [s.state for s in steps][-3:])

    Case.__name__ = Case.__qualname__ = f"Sample_{name}_JourneyTests"
    return Case


for _name in PROJECT_NAMES:
    globals()[f"Sample_{_name}_JourneyTests"] = _sample_case(_name)

if __name__ == "__main__":
    unittest.main()
