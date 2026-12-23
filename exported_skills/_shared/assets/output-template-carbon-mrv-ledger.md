---
generated: true
primary_layer: "content"
produced_by: "{{PRODUCED_BY}}"
run: "{{RUN_ID}}"
source_digest: "{{SOURCE_DIGEST}}"
source_hashes: []
last_reviewed: "{{LAST_REVIEWED_YYYY_MM_DD}}"
review_cycle_days: 90
ssot_topic: "{{SSOT_TOPIC}}"
authority_role: "canonical"
diataxis_quadrant: "reference"
---
# {{CARBON_MRV_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{CARBON_MRV_LEDGER_SCOPE_BOUNDARY_AND_OWNERSHIP}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This enterprise carbon Measurement, Reporting, and Verification (MRV) ledger specification binds to `_shared/schemas/carbon-mrv-esg.schema.json` and aligns with the GHG Protocol Corporate Accounting and Reporting Standard, GHG Protocol Corporate Value Chain (Scope 3) Standard, IFRS S2 (Climate-related Disclosures), ISO 14064-1:2018, ISO 14064-3:2019, ISO 14067:2018 (Product Carbon Footprint), Green Software Foundation Software Carbon Intensity (SCI, ISO/IEC 21031:2024), and FinOps FOCUS 1.4/1.5. National or regional disclosure statutes are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Ledger ID | `{{LEDGER_ID}}` | {{PROVENANCE_CLASS}} |
| Organizational & Operational Boundary | {{ORG_AND_OP_BOUNDARY}} | {{PROVENANCE_CLASS}} |
| Consolidation Approach | {{CONSOLIDATION_APPROACH}} | {{PROVENANCE_CLASS}} |
| Reporting Period | `{{REPORTING_PERIOD}}` | {{PROVENANCE_CLASS}} |
| GWP Horizon | `AR6` | observed |
| Methodology Tier & Assurance Level | {{METHODOLOGY_TIER}} / {{ASSURANCE_LEVEL}} | {{PROVENANCE_CLASS}} |
| IFRS S2 Aligned | {{IFRS_S2_ALIGNED}} | {{PROVENANCE_CLASS}} |
| MRV Ledger Artifact (`*carbon-mrv*.yaml`) | `{{CARBON_MRV_ARTIFACT_PATH}}` | {{PROVENANCE_CLASS}} |
| Authoritative Schema | `_shared/schemas/carbon-mrv-esg.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## MRV Accounting Decisions & Ledger Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `MRV-*` and `ADR-*`, plus `SEAM-*`).

| Decision ID | GHG / SCI Accounting & Immutability Rule | Recalculation / Verification Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | {{MRV_ACCOUNTING_RULE}} | {{RECALC_OR_VERIFICATION_TRIGGER}} | {{APPROVER_ROLE}} |

### Testable MRV & Assurance Invariants

State each invariant as a verifiable predicate; an invariant without a falsifiable test condition is a preference.

| Invariant ID | Predicate | Failure Mode if Violated | Executable Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | Scope 2 reports both location-based and market-based totals independently with pinned `gwp_horizon: "AR6"` and zero double-counting against Scope 1 or Scope 3 | Distorted corporate inventory failing `_shared/schemas/carbon-mrv-esg.schema.json` or ISO 14064-3 assurance | {{SCOPE_RECONCILIATION_CHECK}} |
| `{{INVARIANT_ID}}` | Ledger entries are append-only; corrections write compensating adjustment entries referencing the original emission-factor vintage and uncertainty bound | Unauditable restatements or silent historical tampering | {{LEDGER_IMMUTABILITY_CHECK}} |
| `{{INVARIANT_ID}}` | Software Carbon Intensity computes `((E * I) + M) / R` deterministically with explicit functional unit `R` and embodied-carbon allocation boundary aligned with ISO 14067 | Non-comparable workload carbon scores across releases | {{SCI_CALCULATION_TEST}} |
| `{{INVARIANT_ID}}` | Every reported `tCO2e`, `iso14067_embedded_emissions` record, and `supply_lot_geolocations` entry links cryptographically from raw activity telemetry to pinned emission-factor dataset digest | Broken audit trail during third-party verification | {{PROVENANCE_LINEAGE_CHECK}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded MRV Ledger Spec | `<= 350L` / `<= 2500` tok | `canonical` | Valid on Task SSOT slots and `02-domains/.../{module}/` seams (required single-file form on domain seams; never split domain seams) |
| Hub Document (`> 350L`, `shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`> 350L` split, `parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Activity Data, Emission Factor Provenance & Ledger Interfaces {#interfaces}

Every machine-readable carbon MRV artifact maps 1:1 to `_shared/schemas/carbon-mrv-esg.schema.json` (`scope_1_2_3_tco2e` with `gwp_horizon: "AR6"`, `iso14067_embedded_emissions`, `supply_lot_geolocations`, `methodology_tier`, `assurance_level`, and `audit_trail_digest`).

### Scope 1/2/3 & SCI Ledger Schema

| Entry ID | Scope & Category | Activity Metric & Unit | Emission Factor Source & Vintage | GWP Horizon (IPCC AR6 const) | Data Quality / Uncertainty (%) | Calculated Emissions (tCO2e / gCO2eq) | Assurance Status & Hash |
|---|---|---|---|---|---:|---:|---|
| `{{LEDGER_ENTRY_ID}}` | {{SCOPE_AND_CATEGORY}} | {{ACTIVITY_METRIC_UNIT}} | {{EF_SOURCE_VINTAGE}} | `AR6` | {{UNCERTAINTY_PCT}} | {{CALCULATED_EMISSIONS}} | `{{ASSURANCE_STATUS_HASH}}` |

### Emission-Factor Registry & Provenance Handoff

| Factor ID | Geographic / Grid Granularity | Publisher & Version | Valid From / Until | Substitution / Proxy Rule | Dataset Digest |
|---|---|---|---|---|---|
| `{{FACTOR_ID}}` | {{GRID_GRANULARITY}} | {{FACTOR_PUBLISHER_VERSION}} | `{{VALIDITY_WINDOW}}` | {{PROXY_RULE}} | `{{FACTOR_DIGEST}}` |

## Risks, Trade-offs & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Factor Staleness, Boundary or Assurance Impact | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{CARBON_MRV_RISK_DETAIL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CARBON_MRV_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Carbon MRV ESG Schema Gate | `python -B _shared/scripts/check_output_docs.py {{CARBON_MRV_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_SCHEMA}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
