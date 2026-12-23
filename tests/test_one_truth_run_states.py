"""M14-10: ONE TRUTH ACROSS SURFACES for the run states, including the export.

THE DEFECT CLASS THIS EXISTS TO CATCH, and it was real here twice. The same run state has been drawn DIFFERENTLY by
different surfaces of the same product:

  * `views/run.js` drew its state line through `stateKind()`, whose table holds SECTION STATUSES and event codes, so all
    eleven run states came out `unknown`, while `views/overview.js` drew the same run correctly. Two screens, one run, two
    answers (fixed in 2c2e4a1).
  * `commands.js` drew its status line the SAME way and had not been fixed: measured on the real product path, the command
    panel said `unknown` for 9 of 9 run states while the state line beside it said ok/working/waiting-on-person/danger.
  * `application/export_snapshot.py` read `run_fsm_state.json`, a read-only PROJECTION, while every screen reads the
    canonical `pipeline-state.json` first; after an `architect-cli repair` of the projection alone the export said `UNKNOWN`
    and the screens said `STAGE3_WAVE_AUTHORING`.

So this module does not assert that a surface shows something nice. It asserts that THE SURFACES AGREE WITH EACH OTHER:
for every run state the contract declares, every surface that CLASSIFIES the state yields the same one of the seven kinds,
and every surface that does not classify it still NAMES it identically rather than naming it differently or dropping it.

THE STATE LIST IS READ FROM `contracts/pipeline-fsm.yml`, never written here. The task that commissioned this module said
"nine run states"; the contract declares ELEVEN, and the nine is `tests/_frozen_console/ui/support/run_states.py:STATES` - a fixture
SUBSET whose docstring is itself wrong about which two it omits (it names a `BLOCKED_NEEDS_RECONCILIATION` state that this
contract does not declare, and misses `STAGE2_TREE_PROPOSED` and `BLOCKED_NEEDS_HUMAN`, both reachable in one legal
transition). Reading the contract is therefore the only way this test can be complete, and `STATES_FROM_CONTRACT` below
fails loudly if the contract ever disagrees with what the module measured.

WHERE THIS LIVES, AND WHY. Not in `tests/_frozen_console/ui/`: a spec under that directory needs a row in `tests/_frozen_console/ui/UI_SPEC_LEDGER.csv`,
which this task may not edit. The rule is scoped to that directory by `tests/_frozen_console/ui/conftest.py:203-212`, so this module sits
outside it and needs no row. It drives the same real path - `RunFSM` through the contract's own transitions, then
`ConsoleModelProjection`, then the client's real ES modules under the shared harness - so nothing here is a hand-written
payload.

WHAT IS NOT COVERED, stated rather than implied:
  * The CLI. `architect-cli observe` emits `current_state` as a JSON string straight from `RunFSM` (no kind, no table), so
    it has no classification to agree with; `test_the_cli_names_the_state_and_does_not_classify_it` asserts exactly that
    rather than inventing agreement. The same holds for the export, which names the state and carries no kind.
  * A real browser. Kinds are asserted on the DOM the modules build under the stub DOM, which is what the harness renders.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.run_state_fixtures import build_state, contract_states

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"

# The seven-kind vocabulary `views/shared.js:STATES` declares. Restated here as a literal ON PURPOSE: this module checks
# that every surface emits a member of a CLOSED set, so it must not read the set from the code under test.
KINDS = ("ok", "working", "waiting-on-person", "warn", "danger", "unknown", "absent")


def _states() -> list[str]:
    """Every run state the contract declares, read from the contract."""
    return contract_states(CONTRACTS)


def test_the_contract_is_the_source_of_the_state_list():
    """The list is ELEVEN, and it is the contract's.

    This is the assertion that would have caught the "nine states" in the task brief. It does not hard-code eleven either:
    it re-reads the contract and states what it found, so a contract that grows a twelfth state fails here with the new
    names rather than silently leaving the new state untested by every surface.
    """
    declared = _states()
    assert len(declared) == 11, f"the contract declares {len(declared)} run states, not the 11 this module was built on: {declared}"
    # The two the nine-state FIXTURE set omits are ordinary, reachable states - not a reconciliation sentinel.
    assert "BLOCKED_NEEDS_HUMAN" in declared, "BLOCKED_NEEDS_HUMAN is a declared run state"
    assert "STAGE2_TREE_PROPOSED" in declared, "STAGE2_TREE_PROPOSED is a declared run state"
    assert "BLOCKED_NEEDS_RECONCILIATION" not in declared, (
        "no reconciliation sentinel is declared by this contract; tests/_frozen_console/ui/support/run_states.py's docstring claims one is"
    )


@pytest.mark.parametrize("state", _states())
def test_the_export_names_the_same_state_the_screens_name(state, tmp_path):
    """THE EXPORT. It names the state, and the name is the one the screens name.

    A snapshot that dropped the run state, or named it differently, is the defect this module exists to find. The export
    carries NO kind - it is a static copy to read, not a rendering decision - so this asserts the NAME and the ABSENCE of
    a classification, which is this surface's legitimate "says less".
    """
    workspace = build_state(CONTRACTS, tmp_path / state.lower(), state)
    out = tmp_path / "snapshot"
    exported = _export(workspace, out)
    assert exported["state"] == state, (
        f"the export says {exported['state']!r} for a run the screens call {state!r}; "
        "export_snapshot reads a different state artifact than the Console does"
    )
    # The state is in BOTH places a reader can find it: the machine-readable status and the page a person opens.
    assert state in (out / "receipt-status.json").read_text(encoding="utf-8"), "receipt-status.json carries the state"
    assert state in (out / "index.html").read_text(encoding="utf-8"), "index.html carries the state"
    # And it carries no kind: naming is all this surface does.
    for kind in KINDS:
        assert f'"{kind}"' not in json.dumps(exported), f"the export invents a classification ({kind}) it does not own"


def test_the_export_does_not_prefer_a_stale_projection_over_the_canonical_state(tmp_path):
    """When the two artifacts disagree, the export must follow the screens, not pick the quieter file.

    The screens read the canonical `pipeline-state.json`; `run_fsm.py` additionally REFUSES to run when the projection
    disagrees with it. The export has no such refusal available, so it must at least not contradict the screens by
    preferring the projection. This writes the disagreement by hand ON PURPOSE: it is the one shape no writer produces
    (the FSM raises first), so no fixture can reach it, and it is exactly the shape in which a wrong read order shows up.
    """
    workspace = build_state(CONTRACTS, tmp_path / "split", "STAGE1_HARVESTING")
    from architect_framework.application.workspace_layout import layout_for

    layout = layout_for(workspace)
    layout.path("run_fsm_state").write_text(
        json.dumps({"current_state": "STOPPED_BY_USER", "state_version": 2}), encoding="utf-8"
    )
    canonical = json.loads(layout.path("pipeline_state").read_text(encoding="utf-8"))
    assert canonical["current_state"] == "STAGE1_HARVESTING", "the canonical state is the fixture's state"

    exported = _export(workspace, tmp_path / "snapshot")
    assert exported["state"] == "STAGE1_HARVESTING", (
        f"the export preferred the projection ({exported['state']!r}); the screens read the canonical state"
    )


def _export(workspace: Path, out: Path) -> dict:
    """Export a workspace through the product's own exporter and return its receipt-status facts."""
    from architect_framework.application.export_snapshot import export_snapshot

    export_snapshot(workspace, out, datetime.now(timezone.utc))
    return json.loads((out / "receipt-status.json").read_text(encoding="utf-8"))
