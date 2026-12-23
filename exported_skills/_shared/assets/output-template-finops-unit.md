---
generated: true
primary_layer: "content"
produced_by: "{{PRODUCED_BY}}"
run: "{{RUN_ID}}"
source_digest: "{{SOURCE_DIGEST}}"
source_hashes: []
last_reviewed: "{{LAST_REVIEWED_YYYY_MM_DD}}"
review_cycle_days: 30
ssot_topic: "{{SSOT_TOPIC}}"
authority_role: "canonical"
diataxis_quadrant: "reference"
---
# {{FINOPS_UNIT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{FINOPS_UNIT_METRIC_ALLOCATION_AND_BUDGET_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This FinOps unit economics specification aligns with FinOps FOCUS 1.4/1.5 (FinOps Open Cost and Usage Specification), ISO/IEC 21031:2024 (Software Carbon Intensity, `SCI = ((E * I) + M) / R`), and ISO 14067:2018 (Carbon Footprint of Products). National or regional tax, tariff, or emissions disclosure statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Unit Metric Definition {#context}

| Attribute | Value | Provenance |
|---|---|---|
| FinOps Unit ID | `{{FINOPS_UNIT_ID}}` | {{PROVENANCE_CLASS}} |
| Functional Unit Denominator `R` | {{FUNCTIONAL_UNIT_R}} | {{PROVENANCE_CLASS}} |
| FOCUS 1.4/1.5 Billing Scope & Charge Category | {{FOCUS_BILLING_SCOPE}} | {{PROVENANCE_CLASS}} |
| Target Unit Cost Ceiling (currency per `R`) | {{UNIT_COST_CEILING}} | {{PROVENANCE_CLASS}} |
| Target SCI Ceiling (`gCO2eq` per `R`) | {{SCI_CEILING}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/lakehouse-edge-finops.schema.json`, `_shared/schemas/llm-inference-budget.schema.json`, `_shared/schemas/carbon-mrv-esg.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Allocation, Cap & Optimization Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `FIN-*` and `COST-*`).

### Cost & Carbon Unit Economics Ledger

| Resource Driver | Allocation Key (`direct tag` / `weighted` / `shared split`) | Hard Cap & Auto-Suspend Guardrail | Baseline vs Target Cost per `R` | Owner |
|---|---|---|---|---|
| {{RESOURCE_DRIVER}} | {{ALLOCATION_KEY}} | {{HARD_CAP_AND_AUTO_SUSPEND}} | {{BASELINE_VS_TARGET_PER_R}} | {{DRIVER_OWNER}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Unit Spec | `<= 350L` / `<= 2500` tok | `canonical` | Domain seam `21-cost/` stays unsharded; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT (`01-global-strategy/05-economics/`) only; list every shard in `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

Compute and edge guardrails map 1:1 to `_shared/schemas/lakehouse-edge-finops.schema.json` (`platform`, `resource_monitor_auto_suspend_sec`, `credit_hard_cap`, `vacuum_retention_hours`, `worker_subrequest_budget`, `focus_version`), inference VRAM/token budgets map to `_shared/schemas/llm-inference-budget.schema.json`, and emissions accounting maps to `_shared/schemas/carbon-mrv-esg.schema.json` (`reporting_period`, `scope_1_2_3_tco2e`, `methodology_tier`).

| Telemetry Producer | Tagging / FOCUS 1.4/1.5 Export Contract | Anomaly Alert & Throttle Action | Receiving Finance / Platform Owner |
|---|---|---|---|
| {{TELEMETRY_PRODUCER}} | {{FOCUS_EXPORT_CONTRACT}} | {{ANOMALY_THROTTLE_ACTION}} | {{RECEIVING_OWNER}} |

## Risks, Trade-offs & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Runaway Spend, Unallocated Shared Cost, or Carbon Drift | Circuit Breaker / Hard Cap Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{FINOPS_RISK_REF}}` | {{SPEND_OR_CARBON_RISK}} | {{HARD_CAP_CONTROL}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{FINOPS_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| FinOps / Carbon MRV Schema Gate | `python -B _shared/scripts/check_output_docs.py {{FINOPS_OR_MRV_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_FINOPS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
