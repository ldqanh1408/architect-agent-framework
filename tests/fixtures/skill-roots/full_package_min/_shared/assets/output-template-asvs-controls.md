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
# {{ASVS_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{ASVS_TARGET_PROFILE_AND_SECURITY_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This application security verification matrix aligns with OWASP ASVS v5.0, ISO/IEC 27001:2022 Annex A, and NIST SP 800-218 (SSDF). National or regional security and privacy statutes are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Target Assurance Level & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| ASVS Profile ID | `{{ASVS_PROFILE_ID}}` | {{PROVENANCE_CLASS}} |
| Target ASVS v5.0 Level (L1/L2/L3) | {{TARGET_ASVS_LEVEL}} | {{PROVENANCE_CLASS}} |
| Application / Service Boundary | {{APPLICATION_BOUNDARY}} | {{PROVENANCE_CLASS}} |
| Threat Model Reference | `{{THREAT_MODEL_REF}}` | {{PROVENANCE_CLASS}} |
| SARIF / CI Gate Pipeline | `{{CI_PIPELINE_REF}}` | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## ASVS v5.0 Control Mapping & Waiver Governance {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CTRL-*` and `ADR-*`, plus `SEAM-*`).

### OWASP ASVS v5.0 Control Verification Matrix

| Control ID | ASVS v5.0 Chapter & Requirement | Target Level (L1/L2/L3) | Verification Method (SAST / DAST / IAST / Manual) | Bound Automated Gate / Rule | Status |
|---|---|---|---|---|---|
| `{{CONTROL_ID}}` | {{ASVS_CHAPTER_REQUIREMENT}} | {{CONTROL_LEVEL}} | {{VERIFICATION_METHOD}} | {{AUTOMATED_GATE_RULE}} | {{CONTROL_STATUS}} |

### Waiver & Exception Governance

| Waiver ID | Control ID | Compensating Control | Max Expiry (<= 90d) | Approving Roles | Renewal Blocker |
|---|---|---|---|---|---|
| `{{WAIVER_ID}}` | `{{WAIVED_CONTROL_ID}}` | {{COMPENSATING_CONTROL}} | `{{WAIVER_EXPIRY_YYYY_MM_DD}}` | {{APPROVING_ROLES}} | {{RENEWAL_BLOCKER}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded ASVS Matrix | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot or `03-cross-cutting/`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Security Gate Contracts & Pipeline Handoffs {#interfaces}

| Gate Stage | Producer Tool (SAST / DAST / IAST / SCA) | SARIF 2.1.0 / Receipt Contract | Blocking Severity Threshold | Bypass / Waiver Guard |
|---|---|---|---|---|
| {{GATE_STAGE}} | {{PRODUCER_TOOL}} | `{{SARIF_OR_RECEIPT_CONTRACT}}` | {{BLOCKING_SEVERITY}} | {{BYPASS_WAIVER_GUARD}} |

## Risks, Unverified Controls & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Exposure or Verification Gap | Compensating Control / Remediation Plan | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{ASVS_RISK_DETAIL}} | {{REMEDIATION_PLAN}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ASVS_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| ASVS SARIF Ingestion Gate | `{{ASVS_GATE_COMMAND}}` | {{EXIT_CODE_ASVS_GATE}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
