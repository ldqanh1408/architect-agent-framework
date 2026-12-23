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
# {{ARCHAEOLOGY_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Estate Findings & Strangler Scope:** {{BROWNFIELD_SYSTEM_SCOPE_AND_ARCHAEOLOGY_GOAL}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This brownfield codebase archaeology dossier aligns with ISO/IEC/IEEE 42010:2022 (Architecture Description) and ISO/IEC 25010:2023 (System and Software Quality Models). National or regional regulatory mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Observed Estate Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Dossier ID | `{{DOSSIER_ID}}` | {{PROVENANCE_CLASS}} |
| Repository / Estate Root | `{{REPO_OR_ESTATE_ROOT}}` | {{PROVENANCE_CLASS}} |
| Analyzed Commit / Baseline Digest | `{{BASELINE_COMMIT_OR_DIGEST}}` | {{PROVENANCE_CLASS}} |
| Analysis Method | {{ANALYSIS_METHOD}} | {{PROVENANCE_CLASS}} |
| Exclusion / Blind-Spot Boundary | {{BLIND_SPOT_BOUNDARY}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Coupling Hotspots, Strangler Seams & Refactoring Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `DEP-*` and `ADR-*`, plus `SEAM-*`).

### Reverse-Engineered Component Inventory

| Component ID | Code Path / Module | Observed Runtime Role | Callers / Callees Count | Complexity / Churn Hotspot Score | Provenance |
|---|---|---|---|---|---|
| `{{COMPONENT_ID}}` | `{{CODE_PATH}}` | {{OBSERVED_RUNTIME_ROLE}} | {{CALLERS_CALLEES_COUNT}} | {{HOTSPOT_SCORE}} | {{PROVENANCE_CLASS}} |

### Implicit Coupling & Behavioral Hotspots

| Hotspot ID | Coupled Components | Hidden Mechanism (Shared DB / Global State / Timing) | Failure Blast Radius | Decoupling Decision Ref |
|---|---|---|---|---|
| `{{HOTSPOT_ID}}` | {{COUPLED_COMPONENTS}} | {{HIDDEN_COUPLING_MECHANISM}} | {{FAILURE_BLAST_RADIUS}} | `{{DECOUPLING_DECISION_REF}}` |

### Data-Ownership Friction Matrix & Alternatives Rejected

| Store / Table / Topic | Observed Writer(s) | Observed Reader(s) | Schema / Transaction Friction (What Breaks) | Target Single-Writer Owner |
|---|---|---|---|---|
| `{{DATA_STORE_REF}}` | {{OBSERVED_WRITERS}} | {{OBSERVED_READERS}} | {{OWNERSHIP_FRICTION_DETAIL}} | {{TARGET_SINGLE_WRITER}} |

| Extraction Option Rejected | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Dossier | `<= 350L` / `<= 2500` tok | `canonical` | `architecture/00-system-views/07-development/as-is-codebase-archaeology.md` (`00-system-views/07-development/` or Task SSOT); `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Strangler Seam Map & Extraction Interfaces {#interfaces}

| Seam ID | Legacy Source Boundary | Target Extraction Interface | Interception Pattern (Proxy / ACL / CDC) | Parity Oracle | Blocked Until |
|---|---|---|---|---|---|
| `{{SEAM_ID}}` | {{LEGACY_SOURCE_BOUNDARY}} | {{TARGET_EXTRACTION_INTERFACE}} | {{INTERCEPTION_PATTERN}} | {{PARITY_ORACLE}} | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Technical Debt & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Archaeology Blind Spot or Regression Hazard) | Detection Signal | Mitigation / Characterization Test & Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{ARCHAEOLOGY_RISK_DETAIL}} | {{DETECTION_SIGNAL}} | {{CHARACTERIZATION_PLAN}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ARCHAEOLOGY_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Characterization & Call-Graph Gate | `{{ARCHAEOLOGY_SCAN_COMMAND}}` | {{EXIT_CODE_SCAN}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
