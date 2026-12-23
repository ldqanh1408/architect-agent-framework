"""The four scripted journeys whose envelopes are kept as golden files (task M10-09).

Each function plays one journey through the public tools with the hermetic host driver and returns the driver
transcript. The steps are the ones the journey tests (``test_gj1`` ... ``test_gj6``) already take.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, ToolError
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS, drive_to_wave, make_project
from tests.e2e.test_gj6_change_and_reverify import CHANGED, SAMPLE, stable_author
from tests.e2e.test_stage1_audit_flow import ORDERS

Transcript = list[dict[str, Any]]
WEAK = "Notes for later: lunch is at noon.\n"
STOP = ("STAGE4_VERIFICATION_AND_JEV",)


def _orders_project(tmp: str) -> Path:
    root = Path(tmp) / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return root


def gj1(tmp: str) -> Transcript:
    """A fresh project goes to FINALIZED_DONE."""
    driver = HostDriver(_orders_project(tmp), workers=WORKERS, answers=ANSWERS)
    driver.drive(goal="document this project", max_steps=30, stop_states=STOP)
    finalize_after_critic(driver)
    return driver.transcript


def _follow_to_finalized(driver: HostDriver, response: Mapping[str, Any]) -> None:
    for _ in range(14):
        action = response["action"]
        if action["action"] == "FINALIZE":
            driver.call("architect_run_finalize")
            return
        driver.respond(action)
        response = driver.call("architect_run_step")
    raise DriverError("the run did not finish")


def gj3(tmp: str) -> Transcript:
    """A run blocked at Stage 1 names its cause, is refused a plain step, and continues after the fix."""
    root = Path(tmp) / "notes"
    (root / "docs").mkdir(parents=True)
    source = root / "docs" / "notes.md"
    source.write_text(WEAK, encoding="utf-8")
    driver = HostDriver(root, workers=WORKERS, answers={**ANSWERS, "UNK-STAGE0-STRUCTURE": "single notes document"})
    driver.drive(goal="document this project", max_steps=14, stop_states=STOP)
    source.write_text(ORDERS, encoding="utf-8")
    driver.call("architect_run_step")  # blocked: nothing happens until the person says the cause is fixed
    _follow_to_finalized(driver, driver.call("architect_run_step", rerun=True))
    return driver.transcript


def gj4(tmp: str) -> Transcript:
    """A process killed during Stage 3 is resumed by a new one; the dead worker's lease is refused."""
    project = make_project(tmp)
    dead, action = drive_to_wave(project)
    dead_lease = action["lease"]
    resumed = HostDriver(project, workers=WORKERS, answers=ANSWERS)
    again = resumed.call("architect_run_step")
    try:
        resumed.call(
            "architect_job_complete",
            job_id=again["action"]["job_id"],
            agent_id=dead_lease["agent_id"],
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": []},
            lease_token=dead_lease,
        )
    except ToolError:
        pass  # the refusal is part of the golden record
    for _ in range(8):
        response = resumed.call("architect_run_step")
        if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
            finalize_after_critic(resumed)
            break
        resumed.respond(response["action"])
    return dead.transcript + resumed.transcript


def gj6(tmp: str) -> Transcript:
    """A source changes after finalization; drift is detected, impacted work reopens, the run is signed again."""
    project = materialize(SAMPLE, Path(tmp))
    contexts = scripted_contexts(next(p for p in load_corpus() if p.id == SAMPLE))
    workers = {**WORKERS, "wave": stable_author, "review": critic_worker()}
    driver = HostDriver(project, workers=workers, answers={"approve_tree": "approve", "contexts": contexts})
    driver.drive(goal="document this project", max_steps=30, stop_states=STOP)
    finalize_after_critic(driver)
    source = project / CHANGED
    source.write_text(
        source.read_text(encoding="utf-8").replace('default="created"', 'default="pending"'), encoding="utf-8"
    )
    for action in ("detect", "impact", "reopen_change"):
        driver.call("architect_runs_control", action=action)
    for _ in range(12):
        step = driver.call("architect_run_step")
        if step["state"] == "STAGE4_VERIFICATION_AND_JEV":
            break
        driver.respond(step["action"])
    finalize_after_critic(driver)
    return driver.transcript


SCENARIOS: dict[str, Callable[[str], Transcript]] = {"gj1": gj1, "gj3": gj3, "gj4": gj4, "gj6": gj6}


def play(name: str) -> Transcript:
    with tempfile.TemporaryDirectory() as tmp:
        return SCENARIOS[name](tmp)
