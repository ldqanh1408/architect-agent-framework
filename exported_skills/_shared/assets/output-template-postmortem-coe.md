---
generated: true
primary_layer: "content"
produced_by: "{{PRODUCED_BY}}"
run: "{{RUN_ID}}"
source_digest: "{{SOURCE_DIGEST}}"
source_hashes: []
last_reviewed: "{{LAST_REVIEWED_YYYY_MM_DD}}"
review_cycle_days: 180
ssot_topic: "{{SSOT_TOPIC}}"
authority_role: "canonical"
diataxis_quadrant: "explanation"
---
# {{POSTMORTEM_COE_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Incident Summary & Impact:** {{INCIDENT_SUMMARY_IMPACT_AND_BLAMELESS_SCOPE}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This blameless postmortem and correction-of-errors (COE) record aligns with NIST SP 800-61r3 (Incident Response), ISO/IEC 27035-1/2:2023 (Information Security Incident Management), ISO 22301:2019 (Business Continuity), and OpenSLO v1 multi-window error-budget burn-rate accountability (`_shared/schemas/openslo-burnrate.schema.json`). Mandatory national or regional incident-notification timelines are never hardcoded here; jurisdictional reporting windows bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Timeline & Blast Radius {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Incident / COE ID | `{{INCIDENT_ID}}` | {{PROVENANCE_CLASS}} |
| Severity Class | {{SEVERITY_CLASS}} (Sev1 / Sev2 / Sev3) | observed |
| Detection & Recovery | `MTTD={{MTTD_MINUTES}}m`; `MTTR={{MTTR_MINUTES}}m` | observed |
| Error Budget Burn | `{{ERROR_BUDGET_BURN_PCT}}%` of rolling window | derived |
| Blast-Radius Isolation Unit | {{ISOLATION_UNIT}} (cell / zone / region / tenant_shard / cluster) | observed |
| Incident Commander | {{INCIDENT_COMMANDER}} | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### UTC Incident Chronology

| UTC Timestamp | Actor / Signal | Observed Event or Action | Evidence / Log Digest |
|---|---|---|---|
| `{{EVENT_TIMESTAMP_UTC}}` | {{EVENT_ACTOR_OR_ALERT}} | {{OBSERVED_EVENT_ACTION}} | `{{LOG_OR_TRACE_DIGEST}}` |

## Contributing Factors & Systemic Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `OPS-*` and `RES-*`); preserve blameless systems framing centered on missing invariants, detection latency, and blast-radius bounds.

### Blameless Causal Analysis & Systemic Controls

| Factor ID | Causal Category | Failure Mode & Missing Invariant (What Breaks If Violated) | Detection Gap / Signal | Systemic Control & Mitigation Change |
|---|---|---|---|---|
| `{{FACTOR_ID}}` | {{CAUSAL_CATEGORY}} (Trigger / Amplifier / Detection Gap / Blast Radius) | {{MISSING_INVARIANT_DETAIL}} | {{DETECTION_GAP_OR_SIGNAL}} | {{SYSTEMIC_CONTROL_CHANGE}} |

### Alternatives Rejected (Remediation Options)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Postmortem COE | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot `04-delivery/03-ops/postmortem-coe-template.md`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Corrective Actions, Fitness Gates & Handoffs {#interfaces}

### Bounded Corrective Actions & Fitness Gates

| Action ID [{{STABLE_ID}}] | Action Type (Prevent / Detect / Mitigate / Fitness Gate) | Owner | Target Artifact / Seam | Due Date (YYYY-MM-DD) | Verification Oracle |
|---|---|---|---|---|---|
| `{{ACTION_ID}}` | {{ACTION_TYPE}} | {{ACTION_OWNER}} | `{{TARGET_SEAM_PATH}}` | `{{ACTION_DUE_DATE}}` | `{{ACTION_ORACLE_CMD}}` |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Recurrence Vectors & Open Unknowns {#risks}

| Recurrence Risk Ref | Unpatched Failure Mode or Latent Condition | Detection Signal | Mitigation / Rollback & Escalation Trigger | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{LATENT_RECURRENCE_DETAIL}} | {{DETECTION_SIGNAL}} | {{COMPENSATING_GUARDRAIL}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Regression Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Regression / Chaos Drill Gate | `{{REGRESSION_VERIFY_CMD}}` | {{EXIT_CODE_REGRESSION}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
