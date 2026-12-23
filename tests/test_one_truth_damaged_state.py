"""M16-11: ONE TRUTH ACROSS SURFACES for DAMAGED state - the same CODE and the same RECOVERY everywhere.

THE DEFECT CLASS THIS EXISTS TO CATCH. This program has measured the same defect four times: one fact, drawn
differently or not at all by different consumers. `views/run.js` drew all eleven run states through a table of
SECTION STATUSES, so all eleven came out `unknown` while `views/overview.js` drew them correctly (fixed in
2c2e4a1); `commands.js` had the identical bug a third time; `export_snapshot.py` read the derived
`run_fsm_state.json` while every screen read the canonical `pipeline-state.json`, so the export said `UNKNOWN`
where the screens said `STAGE3_WAVE_AUTHORING` (M14-10).

M16-11 asks the same question about DAMAGED state: when a workspace is corrupt, blocked or half-written, do the
CLI and the MCP tool report the SAME code and the same reason? This module answers it by MEASURING
each surface on real fixtures (`tests/damaged_state_fixtures.py`), not by asserting that each says something nice.

WHAT "THE SAME" MEANS, stated before it is asserted, because a matrix demanding total equality would be wrong in
three ways:
  * A surface reporting a code must report one `contracts/error-catalog.yml` DECLARES. An invented code is a
    defect, so the catalogue is read and never restated.
  * Where two surfaces both report a code for one damaged artifact, the codes must MATCH, and so must the
    recovery command each names.
  * Where a surface legitimately says LESS, this module asserts THAT rather than inventing agreement. Every such
    difference is a named entry in `SILENT_BY_DESIGN` or `NO_SURFACE_READS`.

THE FIXTURE LIST IS DERIVED, NEVER REMEMBERED. `repair_runtime_state` is the product's own answer to "which files
are damaged state" and quarantines each one INDEPENDENTLY - which is why "canonical intact, projection gone" is a
shape the product itself produces. `test_the_damaged_inventory_is_the_repair_scope` asserts the fixtures cover
everything that function treats as damaged state.

WHERE THIS LIVES, AND WHY. Not in `tests/_frozen_console/ui/`: a spec there needs a row in `tests/_frozen_console/ui/UI_SPEC_LEDGER.csv`, which
this task may not edit; that rule is scoped to the directory by `tests/_frozen_console/ui/conftest.py:203-212`.

WHAT IS NOT COVERED is enumerated in `tests/NOT_RUN_M16_11.md`; none of those entries is recorded as passing.

THE CONSOLE IS NOT A SURFACE OF 1.0.0 (P02-10). The four tests that compared it with the bindings moved to
`tests/_frozen_console/test_one_truth_damaged_state_console.py` with a copy of the three-surface fixture (P05-31); the
matrix here measures the CLI and the MCP only.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pytest

from tests.damaged_state_fixtures import (
    CATALOG,
    DAMAGE,
    DAMAGED_ONLY,
    build_workspace,
    cli_run,
    mcp_observe,
    repair_scope,
)

# Damage that NO surface of the matrix reports although a reader exists. Empty since owner decision D-DAMAGED
# (2026-11-28, P06-85): `observe` (CLI and MCP) now checks the lease store, the tree preview and the completion
# receipt through `state_repair.verify_observed_state_integrity`, so none of the three is silent any more.
SILENT_BY_DESIGN: dict[str, str] = {}

# The three shapes D-DAMAGED moved out of SILENT_BY_DESIGN, each with the file `observe` must name.
NEWLY_REPORTED = {
    "lease_store_truncated": ".aaf/leases.json",
    "tree_preview_truncated": ".aaf/tree-preview.json",
    "completion_receipt_truncated": ".aaf/completion-receipt.json",
}

# A fixture no surface reports at all. `receipts/` is addressed by digest, so a file whose name matches no indexed
# receipt is read by nobody. Kept in the inventory because `repair` DOES quarantine it: the difference between
# "repair knows this file" and "a surface reads it" is exactly what this module exists to state.
NO_SURFACE_READS = {
    "receipt_truncated": (
        "`.aaf/receipts/<digest>.json` is read only for a receipt the workspace indexes; this fixture's digest is not "
        "one, so no surface reads it. `architect-cli repair` still quarantines it."
    ),
}
# The catalogue recovery `architect-cli repair` does not finish. Each entry states the measurement that showed it.
RECOVERY_DOES_NOT_FINISH = {
    "projection_disagrees_with_canonical": (
        "ERR-STATE-TAMPERED's recipe is `architect-cli repair`, which quarantines a file it cannot PARSE. Here both "
        "files parse and merely disagree, so repair quarantines nothing and observe still refuses."
    ),
}


@pytest.fixture(scope="module")
def surfaces() -> dict[str, dict[str, Any]]:
    """Every surface's answer for every fixture, measured once on workspaces this module builds and damages."""
    root = Path(tempfile.mkdtemp(prefix="aaf-m16-11-"))
    measured: dict[str, dict[str, Any]] = {}
    try:
        for name, row in DAMAGE.items():
            workspace = build_workspace(root, name)
            row.damage(workspace)
            measured[name] = {
                "workspace": workspace,
                "kind": row.kind,
                "nature": row.nature,
                "cli": cli_run(workspace, "observe"),
                "mcp": mcp_observe(workspace),
            }
        yield measured
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_the_damaged_inventory_is_the_repair_scope_and_is_not_short_of_it():
    """The fixtures cover exactly the artifacts the product's own repair treats as damaged state.

    This is the assertion that would catch an inventory written from memory: if `repair_runtime_state` starts
    quarantining another runtime file, that file is damaged state by the product's own definition and this module
    would otherwise go on claiming completeness over the set it happened to remember.
    """
    root = Path(tempfile.mkdtemp(prefix="aaf-m16-11-scope-"))
    try:
        scope = repair_scope(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    assert scope, "repair quarantined nothing at all, so this probe proved nothing about the scope"
    missing = scope - {row.layout_key for row in DAMAGE.values()}
    assert not missing, f"repair treats {sorted(missing)} as damaged state and no fixture here drives it"


def test_every_damaged_fixture_is_reported_by_at_least_one_surface(surfaces):
    """Damage that NO surface mentions is the worst case: the operator sees a healthy product over a broken state.

    A fixture no surface reports is allowed, but only as a NAMED entry - `NO_SURFACE_READS` (nothing reads the file) or
    `SILENT_BY_DESIGN` (a reader exists, `observe` is not it) - with the reason, so the inventory can tell those apart
    from "every surface is blind to real damage".
    """
    silent = {
        name
        for name, row in surfaces.items()
        if row["nature"] == "damage" and not (row["cli"].get("code") or row["mcp"].get("code"))
    }
    assert set(NO_SURFACE_READS) | set(SILENT_BY_DESIGN) == silent, (
        "the set of fixtures no surface reports changed: "
        f"measured {sorted(silent)}, registered {sorted(set(NO_SURFACE_READS) | set(SILENT_BY_DESIGN))}"
    )
    for name, reason in SILENT_BY_DESIGN.items():
        assert reason.strip(), f"{name}: a difference with no stated reason is one nobody can review"


def test_every_surface_that_reports_a_code_reports_a_declared_catalogue_code(surfaces):
    """An invented code is a defect, so every code any surface emits is looked up in the catalogue."""
    for name, row in surfaces.items():
        for surface, code in (
            ("cli", row["cli"].get("code")),
            ("mcp", row["mcp"].get("code")),
        ):
            if code is not None:
                assert code in CATALOG, (
                    f"{name}: the {surface} reports {code!r}, which contracts/error-catalog.yml does not declare"
                )


def test_a_repaired_shape_is_not_reported_as_damage(surfaces):
    """The shape `repair` itself produces must read as healthy, not as damage.

    `repair_runtime_state` quarantines each runtime file independently, so a finished repair leaves the canonical
    state without its projection. Every surface must read that as a run in good order - a surface that called this
    damage would tell an operator to repair what repair just did.
    """
    row = surfaces["projection_missing_canonical_intact"]
    assert not row["cli"].get("code"), f"the CLI calls a repaired workspace damaged: {row['cli'].get('code')}"
    assert not row["mcp"].get("code"), f"the MCP calls a repaired workspace damaged: {row['mcp'].get('code')}"
    assert row["cli"].get("current_state") == "FINALIZED_DONE", "the CLI still names the run the canonical file holds"
    assert row["mcp"].get("current_state") == "FINALIZED_DONE", "the MCP still names the run the canonical file holds"


def test_where_the_cli_and_the_mcp_both_report_a_code_they_report_the_same_one(surfaces):
    """THE AGREEMENT ASSERTION for the two bindings of one run service (decision D-08).

    They are the same service with the same trusted role, so a damaged workspace cannot give one of them a
    different code than the other. Written as a comparison ACROSS surfaces rather than as a table of expected
    values, so it cannot be satisfied by teaching both the same wrong code - the catalogue assertion above is what
    catches that.
    """
    disagreements = {
        name: {"cli": row["cli"].get("code"), "mcp": row["mcp"].get("code")}
        for name, row in surfaces.items()
        if row["cli"].get("code") and row["mcp"].get("code") and row["cli"]["code"] != row["mcp"]["code"]
    }
    assert not disagreements, (
        f"the CLI and the MCP name different codes for one damaged workspace: {json.dumps(disagreements, indent=2)}"
    )


def test_observe_reports_the_d_damaged_shapes_identically_on_cli_and_mcp(surfaces):
    """D-DAMAGED: a truncated lease store, tree preview or completion receipt fails `observe` on BOTH bindings.

    Same code (ERR-STATE-CORRUPT), the damaged file named workspace-relative, and the repair command in the text.
    """
    for name, relative in NEWLY_REPORTED.items():
        row = surfaces[name]
        for surface in ("cli", "mcp"):
            payload = row[surface]
            assert payload.get("code") == "ERR-STATE-CORRUPT", f"{name}: the {surface} answered {payload.get('code')!r}"
            reason = str(payload.get("reason") or payload.get("message") or "")  # the MCP wire names it `message`
            assert relative in reason, f"{name}: the {surface} does not name {relative}: {reason[:200]}"
            assert "architect-cli repair" in reason, f"{name}: the {surface} names no repair command"
        assert row["cli"]["_exit"] == 1, f"{name}: the CLI exits {row['cli']['_exit']} on damaged state"


def test_observe_leaves_the_damaged_file_untouched(surfaces):
    """`observe` is read-only: the damaged bytes are still there after both surfaces read them."""
    for name, relative in NEWLY_REPORTED.items():
        target = surfaces[name]["workspace"] / relative
        assert target.read_text(encoding="utf-8") == "{not json", f"{name}: observe changed {relative}"


def test_repair_quarantines_the_d_damaged_shapes_and_both_surfaces_recover():
    """observe -> ERR-STATE-CORRUPT -> `architect-cli repair` -> observe clean, measured on the CLI AND the MCP."""
    root = Path(tempfile.mkdtemp(prefix="aaf-p06-85-"))
    try:
        for name, relative in NEWLY_REPORTED.items():
            workspace = build_workspace(root, name)
            DAMAGE[name].damage(workspace)
            assert cli_run(workspace, "observe").get("code") == "ERR-STATE-CORRUPT", name
            ran = cli_run(workspace, "repair")
            assert ran["_exit"] == 0, f"{name}: repair failed: {json.dumps(ran)[:300]}"
            moved = [item for item in ran.get("quarantined") or [] if item.get("path") == Path(relative).name]
            assert moved, f"{name}: repair did not quarantine {relative}: {json.dumps(ran)[:300]}"
            assert not (workspace / relative).exists(), f"{name}: {relative} is still in place after repair"
            assert (workspace / moved[0]["moved_to"]).is_file(), f"{name}: the quarantined copy is missing"
            after_cli = cli_run(workspace, "observe")
            after_mcp = mcp_observe(workspace)
            assert after_cli["_exit"] == 0 and not after_cli.get("code"), f"{name}: CLI after repair: {after_cli.get('code')}"
            assert not after_mcp.get("code"), f"{name}: MCP after repair: {after_mcp.get('code')}"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_an_absent_or_valid_tree_preview_is_not_damage():
    """A run before Stage 2 has no tree preview; a well-formed one is read, not refused."""
    root = Path(tempfile.mkdtemp(prefix="aaf-p06-85-ok-"))
    try:
        workspace = build_workspace(root, "valid-preview")
        assert not (workspace / ".aaf" / "tree-preview.json").exists(), "the fixture walk wrote a preview"
        absent = cli_run(workspace, "observe")
        assert absent["_exit"] == 0 and not absent.get("code"), absent.get("code")
        (workspace / ".aaf" / "tree-preview.json").write_text(json.dumps({"nodes": []}), encoding="utf-8")
        valid_cli, valid_mcp = cli_run(workspace, "observe"), mcp_observe(workspace)
        assert valid_cli["_exit"] == 0 and not valid_cli.get("code"), valid_cli.get("code")
        assert not valid_mcp.get("code"), valid_mcp.get("code")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_every_recovery_command_is_executed_and_repairs_the_state(surfaces):
    """The plan row's other acceptance: every recovery command is EXECUTED BY THE TEST and repairs the state.

    Running the command the catalogue names is the only way to know a recovery offered to an operator works;
    quoting it would let a dead end ship. The shapes it does not repair are in `RECOVERY_DOES_NOT_FINISH`.
    """
    root = Path(tempfile.mkdtemp(prefix="aaf-m16-11-recover-"))
    finished: list[str] = []
    stalled: dict[str, dict[str, str]] = {}
    try:
        for name in DAMAGED_ONLY:
            row = DAMAGE[name]
            workspace = build_workspace(root, name)
            row.damage(workspace)
            code = cli_run(workspace, "observe").get("code")
            if not code:
                continue  # no surface reported damage, so there is no recovery command to execute
            recipe = (CATALOG[code].get("recovery") or {}).get("cli") or ""
            argv = [part for part in recipe.split() if not part.startswith("<")][1:]
            assert argv, f"{name}: {code} names no executable recovery command in the catalogue"
            ran = cli_run(workspace, *argv)
            assert ran["_exit"] == 0, f"{name}: the recovery {recipe!r} itself failed: {json.dumps(ran)[:300]}"
            still = cli_run(workspace, "observe").get("code")
            (stalled.__setitem__(name, {"code": code, "recipe": recipe}) if still else finished.append(name))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    assert finished, "no recovery command repaired anything, so this test measured nothing"
    assert set(stalled) == set(RECOVERY_DOES_NOT_FINISH), (
        "the set of shapes the catalogue's own recovery does not repair changed: "
        f"measured {json.dumps(stalled, indent=2)}, registered {sorted(RECOVERY_DOES_NOT_FINISH)}"
    )


def test_the_mcp_wire_carries_the_code_and_a_structured_recovery(surfaces):
    """P11-04 retracted the former transport gap: raised MCP errors now carry `structuredContent` with `code` and `recovery` matching CLI."""
    raised = {
        name: row
        for name, row in surfaces.items()
        if row["mcp"].get("_transport") == "structuredContent" and row["mcp"].get("status") == "ERROR"
    }
    assert raised, "no fixture took the raised-error structuredContent transport, so this test measured nothing"
    for name, row in raised.items():
        payload, cli_payload = row["mcp"], row["cli"]
        assert payload.get("code"), f"{name}: the code must stay recoverable from the wire"
        rec = payload.get("recovery")
        assert isinstance(rec, dict) and rec.get("next_command") and rec.get("next_action"), (
            f"{name}: expected structured recovery on MCP wire, got {payload!r}"
        )
        assert rec.get("next_command") == (cli_payload.get("recovery") or {}).get("next_command"), name


def test_no_surface_names_a_run_state_it_could_not_have_read(surfaces):
    """A surface that answers a DAMAGED run state with a healthy-looking state is the export defect repeating.

    The export once answered `UNKNOWN` from a projection while the screens answered the canonical state. The same
    failure here is a surface NAMING a run state when the file holding it is unreadable: it must refuse instead.
    """
    for name, row in surfaces.items():
        if row["kind"] != "run_state" or row["nature"] != "damage":
            continue
        for surface in ("cli", "mcp"):
            assert row[surface].get("code"), (
                f"{name}: the {surface} answered a damaged run state with "
                f"{row[surface].get('current_state')!r} and no code - the export defect on another surface"
            )


def test_a_surface_that_stops_reporting_is_caught_by_the_matrix(surfaces):
    """The safety net under the matrix: the measurement is FULL before any agreement assertion is trusted.

    A surface that silently stopped drawing (a renamed section, a swallowed read) would make the agreement tests
    pass vacuously for it instead of failing. This asserts every fixture was measured by every surface.
    """
    assert set(surfaces) == set(DAMAGE), "every fixture in the inventory is measured"
    for name, row in surfaces.items():
        for surface in ("cli", "mcp"):
            assert row[surface], f"{name}: the {surface} was never measured"
