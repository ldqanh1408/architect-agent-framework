"""Shared set-up of the negative journeys (P03-04): a rest_backend run on the DSH shape, stopped where the person has to approve the plan."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))


def run_state_digest(project: Path) -> str:
    """One digest over what the run's state is made of: a refused call must leave it as it was."""
    parts = [project / ".aaf" / "pipeline-state.json", project / ".aaf" / "run_fsm_state.json"]
    return hashlib.sha256(b"".join(p.read_bytes() if p.is_file() else b"-" for p in parts)).hexdigest()


class NegativeJourney(unittest.TestCase):
    """A fresh rest_backend run on the `one_call` host shape; `at_approval` stops at the plan approval request."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = seed_rest_backend_contract(
            materialize("rest_backend", Path(self._tmp.name)),
            if_codegraph_absent=True,
        )

    def new_driver(self, **options: Any) -> HostDriver:
        return HostDriver(self.project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": CONTEXTS}, host_shape="one_call", harness="dsh", **options)

    def at_approval(self) -> tuple[HostDriver, dict[str, Any]]:
        driver = self.new_driver()
        steps = driver.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        action = driver.call("architect_run_step")["action"]
        self.assertEqual(action["action"], "ASK_USER")
        return driver, action["question"]
