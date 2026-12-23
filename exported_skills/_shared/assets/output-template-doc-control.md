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
# {{REGISTER_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{REGISTER_SCOPE_OWNERSHIP_AND_CONTROL_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This controlled document specification aligns with ISO/IEC 27001:2022 Clause 7.5 (Documented Information), ISO/IEC 27002:2022 Controls 5.12/5.13/8.10, and ISO 15489-1:2016 Records Management. National or regional retention statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Register ID | `{{REGISTER_ID}}` | {{PROVENANCE_CLASS}} |
| Organization Scope | {{ORGANIZATION_SCOPE}} | {{PROVENANCE_CLASS}} |
| Authoritative Schema | `_shared/schemas/document-control-register.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Document Control Decisions & Retention Policy {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CTRL-*` and `ADR-*`, or `GOV-*` and `ADR-*`).

| Decision ID | Policy Rule | Lifecycle Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | {{CONTROL_AND_CLASSIFICATION_RULE}} | {{REVIEW_OR_RETENTION_TRIGGER}} | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Controlled Doc | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; never split domain seams under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Controlled Register, Provenance & Sharding Interfaces {#interfaces}

Every controlled document row maps 1:1 to `controlled_document` in `_shared/schemas/document-control-register.schema.json`.

| Doc ID [{{STABLE_ID}}] | Path | Version | Status | Classification | Owner | Approver | Last Reviewed | Cycle (d) | Retention & Disposal | LF SHA-256 |
|---|---|---|---|---|---|---|---|---:|---|---|
| `{{DOC_ID}}` | `{{DOC_PATH}}` | `{{DOC_VERSION}}` | {{DOC_STATUS}} | {{DOC_CLASSIFICATION}} | {{DOC_OWNER}} | {{DOC_APPROVER}} | `{{DOC_LAST_REVIEWED}}` | {{DOC_CYCLE_DAYS}} | {{RETENTION_AND_DISPOSAL_METHOD}} | `{{DOC_SHA256}}` |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Superseded Versions & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Impact & Superseded Document | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{RISK_OR_SUPERSEDED_DETAIL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Audit Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
