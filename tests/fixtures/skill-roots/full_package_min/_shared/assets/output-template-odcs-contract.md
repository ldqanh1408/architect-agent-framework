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
# {{ODCS_CONTRACT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Data Product & Contract:** {{ODCS_CONTRACT_SCOPE_AND_DATA_PRODUCT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This data contract specification aligns with Open Data Contract Standard (ODCS v3.2.0 / `odcs-v3-2`), `_shared/schemas/odcs-data-contract.schema.json`, ISO/IEC 5259-2:2024 (Data Quality for Analytics and ML), ISO/IEC 25012:2008 (Data Quality Model), ISO/IEC 11179-3:2023 (Metadata Registries), and ISO/IEC 27701:2025 (Privacy Information Management System). National privacy retention or erasure statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Data Product Metadata {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Contract ID | `{{ODCS_CONTRACT_ID}}` | {{PROVENANCE_CLASS}} |
| ODCS API Version | `v3.2.0` (`odcs-v3-2`) | observed |
| Contract Semantic Version | `{{CONTRACT_SEMVER}}` | {{PROVENANCE_CLASS}} |
| Lifecycle Status | {{CONTRACT_STATUS}} (proposed / draft / active / deprecated / retired) | {{PROVENANCE_CLASS}} |
| Domain & Data Product | {{DOMAIN_AND_DATA_PRODUCT}} | {{PROVENANCE_CLASS}} |
| Authoritative ODCS Artifact | `{{ODCS_ARTIFACT_PATH}}` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Schema, aiContext & Governance Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `DATA-*` and `GOV-*`).

### ODCS v3.2.0 aiContext, Type & Server Binding Rules

| Policy Area | Normative Rule | Binding Target (Iceberg REST / SAP HANA / Kafka) | What Breaks If Violated | Owner |
|---|---|---|---|---|
| `aiContext` & Lineage | Declare `purpose`, `intendedUse`, `prohibitedUses[]`, `semanticLayerRef`, `ragEligible`, `piiMasked`, and `promptInjectionGuard`; enforce `vector` (`dimensions`, `metric`, `embeddingModel`) and `map` (`keyType`, `valueType`) logical types | `{{SERVER_BINDING_TARGET}}` | {{WHAT_BREAKS_IF_VIOLATED}} | {{DATA_PRODUCT_OWNER}} |

### Alternatives Rejected (Contract & Quality Policy)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded ODCS Spec | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot `02-domains/_shared-contracts/01-data/odcs-data-contract-spec.md`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Physical Schema, Quality Rules & SLA Interfaces {#interfaces}

### Dataset Schema & Field Classification

| Field / Object [{{STABLE_ID}}] | Logical Type | Physical Type | Semantic Type / Enum Ref | Classification | Masking & Retention (d) |
|---|---|---|---|---|---|
| `{{FIELD_NAME}}` | `{{LOGICAL_TYPE}}` | `{{PHYSICAL_TYPE}}` | `{{SEMANTIC_TYPE_OR_ENUM}}` | {{DATA_CLASSIFICATION}} (public / internal / confidential / restricted / pii / phi / pci) | {{MASKING_AND_RETENTION}} |

### Executable Quality Rules & SLA Targets

| Rule ID | Quality Dimension | Predicate / SQL Check | Threshold & Unit | Severity |
|---|---|---|---|---|
| `{{QUALITY_RULE_ID}}` | {{QUALITY_DIMENSION}} (completeness / freshness / validity / uniqueness / accuracy) | `{{QUALITY_CHECK_PREDICATE}}` | `{{QUALITY_THRESHOLD}}` | {{QUALITY_SEVERITY}} (info / warning / error / critical) |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Schema Drift & Open Unknowns {#risks}

| Drift / Unknown Ref | Failure Mode (Breaking Column / Producer Risk) | Detection Signal | Quarantine / DLQ / Rollback Rule | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{SCHEMA_DRIFT_DETAIL}} | {{DETECTION_SIGNAL}} | {{QUARANTINE_AND_MIGRATION_RULE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & ODCS Schema Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| ODCS v3.2.0 Schema Gate | `python -B _shared/scripts/check_output_docs.py {{ODCS_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_ODCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
