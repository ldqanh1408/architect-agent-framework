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
# {{DORA_DX_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{DORA_DX_METRICS_SCOPE_TELEMETRY_AND_OWNERSHIP}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This DORA and SPACE Developer Experience (DX) metrics specification aligns with the DORA Four Keys and Reliability model, the SPACE multidimensional developer productivity framework, IDP Golden Path adoption and FinOps FOCUS 1.4/1.5 unit-cost correlation, ISO/IEC/IEEE 15939:2017 (Systems and Software Engineering Measurement Process), ISO/IEC 25010:2023, and OpenTelemetry CI/CD semantic conventions. National or regional workplace monitoring and employee privacy statutes are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Metrics Program ID | `{{METRICS_PROGRAM_ID}}` | {{PROVENANCE_CLASS}} |
| Engineering Org & Service Scope | {{ORG_SERVICE_SCOPE}} | {{PROVENANCE_CLASS}} |
| Telemetry Sources (VCS / CI / CD / Incident) | {{TELEMETRY_SOURCES}} | {{PROVENANCE_CLASS}} |
| Survey Cadence (SPACE / DevEx) | {{SURVEY_CADENCE}} | {{PROVENANCE_CLASS}} |
| Privacy Aggregation Floor (Min Cohort Size `k`) | `{{MIN_COHORT_SIZE}}` | {{PROVENANCE_CLASS}} |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Metrics Governance, Anti-Gaming & Privacy Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `DX-*` and `ADR-*`, plus `SEAM-*`).

| Decision ID | Measurement, Privacy & Anti-Goodhart Rule | Threshold / Governance Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | {{DORA_DX_GOVERNANCE_RULE}} | {{GOVERNANCE_TRIGGER}} | {{APPROVER_ROLE}} |

### Testable Measurement & Privacy Invariants

State each invariant as a verifiable predicate; an invariant without a falsifiable test condition is a preference.

| Invariant ID | Predicate | Failure Mode if Violated | Executable Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | All dashboards and exports enforce cohort k-anonymity (`N >= {{MIN_COHORT_SIZE}}`) and prohibit individual-level developer ranking or performance scoring | Surveillant metric weaponization and trust collapse | {{PRIVACY_K_ANON_CHECK}} |
| `{{INVARIANT_ID}}` | Throughput metrics (Deployment Frequency, Lead Time for Changes) are always reported alongside stability and well-being counter-metrics (CFR, MTTR, SPACE) | Goodhart gaming trading reliability or burnout for raw speed | {{METRIC_PAIRING_CHECK}} |
| `{{INVARIANT_ID}}` | Clock start/stop boundaries for Lead Time, CFR, and MTTR derive deterministically from immutable VCS commit, deployment, and incident event timestamps | Cross-team metric apples-to-oranges distortion | {{EVENT_SCHEMA_CHECK}} |
| `{{INVARIANT_ID}}` | SPACE and cognitive-load surveys enforce explicit voluntary participation, response suppression below cohort threshold, and bounded raw-response retention TTL | Survey fatigue, coerced responses, or re-identification risk | {{SURVEY_PRIVACY_AUDIT}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Metrics Spec | `<= 350L` / `<= 2500` tok | `canonical` | Valid on Task SSOT slots and `02-domains/.../{module}/` seams (required single-file form on domain seams; never split domain seams) |
| Hub Document (`> 350L`, `shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`> 350L` split, `parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## DORA Four Keys, SPACE Telemetry & Survey Interfaces {#interfaces}

### DORA Delivery & Reliability Metrics Definition

| Metric | Operational Definition & Clock Start / Stop | Source Event Schema | Aggregation Window & Percentile | Paired Counter-Metric | Target Band / Benchmark |
|---|---|---|---|---|---|
| {{DORA_METRIC_NAME}} | {{CLOCK_START_STOP_DEF}} | `{{EVENT_SCHEMA_REF}}` | {{AGGREGATION_WINDOW}} | {{PAIRED_COUNTER_METRIC}} | {{TARGET_BENCHMARK}} |

### SPACE & Cognitive Load Matrix

| SPACE Dimension | Objective Telemetry Signal | Perceptual / Survey Indicator | Cognitive Load & Flow Friction Signal | Collection Cadence | Cohort Privacy Rule |
|---|---|---|---|---|---|
| {{SPACE_DIMENSION}} | {{OBJECTIVE_SIGNAL}} | {{SURVEY_INDICATOR}} | {{COGNITIVE_LOAD_SIGNAL}} | {{COLLECTION_CADENCE}} | {{COHORT_PRIVACY_RULE}} |

### Anti-Gaming Guardrails & Goodhart Countermeasures

| Anti-Pattern | Detection Signal | Balanced Guardrail Metric | Governance Action |
|---|---|---|---|
| {{GAMING_ANTIPATTERN}} | {{DETECTION_SIGNAL}} | {{GUARDRAIL_METRIC}} | {{GOVERNANCE_ACTION}} |

## Risks, Trade-offs & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Goodhart Gaming, Privacy Leakage or Telemetry Bias Impact | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{DORA_DX_RISK_DETAIL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{DORA_DX_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
