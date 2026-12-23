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
# {{CBOM_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{CBOM_SCOPE_AND_PQC_TRANSITION_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This Cryptographic Bill of Materials (CBOM) and Post-Quantum Cryptography (PQC) migration dossier aligns with NIST FIPS 203 (Module-Lattice KEM / ML KEM), NIST FIPS 204 (Module-Lattice DSA / ML DSA), NIST FIPS 205 (Stateless Hash-Based DSA / SLH DSA), CycloneDX 1.7 (`specVersion: "1.7"`), ISO/IEC 27002:2022 Control 8.24, and ISO/IEC 19790:2012. National or regional cryptographic mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Cryptographic Estate Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Cryptographic Inventory ID | `{{CRYPTO_INVENTORY_ID}}` | {{PROVENANCE_CLASS}} |
| System / Environment Scope | {{SYSTEM_SCOPE}} | {{PROVENANCE_CLASS}} |
| CBOM Format Standard | CycloneDX 1.7 CBOM (`specVersion: "1.7"`) | observed |
| Authoritative Schema | `_shared/schemas/cbom.schema.json` | observed |
| HNDL Exposure Window (Years) | {{HNDL_EXPOSURE_YEARS}} | {{PROVENANCE_CLASS}} |
| Target PQC Readiness Milestone | {{TARGET_PQC_MILESTONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Crypto-Agility Decisions, PQC Mapping & Key Rotation {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CRYPTO-*` and `ADR-*`, plus `SEAM-*`).

Every `crypto_asset` row maps 1:1 to `_shared/schemas/cbom.schema.json` (`specVersion` const `"1.7"`), requiring `algorithmFamily`, `migration_owner`, and `citations`, plus conditional `hndl_exposure_tier` and `migration_plan` whenever an asset is `quantum_vulnerable` or `deprecated`.

### Cryptographic Asset & Algorithm Inventory (`crypto_asset`)

| Asset ID | Component / Endpoint | `algorithmFamily` & Key Size | Usage Context (TLS / Sign / KDF / At-Rest) | `quantum_vulnerable` / `deprecated` | `hndl_exposure_tier` (if vulnerable/deprecated) | `migration_owner` | `citations` |
|---|---|---|---|---|---|---|---|
| `{{ASSET_ID}}` | {{COMPONENT_OR_ENDPOINT}} | {{ALGORITHM_FAMILY_AND_KEY_SIZE}} | {{USAGE_CONTEXT}} | {{QUANTUM_OR_DEPRECATED_STATUS}} | {{HNDL_EXPOSURE_TIER}} | {{MIGRATION_OWNER}} | `{{ASSET_CITATIONS}}` |

### Hybrid TLS, PQC `migration_plan` & Key Rotation Lifecycle

| Plan ID | Protocol / Key Store | Target NIST PQC & `migration_plan` (if vulnerable/deprecated) | Hybrid Mode (Classical + FIPS 203/204 PQC) | Rotation Cadence (d) | Hardware / HSM Dependency | Cutover Gate |
|---|---|---|---|---:|---|---|
| `{{PLAN_ID}}` | {{PROTOCOL_OR_KEYSTORE}} | {{TARGET_PQC_MIGRATION_PLAN}} | {{HYBRID_MODE_SPEC}} | {{ROTATION_CADENCE_DAYS}} | {{HSM_DEPENDENCY}} | {{CUTOVER_GATE}} |

### Crypto-Agility Invariants

| Invariant ID | Predicate | Failure Mode if Violated | Executable Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | {{INVARIANT_PREDICATE}} | {{VIOLATION_FAILURE_MODE}} | {{EXECUTABLE_CHECK}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded CBOM Dossier | `<= 350L` / `<= 2500` tok | `canonical` | `architecture/03-cross-cutting/02-security/cbom-pqc-crypto-agility.md` (`03-cross-cutting/02-security/` or Task SSOT); `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Cryptographic Interfaces, KMS Contracts & Handoffs {#interfaces}

| Interface / Boundary | Owning Component | Negotiated Cipher / Signature Suite | Legacy Fallback Policy | Blocked Until |
|---|---|---|---|---|
| `{{INTERFACE_ID}}` | {{OWNING_COMPONENT}} | {{NEGOTIATED_SUITE}} | {{LEGACY_FALLBACK_POLICY}} | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Algorithm Deprecation & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | HNDL, Handshake Size, or Legacy Client Impact | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{PQC_RISK_DETAIL}} | {{COMPENSATING_CONTROL}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CBOM_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| CBOM CycloneDX 1.7 & Cipher Scan Gate | `{{CBOM_SCAN_COMMAND}}` | {{EXIT_CODE_CBOM_SCAN}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
