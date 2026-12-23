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
# {{REQUIREMENT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Requirement & Scope:** {{THIS_PAGES_SCOPE_AND_WHAT_IT_RULES_OUT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This atomic requirement specification aligns with ISO/IEC/IEEE 29148:2018 (systems and software requirements engineering), ISO/IEC 25010:2023 (product quality model), and RFC 2119 normative requirement keywords. National or regional legal clauses are never hardcoded here; jurisdictional obligations bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Requirement ID | `{{STABLE_ID}}` | observed |
| Requirement Class | {{REQUIREMENT_CLASS}} | provided |
| ISO 25010 Characteristic | {{ISO25010_CHARACTERISTIC}} | derived |
| Priority (MoSCoW / P0..P2) | {{PRIORITY_LEVEL}} | decided |
| Impacted Stakeholders | {{STAKEHOLDER_IMPACTED}} | provided |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Requirement Specification, Thresholds & Boundaries {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `REQ-*` and `TEST-*`, or `REQ-*` and `ADR-*`).

### Statement

{{ONE_TESTABLE_SENTENCE_WITH_A_STABLE_REQ_ID}}

### Trigger & Response

{{WHAT_STARTS_IT_AND_WHAT_THE_SYSTEM_DOES_IN_RETURN}}

### Rationale & What Breaks If Violated

{{WHO_IS_HURT_IF_THIS_IS_NOT_MET}}

### Measurable Threshold

| Metric / SLI | Target Threshold | Unit | Measurement Window & Percentile | Failure Bound (What Breaks If Violated) |
|---|---:|---|---|---|
| {{METRIC_NAME}} | {{NUMERIC_THRESHOLD}} | {{MEASUREMENT_UNIT}} | {{MEASUREMENT_WINDOW}} | {{FAILURE_BOUND}} |

### Alternatives Rejected & Scope Trade-offs

| Option / Threshold Rejected | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Boundaries & Exclusions

{{THE_CASES_THIS_REQUIREMENT_DOES_NOT_GOVERN}}

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Spec | `<= 350L` / `<= 2500` tok | `canonical` | Valid on both domain seams (`02-domains/.../{module}/`) and Task SSOT slots; required shape for all domain seams |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` on domain seams); list every shard in `shards[]` and Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (no leading `NN-`, H1-H3 max) |

## Interfaces, Dependencies & Traceability Matrix {#interfaces}

| Requirement ID | Upstream Goal / URD Ref | Target Contract / Component | Verification Method | Fitness / Test Ref |
|---|---|---|---|---|
| `{{STABLE_ID}}` | `{{UPSTREAM_GOAL_REF}}` | `{{TARGET_CONTRACT_OR_COMPONENT}}` | Test / Inspection / Analysis / Demonstration | `{{TEST_OR_FIT_REF}}` |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Assumptions & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode & Unconfirmed Assumption Impact | Detection Signal | Mitigation / Rollback & Validation Plan | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{WHAT_IS_STILL_UNCONFIRMED_AND_WHAT_BREAKS_IF_IT_IS_WRONG}} | {{DETECTION_SIGNAL}} | {{MITIGATION_PLAN}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Acceptance Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Requirement Acceptance Oracle | `{{REQ_TEST_ORACLE_ARGV}}` | {{REQ_TEST_ORACLE_EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
