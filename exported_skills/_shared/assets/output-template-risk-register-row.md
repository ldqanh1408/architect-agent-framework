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
# {{RISK_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Risk Exposure & Treatment:** {{RISK_EVENT_EXPOSURE_AND_CONTROL_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This risk register entry aligns with ISO 31000:2018 (Risk Management), ISO/IEC 27005:2022 (Information Security Risk Management), and NIST SP 800-30 Rev. 1 (Guide for Conducting Risk Assessments). National or regional breach-notification or reporting statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Exposure Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Risk ID | `{{RISK_ID}}` | {{PROVENANCE_CLASS}} |
| Category (`security` / `reliability` / `compliance` / `economic` / `ai-safety`) | {{RISK_CATEGORY}} | {{PROVENANCE_CLASS}} |
| Affected Assets / Modules | {{AFFECTED_SCOPE}} | {{PROVENANCE_CLASS}} |
| Inherent Exposure (Likelihood x Impact) | {{INHERENT_EXPOSURE}} | {{PROVENANCE_CLASS}} |
| Residual Exposure After Controls | {{RESIDUAL_EXPOSURE}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/oscal-poam-control.schema.json`, `_shared/schemas/blocker-payload.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Treatment Decisions & Risk Appetite Thresholds {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `RISK-*` and `CTRL-*`).

| Decision ID | Treatment (`mitigate` / `transfer` / `avoid` / `accept`) | Compensating Control & Numeric KRI Trigger | Waiver Expiry Cap (days `<= 90`) | Approver Role |
|---|---|---|---:|---|
| `{{DECISION_ID}}` | {{TREATMENT_STRATEGY}} | {{COMPENSATING_CONTROL_AND_KRI}} | {{WAIVER_EXPIRY_DAYS}} | {{APPROVER_ROLE}} |

### Risk Invariants, What Breaks & Escalation Predicates

| Invariant ID | Observable Threshold / KRI (Detection) | What Breaks If Violated | Automated Escalation / Rollback Action |
|---|---|---|---|
| `{{INVARIANT_ID}}` | {{KRI_THRESHOLD}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{ESCALATION_ACTION}} |

### Alternatives Rejected (Treatment Options)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Risk Entry | `<= 350L` / `<= 2500` tok | `canonical` | `01-global-strategy/06-risks/` or Task SSOT; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

Remediation milestones and waiver expiries map 1:1 to `_shared/schemas/oscal-poam-control.schema.json` (`poam_id`, `control_id`, `weakness_source`, `risk_rating`, `milestones`, `scheduled_completion_date`, `waiver_expiry_max_days`, `status`), and unresolved high-severity blockers emit `_shared/schemas/blocker-payload.schema.json`.

| Concern | Owner | Typed Remediation / POA&M Handoff | Scheduled Completion Date | Blocked Until |
|---|---|---|---|---|
| {{REMEDIATION_CONCERN}} | {{RISK_OWNER}} | {{TYPED_POAM_HANDOFF}} | `{{COMPLETION_DATE_YYYY_MM_DD}}` | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Failure Modes & Open Unknowns {#risks}

| Sub-Risk / Unknown Ref | Failure Mode & Residual Exposure | Detection Signal | Mitigation / Rollback Circuit Breaker | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{SUBRISK_REF}}` | {{RESIDUAL_FAILURE_SCENARIO}} | {{DETECTION_SIGNAL}} | {{FALLBACK_CONTROL}} | {{SUBRISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{RISK_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| OSCAL POA&M Schema Gate | `python -B _shared/scripts/check_output_docs.py {{POAM_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_POAM}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
