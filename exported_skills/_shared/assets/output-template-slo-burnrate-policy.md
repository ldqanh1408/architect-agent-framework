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
# {{SLO_POLICY_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line SLO & Error-Budget Contract:** {{SLO_SERVICE_SCOPE_AND_RELIABILITY_CONTRACT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This multi-window multi-burn-rate SLO and error-budget policy aligns with OpenSLO v1 (`apiVersion: openslo/v1`), ISO/IEC 25010:2023 (Reliability Quality Model), and IEEE 1633:2016 (Software Reliability). National or regional availability mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Service Boundary & SLI Definitions {#context}

| Attribute | Value | Provenance |
|---|---|---|
| SLO Policy ID | `{{SLO_POLICY_ID}}` | {{PROVENANCE_CLASS}} |
| Service / Critical User Journey | {{SERVICE_OR_CUJ_REF}} | {{PROVENANCE_CLASS}} |
| Authoritative Schema | `_shared/schemas/openslo-burnrate.schema.json` | observed |
| OpenSLO API Version | `openslo/v1` | observed |
| Compliance Window (d) | {{COMPLIANCE_WINDOW_DAYS}} | {{PROVENANCE_CLASS}} |
| Target SLO (%) | {{TARGET_SLO_PERCENT}} | {{PROVENANCE_CLASS}} |
| Composite Availability Topology (Serial / Parallel) | {{COMPOSITE_TOPOLOGY}} | {{PROVENANCE_CLASS}} |
| Composite Target (`composite_target`) | {{COMPOSITE_TARGET}} | {{PROVENANCE_CLASS}} |
| Error Budget Allowance | {{ERROR_BUDGET_ALLOWANCE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### SLI Specification & Telemetry Formula

| SLI ID | Dimension | Exact Ratio Formula (Good / Valid Events) | Excluded Events | Telemetry Source & Evaluation Window |
|---|---|---|---|---|
| `{{SLI_ID}}` | {{SLI_DIMENSION}} | `{{SLI_RATIO_FORMULA}}` | {{EXCLUDED_EVENTS}} | {{TELEMETRY_SOURCE_WINDOW}} |

### Composite Dependency Availability (`composite_dependencies[]`)

Serial and parallel dependency rollups map 1:1 to `composite_target` and `composite_dependencies[]` in `_shared/schemas/openslo-burnrate.schema.json` (`apiVersion: openslo/v1`).

| Dependency ID | Coupling Mode (serial / parallel) | Dependency SLO Target | Error Budget Contribution | Degraded Fallback Mode |
|---|---|---|---|---|
| `{{COMPOSITE_DEP_ID}}` | {{COUPLING_MODE_SERIAL_OR_PARALLEL}} | {{DEPENDENCY_SLO_TARGET}} | {{BUDGET_CONTRIBUTION}} | {{DEGRADED_FALLBACK_MODE}} |

## Multi-Window Burn-Rate Thresholds & Error-Budget Policy {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `SLO-*` and `ADR-*`, plus `SEAM-*`).

### Multi-Window Multi-Burn-Rate (MWMBR) Alert Matrix

| Alert Tier | Severity (Page / Ticket) | Budget Consumed (%) | Short / Long Windows | Burn Rate Factor | Alert Rule Ref |
|---|---|---:|---|---:|---|
| {{ALERT_TIER}} | {{ALERT_SEVERITY}} | {{BUDGET_CONSUMED_PCT}} | {{SHORT_LONG_WINDOWS}} | {{BURN_RATE_FACTOR}} | `{{ALERT_RULE_REF}}` |

### Error-Budget Exhaustion & Release Freeze Policy

| Budget Remaining Band | Deployment Gate State | Mandatory Reliability Action | What Breaks If Bypassed | Blast-Radius Containment Control | Freeze Lift Criteria | Approver |
|---|---|---|---|---|---|---|
| {{BUDGET_REMAINING_BAND}} | {{DEPLOYMENT_GATE_STATE}} | {{RELIABILITY_ACTION}} | {{WHAT_BREAKS_IF_BYPASSED}} | {{BLAST_RADIUS_CONTROL}} | {{FREEZE_LIFT_CRITERIA}} | {{POLICY_APPROVER}} |

### Alternatives Rejected (SLO & Window Selection)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded SLO Policy | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot or `03-cross-cutting/`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Telemetry Contracts, Alert Routing & CI/CD Gate Handoffs {#interfaces}

| Integration Seam | Telemetry / Gate Producer | Consumer (Alerting / CD Gate / On-Call) | Typed Signal / Payload | Failure Mode (Fail-Closed / Fail-Open) |
|---|---|---|---|---|
| `{{INTEGRATION_SEAM}}` | {{TELEMETRY_PRODUCER}} | {{ALERT_OR_CD_CONSUMER}} | `{{TYPED_SIGNAL_PAYLOAD}}` | {{FAILURE_MODE_POLICY}} |

## Risks, Alert Fatigue & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Blind Spot, Low-Traffic Skew, or Freeze Bypass) | Detection Signal | Mitigation / Synthetic Probe or Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{SLO_RISK_DETAIL}} | {{DETECTION_SIGNAL}} | {{TRAFFIC_FLOOR_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{SLO_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| SLO Burn-Rate Rule Lint Gate | `{{SLO_LINT_COMMAND}}` | {{EXIT_CODE_SLO_LINT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
