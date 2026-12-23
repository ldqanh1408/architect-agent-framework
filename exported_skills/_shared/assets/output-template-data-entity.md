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
# {{ENTITY_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Entity Scope & Single Writer:** {{ENTITY_SCOPE_SINGLE_WRITER_AND_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This data entity specification aligns with ISO/IEC 11179 (Metadata Registries), ISO/IEC 29100:2024 (Privacy Framework), ISO/IEC 27701:2025 (Privacy Information Management), and Open Data Contract Standard (`ODCS v3.2.0`). National or regional privacy and retention statutes are never hardcoded here; jurisdictional retention and erasure schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Identity Grain {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Entity ID | `{{ENTITY_ID}}` | {{PROVENANCE_CLASS}} |
| Primary & Natural Keys | `{{PRIMARY_AND_NATURAL_KEYS}}` | {{PROVENANCE_CLASS}} |
| Entity Grain (1 record represents) | {{ENTITY_GRAIN_DEFINITION}} | {{PROVENANCE_CLASS}} |
| Single Authoritative Writer | {{SINGLE_WRITER_COMPONENT}} | {{PROVENANCE_CLASS}} |
| Authoritative Schema | `_shared/schemas/odcs-data-contract.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Entity Lifecycle, Retention & Privacy Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `ENTITY-*` and `DATA-*`, or `ENTITY-*` and `PRIV-*`).

### Lifecycle & State Transitions

| State | Entry Trigger / Guard | Allowed Next States | Terminal / Purge Semantics |
|---|---|---|---|
| `{{ENTITY_STATE}}` | {{STATE_ENTRY_TRIGGER}} | {{ALLOWED_NEXT_STATES}} | {{TERMINAL_OR_PURGE_SEMANTICS}} |

### Invariants, Consistency & What Breaks If Violated

| Rule ID | Predicate & Consistency Model (`read-your-writes` / `snapshot` / `eventual`) | Privacy Class (`ISO/IEC 29100`) | Retention TTL & Erasure Method | What Breaks If Violated | Overlay Ref |
|---|---|---|---|---|---|
| `{{RULE_ID}}` | {{INVARIANT_AND_CONSISTENCY_MODEL}} | {{PRIVACY_SENSITIVITY_CLASS}} | {{RETENTION_TTL_AND_ERASURE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{OVERLAY_REF_OR_NONE}} |

### Alternatives Rejected (Grain, Consistency & Storage Model)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Entity Page | `<= 350L` / `<= 2500` tok | `canonical` | Domain seams (`11-aggregates/`, `14-data/`) stay unsharded; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## 3. Executable Boilerplate

```sql
{{EXECUTABLE_DDL_OR_DOCUMENT_SCHEMA}}
```

## Interfaces, Contracts & Handoffs {#interfaces}

Every entity contract maps 1:1 to `_shared/schemas/odcs-data-contract.schema.json` (`apiVersion`, `kind`, `id`, `version`, `status`, `schema`, `aiContext`, `quality`). Only the declared single writer mutates this entity; all other components consume projections or read contracts.

| Consumer / Projection | Access Mode (`read` / `append` / `projection`) | ODCS Quality SLA (freshness, completeness %) | Schema Evolution Rule (`backward` / `full`) | Owner |
|---|---|---|---|---|
| {{CONSUMER_COMPONENT}} | {{ACCESS_MODE}} | {{ODCS_QUALITY_SLA}} | {{SCHEMA_EVOLUTION_RULE}} | {{CONSUMER_OWNER}} |

## Risks, Failure Modes & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Consistency, Privacy, or Orphan-Write Impact) | Detection Signal | Mitigation / Rollback & Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{RISK_IMPACT_DETAIL}} | {{DETECTION_SIGNAL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ENTITY_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| ODCS Data Contract Schema Gate | `python -B _shared/scripts/check_output_docs.py {{ODCS_CONTRACT_PATH}} --strict` | {{EXIT_CODE_ODCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
