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
# {{TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Artifact Scope & Contract:** {{THE_ARTIFACT_ITS_SCOPE_AND_WHAT_IT_RULES_OUT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This artifact specification aligns with ISO/IEC/IEEE 42010:2022 (Architecture Description) and ISO/IEC 27001:2022 Clause 7.5 (Documented Information). National or regional regulatory mandates are never hardcoded here; jurisdictional compliance schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

{{THE_ARTIFACT_CONTENT_AND_ITS_BOUNDARY}}

| Attribute | Value | Provenance |
|---|---|---|
| Artifact ID | `{{STABLE_ID}}` | {{PROVENANCE_CLASS}} |
| Scope & Boundary | {{ARTIFACT_BOUNDARY_SUMMARY}} | {{PROVENANCE_CLASS}} |
| Authoritative Schema | {{AUTHORITATIVE_SCHEMA_OR_NONE}} | observed |
| Handoff Envelope Schema | `_shared/schemas/handoff-envelope.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Artifact Contents Inventory

| Section | What It Records | Owner | Provenance |
|---|---|---|---|
| {{SECTION}} | {{RECORDS}} | {{OWNER}} | {{PROVENANCE_CLASS}} |

## Architectural Decisions & Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `ENTITY-*` and `ADR-*`, or `GOV-*` and `ADR-*`).

### Testable Artifact Invariants & What Breaks If Violated

State each as a verifiable invariant the rest of the system can be checked against, not as prose. An invariant nobody can test is a preference.

| Invariant ID | Quantified Rule | What Breaks If Violated | Detection / Verification Ref |
|---|---|---|---|
| `{{STABLE_ID}}-1` | {{INVARIANT_NAME}} — {{WHAT_MUST_HOLD}} | {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}} | `{{VERIFICATION_REF}}` |

### Architectural Decision Ledger & Alternatives Rejected

| Decision ID | Chosen Option & Rationale (Why This Over Alternatives) | Alternatives Rejected | Reversal Trigger | Approver |
|---|---|---|---|---|
| `{{DECISION_ID}}` | {{DECISION_AND_RATIONALE}} | {{REJECTED_ALTERNATIVES}} | {{REVIEW_OR_CHANGE_TRIGGER}} | {{APPROVER_ROLE}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Artifact | `<= 350L` / `<= 2500` tok | `canonical` | Allowed on Task SSOT slots and domain seams (`02-domains/.../{module}/`) as a single unsharded file |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); lists every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

| Concern | Owner | Handoff Payload (Typed) | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Failure Modes & Open Unknowns {#risks}

Record every unresolved assumption or upstream dependency as a typed blocker conforming to `_shared/schemas/blocker-payload.schema.json`; never substitute unverified guesses for missing evidence.

| Risk / Unknown Ref | Failure Mode & Blast Radius | Detection Signal | Mitigation / Rollback & Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{RISK_OR_TRADEOFF_DETAIL}} | {{DETECTION_SIGNAL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

### Open Handoff & Blocker Payloads

{{REQUEST_PAYLOADS_OR_NONE}}

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| {{GATE}} | `{{ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
