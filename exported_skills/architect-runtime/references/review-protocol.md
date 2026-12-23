# `/architect-verify` — Independent Spec Critique & Semantic Review Protocol

Execute independent architectural critique, cross-page consistency verification, and sharded semantic/language evaluation for **$ARGUMENTS**.

## 1. Mandatory Skill & Reference Loading

Before running the critique, read these files from `${PLUGIN_ROOT}`:
- `${PLUGIN_ROOT}/agents/spec-critic-agent.md`
- `${PLUGIN_ROOT}/agents/consistency-auditor-agent.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/critic-rubric.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/prompt-contract.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/blueprint-concerns-and-probes.md`
- `${PLUGIN_ROOT}/exported_skills/_shared/references/inter-skill-pipelines.md`

## 2. Four-Step Independent Review Protocol

1. **Step 1 — Deterministic Gate Prerequisite (`DTG-01`..`DTG-10`):**
   Verify `architect_run_step`, or `architect-runtime verify <workspace>`, reports `gate.status == "PASS"` with `violations == []`. Read the six coverage ratios (`C1_source_role_coverage` .. `C6_traceability`) from the coverage ledger reported by `architect-runtime observe`. Do not spend live decision-endpoint budget on a workspace with unresolved deterministic defects or placeholder stubs.
2. **Step 2 — Independent Pre-Mortem, Seam & Consistency Critique (`spec-critic-agent` & `consistency-auditor-agent`):**
   - Perform structural shape review and failure-mode pre-mortem across cross-boundary seams (`OBL-SEAM-*`), distributed state machines (`SC-SM-*`), concurrency/fencing guards, and SLO failure recovery paths.
   - Cross-check terminology, stable IDs, producer/consumer contracts, and relative Markdown links across sibling pages via `consistency-auditor-agent`.
   - Classify findings using `_shared/references/critic-rubric.md` (`blocker`, `major`, `minor`) with exact page path, line anchor, violated rule, and concrete fix.
3. **Step 3 — Sharded Decision & Semantic Review:**
   - Let `architect_run_step` dispatch critic and reviewer jobs over MCP. The reviewer rail is bound exclusively to the MCP server; standalone CLI verbs never execute reviewer jobs (there is no `review-candidate`, `language-review`, or `language-repair` CLI subcommand, and no `--live` flag).
   - The engine shards `@system` obligations into bounded packets (`<= 8` prose documents and `<= 70 KB`), excludes machine/ledger files (`SRC-MANIFEST`, `CONCERN-INV`, `TARGET-PLAN`, `.json`), and caches per-document language evaluations by `(artifact_id, revision)`.
   - If prose fails plain-language or entailment checks, apply bounded repairs through an authoring job dispatched by `architect_run_step`. Model review results inform the human reviewer and never grant document acceptance on their own.
4. **Step 4 — Reopen Only Impacted Scope (`architect_runs_control`):**
   - If review or source drift identifies non-passing pages, call `architect_runs_control` with action `reopen` (or `reopen_change` after source change detection; CLI: `architect-runtime control reopen` or `architect-runtime change reopen`).
   - Re-author only the reopened pages through `/architect-design` (`architect_run_step` and `architect_job_complete`), then re-run deterministic verification and Stage 4 critique. Report the outcome as `PASS` or `NEEDS_HUMAN_REVIEW`; only `architect_run_finalize` issues a signed `VERIFIED` completion receipt.

## Next

Read the current result, then use `/architect-verify` or `/architect-approve` for the next scoped action.

## If it fails

- A missing `AAF_DECISION_API_KEY` stops live Rail A calls safely; export `AAF_DECISION_API_KEY` in the process environment (or store it via `architect-runtime config set-key decision`) before starting the CLI, server, or hook. This product reads no `.env` file: `architect-runtime config` shows whether the environment supplied `AAF_DECISION_API_KEY` and which rail is active.
- For other failures, report the stable error code, affected scope, and next action; do not paste a traceback or claim completion.
