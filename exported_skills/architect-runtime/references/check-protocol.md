# `/architect-verify` — Deterministic Gate, Coverage & Anti-Stub Inspector

Call `architect_run_step` (its deterministic gate checks structure, coverage, and prose quality), or run read-only via the CLI:

```bash
architect-runtime verify .
```

`architect-runtime verify` recomputes the ten deterministic structure gates (`DTG-01`..`DTG-10`) read-only and prints `gate.status`, `gate.checks`, `gate.violations`, `gate.total_pages`, and the completion receipt verification status. It is a read-only check, not a live run, and it never signs or accepts a document.

There is no `check` verb and no `--full` or `--out` flag. The six coverage ratios are written by the run to its coverage ledger under `metrics` as `C1_source_role_coverage`, `C2_source_unit_disposition`, `C3_evidence_anchoring`, `C4_identifier_reconciliation`, `C5_demand_satisfaction`, and `C6_traceability`. Read them through `architect-runtime observe` under `artifacts`; `verify` checks deterministic gates and completion receipts independently.

To inspect the blast radius of a specification edit before reopening pages, run `architect-runtime change impact`.

## 1. What `/architect-verify` Verifies (Read-Only Gate Audit)

Read and report each verification dimension separately:
1. **Six Document Coverage Ratios (`C1`..`C6`):**
   - `C1_source_role_coverage`: every input source role registered and reconciled in `source-manifest.md`.
   - `C2_source_unit_disposition`: 100% of harvested source units explicitly accounted for in `concern-inventory.md` and the concern ledger.
   - `C3_evidence_anchoring`: claims and depth dimensions backed by verbatim source quotes (`depth_witness`) with exact file and line anchors.
   - `C4_identifier_reconciliation`: stable IDs (`FR-*`, `NFR-*`, `ADR-*`, `SC-*`, entities, events, APIs) reconciled without conflicts or dangling references.
   - `C5_demand_satisfaction`: every planned concern and required form contract mapped to authored target artifacts.
   - `C6_traceability`: end-to-end bidirectional traceability across requirements, design pages, contracts, and verification artifacts.
2. **Anti-Hollow & Structural Invariants (`DTG-01`..`DTG-10`):**
   - Stub and placeholder detection (`PLACEHOLDER_CONTENT_DETECTED` for `TODO`, `TBD`, `FIXME`, `authored content pending`).
   - Section completeness and line budgets (`SECTION_BODY_EMPTY`, `PAGE_LINE_BUDGET_VIOLATION`).
   - Anti-duplication (`SEMANTIC_PADDING_DETECTED` across normalized body prose and 5-gram Jaccard similarity).
   - Anti-collapse (`FLAT_DOMAINS_DEFECT`, `INLINE_ADR_DEFECT`, `SINGLETON_SCENARIO_DEFECT`, `FRONTEND_COLLAPSE_DEFECT`).
3. **Lineage, Freshness & Semantic Obligations:**
   - Historical regression (`LINEAGE_OR_DEPTH_REGRESSION`, `GUARD_PRESERVATION_REGRESSION`), relative link integrity, source/consumer revision freshness, and semantic coverage. Cite exact source and consumer revisions and name the affected obligation and owner.

## 2. Strict Read-Only Governance Rules

A resolving link does not prove consistent behavior. Missing evidence remains `INCOMPLETE`. A missing workspace marker requires setup or migration; a malformed marker requires repair (`architect-runtime repair`).
This stage only reads state: it creates no proposal, starts no task, invokes no external provider, and changes no baseline. Never author, approve, accept, or publish changes during verification.

## Next

Read the current result, then use `/architect status` or `/architect-verify --code <dir>` for the next scoped action.

## If it fails

- A missing or malformed workspace marker requires explicit setup, migration, or repair; preserve existing documents.
- For other failures, report the stable error code, affected scope, and next action; do not paste a traceback or claim completion.
