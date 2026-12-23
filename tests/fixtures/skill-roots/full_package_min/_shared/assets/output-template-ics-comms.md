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
diataxis_quadrant: "how-to"
---
# {{ICS_RUNBOOK_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{ICS_RUNBOOK_OPERATIONAL_SCOPE_AND_COMMAND_AUTHORITY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This Incident Command System (ICS) operations, incident response, and status communications runbook aligns with ISO/IEC 27035-1:2023 (Information Security Incident Management), ISO 22301:2019 (Business Continuity), NIST SP 800-61r3, and ICS command-staff role separation. National or regional breach and outage notification deadlines are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Runbook ID | `{{RUNBOOK_ID}}` | {{PROVENANCE_CLASS}} |
| Service / Operational Scope | {{SERVICE_OPERATIONAL_SCOPE}} | {{PROVENANCE_CLASS}} |
| Primary Command Channel & War Room | {{COMMAND_CHANNEL_AND_WAR_ROOM}} | {{PROVENANCE_CLASS}} |
| Out-of-Band Fallback Channel | {{OOB_FALLBACK_CHANNEL}} | {{PROVENANCE_CLASS}} |
| Status Page Publishing Authority | {{STATUS_PAGE_AUTHORITY}} | {{PROVENANCE_CLASS}} |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## ICS Severity Model, Command Rules & Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `OPS-*` and `ADR-*`, plus `SEAM-*`).

### Severity & Escalation Matrix

| Severity Tier | Blast Radius & SLO Impact | Incident Commander Activation | Internal Update Cadence | External Status Cadence | Executive / Legal Escalation |
|---|---|---|---|---|---|
| `{{SEVERITY_TIER}}` | {{BLAST_RADIUS_SLO_IMPACT}} | {{IC_ACTIVATION_SLA}} | {{INTERNAL_CADENCE}} | {{EXTERNAL_CADENCE}} | {{EXEC_LEGAL_ESCALATION}} |

### Testable Operational & Comms Invariants

State each invariant as a verifiable predicate; an invariant without a falsifiable test condition is a preference.

| Invariant ID | Predicate | Failure Mode if Violated | Executable Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | Exactly one active Incident Commander holds command authority per incident, with explicit acknowledged shift handoff logged in the incident timeline | Split-brain command or conflicting remediation actions | {{ICS_HANDOFF_AUDIT}} |
| `{{INVARIANT_ID}}` | Containment and killswitch procedures execute immediately upon confirmed active data loss or safety impact without waiting for full root-cause analysis | Prolonged blast radius and compounding customer impact | {{CONTAINMENT_DRILL_CHECK}} |
| `{{INVARIANT_ID}}` | External status updates publish only approved factual templates containing observed impact, active mitigation, and next update UTC timestamp with zero speculative root cause | Premature disclosure, customer confusion, or unverified claims | {{COMMS_TEMPLATE_CHECK}} |
| `{{INVARIANT_ID}}` | Every high-severity incident produces a blameless post-incident review with owned, time-bounded corrective actions within the declared SLA | Recurring incidents without systemic remediation | {{PIR_SLA_AUDIT}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded ICS Runbook | `<= 350L` / `<= 2500` tok | `canonical` | Valid on Task SSOT slots and `02-domains/.../{module}/` seams (required single-file form on domain seams; never split domain seams) |
| Hub Document (`> 350L`, `shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`> 350L` split, `parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## ICS Role Matrix, Status Comms & Containment Interfaces {#interfaces}

### ICS Command Roles & Shift Handoff

| ICS Role | Primary Duty | Pager / Rotation Target | Authority Boundary | Shift Handoff Artifact |
|---|---|---|---|---|
| {{ICS_ROLE}} | {{ICS_PRIMARY_DUTY}} | `{{PAGER_ROTATION}}` | {{AUTHORITY_BOUNDARY}} | `{{HANDOFF_ARTIFACT}}` |

### Customer Status Page & Stakeholder Templates

| Lifecycle Phase (Investigating / Identified / Monitoring / Resolved) | Target Audience | Required Fields & Prohibited Claims | Approval Gate | Comms SLA |
|---|---|---|---|---|
| {{INCIDENT_LIFECYCLE_PHASE}} | {{TARGET_AUDIENCE}} | {{REQUIRED_FIELDS_AND_PROHIBITIONS}} | {{COMMS_APPROVAL_GATE}} | {{COMMS_SLA}} |

### Containment & Killswitch Checklist

| Control / Killswitch ID | Target Subsystem | Precondition & Blast Radius | Execution Command / Runbook Ref | Rollback / Recovery Verification |
|---|---|---|---|---|
| `{{KILLSWITCH_ID}}` | {{TARGET_SUBSYSTEM}} | {{PRECONDITION_BLAST_RADIUS}} | `{{EXECUTION_RUNBOOK_REF}}` | {{RECOVERY_VERIFICATION}} |

## Risks, Trade-offs & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Command Split, Channel Outage or Disclosure Impact | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{ICS_COMMS_RISK_DETAIL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ICS_COMMS_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
