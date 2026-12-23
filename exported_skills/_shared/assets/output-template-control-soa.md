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
# {{SOA_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{SOA_BOUNDARY_SCOPE_AND_BASELINE_AUTHORITY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This Statement of Applicability (SoA) aligns with ISO/IEC 27001:2022 Clause 6.1.3(d), ISO/IEC 27002:2022 (Information Security Controls), NIST SP 800-53 Rev. 5, and NIST OSCAL 1.1.2. National or regional compliance mandates are never hardcoded here; jurisdictional regulatory schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Authorization Boundary {#context}

| Attribute | Value | Provenance |
|---|---|---|
| SoA / Profile ID | `{{SOA_ID}}` | {{PROVENANCE_CLASS}} |
| System & Authorization Boundary | {{AUTHORIZATION_BOUNDARY}} | {{PROVENANCE_CLASS}} |
| Control Baseline (`ISO/IEC 27002:2022` / `NIST SP 800-53 Rev. 5`) | {{CONTROL_BASELINE}} | {{PROVENANCE_CLASS}} |
| Impact Level | {{IMPACT_LEVEL}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/oscal-ssp-profile.schema.json`, `_shared/schemas/oscal-poam-control.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Control Applicability & Tailoring Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CTRL-*` and `GOV-*`, or `CTRL-*` and `ADR-*`).

| Control ID | Baseline Source | Applicable (`yes` / `no`) | Inclusion or Exclusion Justification | Implementation Status (`implemented` / `partial` / `planned` / `not-applicable`) | Approver |
|---|---|---|---|---|---|
| `{{CONTROL_ID}}` | {{BASELINE_SOURCE}} | {{APPLICABLE_FLAG}} | {{APPLICABILITY_JUSTIFICATION}} | {{IMPLEMENTATION_STATUS}} | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded SoA | `<= 350L` / `<= 2500` tok | `canonical` | `01-global-strategy/07-governance/` or Task SSOT; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (recommended for full Annex A / 800-53 baselines); list every shard in `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

Every control row maps 1:1 to `_shared/schemas/oscal-ssp-profile.schema.json` (`oscal_version`, `system_id`, `impact_level`, `control_baseline`, `implemented_requirements`, `poam_items`, `airgap_attestation`, `jurisdiction_overlay_ref`) and `_shared/schemas/oscal-poam-control.schema.json` for partial or planned items.

| Control ID | Responsible Component / Role | Technical Enforcement Mechanism | Evidence Artifact / Telemetry Source | POA&M Ref (if partial or planned) |
|---|---|---|---|---|
| `{{CONTROL_ID}}` | {{RESPONSIBLE_OWNER}} | {{ENFORCEMENT_MECHANISM}} | {{EVIDENCE_SOURCE}} | {{POAM_REF_OR_NONE}} |

## Risks, Trade-offs & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Exclusion / Gap Ref | Risk of Control Gap, Air-Gap Drift, or Waiver Expiry | Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{GAP_REF}}` | {{CONTROL_GAP_RISK}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{SOA_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| OSCAL SSP / POA&M Schema Gate | `python -B _shared/scripts/check_output_docs.py {{OSCAL_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_OSCAL}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
