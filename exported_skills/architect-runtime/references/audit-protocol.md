# `/architect-verify --code <dir>` — Brownfield Codebase & Acceptance Evidence Audit Protocol

Perform an architectural drift and acceptance gate audit across implementation repositories and test suites in **$ARGUMENTS** against upstream SRS/ADR authority.

## 1. Mandatory Reference Loading

Before auditing, read these files from `${PLUGIN_ROOT}`:
- `${PLUGIN_ROOT}/agents/system-architect-agent.md`
- `${PLUGIN_ROOT}/agents/spec-critic-agent.md`
- `${PLUGIN_ROOT}/agents/consistency-auditor-agent.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/prompt-contract.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/template-standard.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/critic-rubric.md`

## 2. Step-by-Step Brownfield Audit Protocol

1. **Phase 1 — Exhaustive Evidence & Codebase Extraction:**
   Register the code directories (`frontend/`, `backend/`, `src/`), acceptance suites (test reports, pytest/playwright outputs), and authority specs (SRS, ADRs) as run sources with `architect_run_start` (CLI: `architect-runtime --workspace <dir> start --goal "<goal>" --sources <path>...`), then advance with `architect_run_step` (CLI: `architect-runtime --workspace <dir> step`) so Stage 1 computes SHA-256 digests, line counts, and structural inventories.
   There is no `extract-sources` verb and no `--audit` flag. Use `architect_runs_observe` (CLI: `architect-runtime --workspace <dir> observe`) to inspect the resulting Stage 1 inventory and snapshot artifacts with their digests.
2. **Phase 2 — Architectural Drift & Conflict Classification (`CNF-*` & `FND-*`):**
   Compare the normative specification against actual implementation evidence across four dimensions:
   - **`SPECIFIED_NOT_BUILT`:** Requirements, bounded contexts, routes/views, or security controls mandated by SRS/ADR that are missing or stubbed in code.
   - **`IMPLEMENTATION_DRIFT`:** Structural divergence (for example, SRS mandates isolated client applications or distinct service boundaries, while the repository ships a single combined module or mismatched route/state contracts).
   - **`ACCEPTANCE_GATE_FAIL` (`NO_GO`):** Failed acceptance tests, broken E2E journeys, or unverified SLO gates (`FND-001..N`).
   - **`AUTHORITY_CONFLICT` (`CNF-01..N`):** Contradictions between upstream documents or between code and specification.
3. **Phase 3 — Reconcile Ledgers & Remediation Register:**
   - Register every conflict in `architecture/00-plan/source-manifest.md` with `read_status: reconciled`, `authority_preserved: true`, and `resolution_status: recorded_conflict` (never silently overwrite normative SRS requirements with broken implementation behavior).
   - Document every finding and remediation work order in `architecture/00-plan/concern-inventory.md` and `architecture/04-delivery/04-audit/traceability-and-gap-audit.md` (`DELIV-AUDIT`).
4. **Phase 4 — Deterministic Gate Verification:**
   Call `architect_run_step`, or run `architect-runtime verify <workspace>`, to read the `DTG-01`..`DTG-10` deterministic gate result. Inspect coverage ratios (`C1_source_role_coverage` .. `C6_traceability`) from the run's coverage ledger reported under `architect-runtime observe`; there is no separate `check` verb, and `verify` checks deterministic gates and completion receipts read-only. Report every unresolved conflict or open gap by its stable code.

## Next

Read the current result, then use `/architect-verify` or `/architect status` for the next scoped action.

## If it fails

- A missing or malformed workspace marker requires explicit setup, migration, or repair (`architect-runtime repair`); preserve existing documents.
- For other failures, report the stable error code, affected scope, and next action; do not paste a traceback or claim completion.
