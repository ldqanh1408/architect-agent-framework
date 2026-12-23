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
diataxis_quadrant: "explanation"
---
# {{SERVICE_BLUEPRINT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Journey & Capability Scope:** {{SERVICE_BLUEPRINT_JOURNEY_BOUNDARY_AND_CAPABILITY_SCOPE}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This service blueprint aligns with ISO/IEC 20000-1:2018 (Service Management), ISO 9241-210:2019 (Human-Centred Design for Interactive Systems), W3C WCAG 2.2 Level AA (Accessibility), and ISO/IEC/IEEE 42010:2022 (Architecture Description). National or regional consumer-protection or accessibility statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Actor Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Blueprint ID | `{{BLUEPRINT_ID}}` | {{PROVENANCE_CLASS}} |
| Primary Actor / Customer Persona | {{ACTOR_PERSONA}} | {{PROVENANCE_CLASS}} |
| Entry Trigger & Terminal Outcome | {{ENTRY_AND_OUTCOME}} | {{PROVENANCE_CLASS}} |
| End-to-End SLA / Latency Budget | {{E2E_SLA_BUDGET}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/handoff-envelope.schema.json`, `_shared/schemas/catalog-info.schema.json`, `_shared/schemas/openslo-burnrate.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Journey Stages, Line-of-Visibility & Failure Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CAP-*` and `STAGE-*`, or `STREAM-*` and `CAP-*`).

### Service Blueprint Stage Matrix

| Stage | User Action & Physical / Digital Evidence | Frontstage Touchpoint (line of interaction) | Backstage Process (line of visibility) | Support Systems & Policies (line of internal interaction) | Stage SLA, What Breaks & Failure Recovery |
|---|---|---|---|---|---|
| {{STAGE_NAME}} | {{USER_ACTION_AND_EVIDENCE}} | {{FRONTSTAGE_TOUCHPOINT}} | {{BACKSTAGE_PROCESS}} | {{SUPPORT_SYSTEMS_AND_POLICIES}} | {{STAGE_SLA_AND_RECOVERY}} |

### Alternatives Rejected (Journey & Service Boundary)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Blueprint | `<= 350L` / `<= 2500` tok | `canonical` | Domain seams (`11-capabilities/`, `12-value-streams/`) stay unsharded; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

Owning services map 1:1 to `_shared/schemas/catalog-info.schema.json` (`apiVersion`, `kind`, `metadata`, `spec`, `relations`), stage latency budgets map to `_shared/schemas/openslo-burnrate.schema.json`, and inter-stage payloads map to `_shared/schemas/handoff-envelope.schema.json`.

| Stage Boundary | Upstream Owner | Downstream Owner | Typed Handoff Contract | Compensation / Dead-Letter Behavior |
|---|---|---|---|---|
| {{STAGE_BOUNDARY}} | {{UPSTREAM_OWNER}} | {{DOWNSTREAM_OWNER}} | {{TYPED_HANDOFF_CONTRACT}} | {{COMPENSATION_BEHAVIOR}} |

## Risks, Trade-offs & Open Unknowns {#risks}

| Bottleneck / Unknown Ref | Failure Mode (Wait State, Accessibility, or Backstage Failure) | Detection Signal | Fallback / Async Recovery & Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{BOTTLENECK_REF}}` | {{FAILURE_POINT_DETAIL}} | {{DETECTION_SIGNAL}} | {{ASYNC_RECOVERY_FALLBACK}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{BLUEPRINT_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
