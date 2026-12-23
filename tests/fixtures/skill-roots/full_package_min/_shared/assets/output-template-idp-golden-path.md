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
# {{GOLDEN_PATH_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{GOLDEN_PATH_PURPOSE_AND_PAVED_ROAD_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This Internal Developer Platform (IDP) Golden Path and devcontainer specification aligns with ISO/IEC/IEEE 12207:2017 (Software Life Cycle Processes), NIST SP 800-218 (SSDF), and SLSA v1.2 baseline provenance controls. National or regional regulatory mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Target Persona & Cognitive Load Boundaries {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Golden Path ID | `{{GOLDEN_PATH_ID}}` | {{PROVENANCE_CLASS}} |
| Workload Archetype | {{WORKLOAD_ARCHETYPE}} | {{PROVENANCE_CLASS}} |
| Target Developer Persona | {{DEVELOPER_PERSONA}} | {{PROVENANCE_CLASS}} |
| Max Required Catalog Inputs | {{MAX_CATALOG_INPUTS}} | {{PROVENANCE_CLASS}} |
| Time-to-First-Green-PR Target (min) | {{TTFG_PR_MINUTES}} | {{PROVENANCE_CLASS}} |
| Devcontainer Base Digest | `{{DEVCONTAINER_BASE_DIGEST}}` | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Paved-Road Scaffold, Guardrails & Escape Hatches {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `DX-*` and `ADR-*`, or `STAGE-*` and `ADR-*`, plus `SEAM-*`).

### Self-Service Catalog Inputs & Safe Defaults

| Input Key | Type & Constraints | Safe Default | Cognitive Load Justification | Policy Validation Rule |
|---|---|---|---|---|
| `{{INPUT_KEY}}` | {{INPUT_TYPE_CONSTRAINTS}} | `{{SAFE_DEFAULT}}` | {{COGNITIVE_LOAD_REASON}} | {{POLICY_VALIDATION_RULE}} |

### Policy-as-Code Guardrails & Devcontainer Contract

| Guardrail ID | Enforcement Point (Devcontainer / Pre-Commit / CI / Admission) | Policy Engine & Rule | Failure Behavior (Block / Auto-Fix / Warn) | Escape-Hatch Approval |
|---|---|---|---|---|
| `{{GUARDRAIL_ID}}` | {{ENFORCEMENT_POINT}} | {{POLICY_ENGINE_RULE}} | {{FAILURE_BEHAVIOR}} | {{ESCAPE_HATCH_APPROVER}} |

### Cognitive Load Boundaries & Off-Road Criteria

| Boundary Dimension | Paved-Road Guarantee | Hidden Platform Complexity | Supported Escape Hatch |
|---|---|---|---|
| {{BOUNDARY_DIMENSION}} | {{PAVED_ROAD_GUARANTEE}} | {{HIDDEN_COMPLEXITY}} | {{SUPPORTED_ESCAPE_HATCH}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Golden Path Spec | `<= 350L` / `<= 2500` tok | `canonical` | `architecture/03-cross-cutting/03-infrastructure/idp-golden-paths-spec.md`, `architecture/_onboarding/how-to/devcontainer-preview-env-guide.md`, or Task SSOT; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Scaffold Outputs, Devcontainer & Platform Handoffs {#interfaces}

| Provisioned Artifact / Hook | Producer Template Step | Downstream Platform Consumer | Contract Schema / Output Path | Owner |
|---|---|---|---|---|
| `{{PROVISIONED_ARTIFACT}}` | {{TEMPLATE_STEP}} | {{PLATFORM_CONSUMER}} | `{{CONTRACT_OUTPUT_PATH}}` | {{INTERFACE_OWNER}} |

## Risks, Golden Path Drift & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Scaffold Drift or Off-Road Divergence Impact | Mitigation / Automated Template Sync | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{IDP_RISK_DETAIL}} | {{TEMPLATE_SYNC_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{IDP_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Devcontainer & Scaffold Smoke Gate | `{{IDP_SMOKE_COMMAND}}` | {{EXIT_CODE_IDP_SMOKE}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
