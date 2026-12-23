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
# {{OSCAL_SSP_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{OSCAL_SSP_POAM_SCOPE_BOUNDARY_AND_OWNERSHIP}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This System Security Plan (SSP) control and Plan of Action and Milestones (POA&M) package specification binds to `_shared/schemas/oscal-ssp-profile.schema.json` and `_shared/schemas/oscal-poam-control.schema.json` (enforcing bounded `waiver_expiry_max_days <= 365` and `airgap_attestation`) and aligns with NIST OSCAL v1.1.2, NIST SP 800-53 Rev. 5, NIST SP 800-53A Rev. 5, NIST SP 800-137 (Information Security Continuous Monitoring), and ISO/IEC 27001:2022. National or regional authorization programs and statutory mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| SSP Package ID | `{{SSP_PACKAGE_ID}}` | {{PROVENANCE_CLASS}} |
| OSCAL Model Version | `1.1.2` | observed |
| Catalog & Profile Baseline | {{CATALOG_PROFILE_BASELINE}} | {{PROVENANCE_CLASS}} |
| System Boundary & Authorization Tier | {{SYSTEM_BOUNDARY_AND_TIER}} | {{PROVENANCE_CLASS}} |
| Continuous Monitoring Cadence | {{CONMON_CADENCE}} | {{PROVENANCE_CLASS}} |
| Air-Gap Attestation Mode (`connected` / `restricted-egress` / `airgap`) | {{AIRGAP_ATTESTATION_MODE}} | {{PROVENANCE_CLASS}} |
| Waiver Expiry Ceiling | `waiver_expiry_max_days <= 365` | observed |
| OSCAL SSP & POA&M Artifacts (`*oscal*`, `*poam*`) | `{{OSCAL_SSP_ARTIFACT_PATH}}`, `{{OSCAL_POAM_ARTIFACT_PATH}}` | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/oscal-ssp-profile.schema.json`, `_shared/schemas/oscal-poam-control.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## OSCAL Package Architecture & Control Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CTRL-*` and `ADR-*`, plus `SEAM-*`).

| Decision ID | Control Implementation & POA&M Rule | Assessment / Deviation Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | {{OSCAL_CONTROL_POAM_RULE}} | {{ASSESSMENT_OR_DEVIATION_TRIGGER}} | {{APPROVER_ROLE}} |

### Testable OSCAL & ConMon Invariants

State each invariant as a verifiable predicate; an invariant without a falsifiable test condition is a preference.

| Invariant ID | Predicate | Failure Mode if Violated | Executable Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | Every baseline control resolves to an OSCAL `implemented_requirements` entry with `implementation_status`, `responsible_roles`, `control_origination`, and cryptographic `evidence_sha256` | Incomplete SSP narrative or orphaned control ownership | {{OSCAL_SSP_COVERAGE_CHECK}} |
| `{{INVARIANT_ID}}` | Every non-satisfied, partial, or deviated control binds 1:1 to a POA&M item with `milestones`, `scheduled_completion_date`, compensating controls, and bounded `waiver_expiry_max_days <= 365` | Indefinite risk waivers or unmanaged security gaps | {{POAM_LINKAGE_CHECK}} |
| `{{INVARIANT_ID}}` | `airgap_attestation` declares deployment `mode` and, when `mode == "airgap"`, enforces `zero_external_calls_at_runtime: true`, `offline_artifact_bundle_verified: true`, and signed `artifact_bundle_sha256` | Undetected external egress or unverified offline bundle in air-gapped environments | {{AIRGAP_ATTESTATION_CHECK}} |
| `{{INVARIANT_ID}}` | Machine-readable OSCAL SSP (`*oscal*`) and POA&M (`*poam*`) bundles validate against `_shared/schemas/oscal-ssp-profile.schema.json` and `_shared/schemas/oscal-poam-control.schema.json` with zero errors | Assessment ingestion failure or broken control-to-POA&M cross-links | {{OSCAL_SCHEMA_VALIDATE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded SSP/POA&M Spec | `<= 350L` / `<= 2500` tok | `canonical` | Valid on Task SSOT slots and `02-domains/.../{module}/` seams (required single-file form on domain seams; never split domain seams) |
| Hub Document (`> 350L`, `shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`> 350L` split, `parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## SSP Control Statements, Evidence Bindings & POA&M Interfaces {#interfaces}

Machine-readable artifacts map 1:1 to `_shared/schemas/oscal-ssp-profile.schema.json` (`implemented_requirements`, `poam_items`, `airgap_attestation`) and `_shared/schemas/oscal-poam-control.schema.json` (`milestones`, `waiver_expiry_max_days <= 365`, `deviation_requests`, `evidence_sha256`).

### Control Implementation & Evidence Binding Matrix

| Control / Statement ID | Component UUID | Responsible Role | Implementation Status | Control Origination | Automated Evidence Ref & SHA-256 | Last Assessed (UTC) |
|---|---|---|---|---|---|---|
| `{{CONTROL_STATEMENT_ID}}` | `{{COMPONENT_UUID}}` | {{RESPONSIBLE_ROLE}} | {{IMPLEMENTATION_STATUS}} | {{CONTROL_ORIGINATION}} | `{{EVIDENCE_QUERY_OR_ARTIFACT}}` | `{{LAST_ASSESSED_UTC}}` |

### POA&M, Air-Gap Attestation & Risk-Acceptance Ledger

| POA&M ID | Related Control ID | Weakness / Deviation Summary | Risk Rating | Milestone Target Date | Waiver Max Days (`<= 365`) | Compensating Control & Sign-Off |
|---|---|---|---|---|---:|---|
| `{{POAM_ITEM_ID}}` | `{{RELATED_CONTROL_ID}}` | {{WEAKNESS_SUMMARY}} | {{RISK_SEVERITY}} | `{{MILESTONE_TARGET_DATE}}` | {{WAIVER_EXPIRY_DAYS}} | {{COMPENSATING_CONTROL}} / {{RISK_ACCEPTANCE_SIGNOFF}} |

## Risks, Trade-offs & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Narrative Drift, Stale Evidence or Air-Gap Impact | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{OSCAL_POAM_RISK_DETAIL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{OSCAL_POAM_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| OSCAL SSP Schema Gate | `python -B _shared/scripts/check_output_docs.py {{OSCAL_SSP_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_SSP_SCHEMA}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| OSCAL POAM Schema Gate | `python -B _shared/scripts/check_output_docs.py {{OSCAL_POAM_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_POAM_SCHEMA}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
