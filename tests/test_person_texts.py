"""M12-10, M12-11: what the run asks and says to a person comes from contracts, and a CLI step names the host command."""

from __future__ import annotations

import copy
import re
import tempfile
from pathlib import Path

import yaml

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.application.recovery import recovery_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parents[1]
REPO = ContractRepository(ROOT)
FSM_DOC = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
APP = ROOT / "architect_framework" / "application"
SERVICES = [APP / "orchestrator.py", APP / "run_service.py", APP / "stages" / "gates.py"]


def test_no_question_text_is_written_in_the_leader_or_the_run_service() -> None:
    for path in SERVICES:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r'"prompt":\s*"', text), path.name
        for sentence in FSM_DOC["prompts"].values():
            assert sentence not in text, (path.name, sentence)


def test_changing_a_prompt_in_a_fixture_contract_changes_the_question_the_person_sees() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        contracts = Path(tmp) / "contracts"
        contracts.mkdir()
        doc = copy.deepcopy(FSM_DOC)
        doc["prompts"]["clarify"] = "Tell me what the system must never do."
        (contracts / "pipeline-fsm.yml").write_text(yaml.safe_dump(doc), encoding="utf-8")
        fsm = RunFSM(contracts, Path(tmp) / "ws")
        for target in ("STAGE0_PROBING", "STAGE0_AWAITING_CLARIFICATION"):
            fsm.transition_to(target, "t", expected_version=fsm.state_version)
        envelope = UltraThinLeader(fsm).step(None)
        assert envelope.action == "ASK_USER" and envelope.question["prompt_intent"] == "Tell me what the system must never do."


def test_a_job_only_a_host_can_dispatch_names_the_catalog_code_and_the_host_command() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        server = ArchitectMcpServer(tmp, reviewer_rail=False)
        job = {"stage": "stage0", "job_id": "j-1", "target_agent": "a", "write_scopes": [], "prompt": "p"}
        envelope = server.run_service.job_envelope(job, {})
        assert envelope.action == "WAIT" and envelope.details["code"] == "ERR-HOST-REQUIRED"
    entry = recovery_for(REPO, "ERR-HOST-REQUIRED")
    assert "/architect-design" in entry["next_action"] and entry["cause"]["category"] == "pipeline"


def test_the_execution_paths_document_states_the_limit() -> None:
    text = (ROOT / "docs" / "operator" / "RECOVERY.md").read_text(encoding="utf-8")
    assert "ERR-HOST-REQUIRED" in text and "/architect-design" in text
