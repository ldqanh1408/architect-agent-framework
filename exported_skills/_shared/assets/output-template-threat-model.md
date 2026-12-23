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
# {{THREAT_MODEL_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Trust Boundary & Threat Verdict:** {{THREAT_MODEL_SCOPE_AND_TRUST_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This threat model specification aligns with OWASP ASVS v5.0, OWASP Agentic Applications Top 10 (ASI01..ASI10) and OWASP Agentic Skills Top 10 (AST01..AST10), NIST SP 800-53 Rev. 5, NIST CSF 2.0, ISO/IEC 27001:2022, and `_shared/schemas/agent-authz-trifecta.schema.json`. National breach-disclosure statutes are never hardcoded here; jurisdictional notification schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Assets & Trust Boundaries {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Threat Model ID | `{{THREAT_MODEL_ID}}` | {{PROVENANCE_CLASS}} |
| Target System / Seam | `{{SYSTEM_OR_SEAM}}` | {{PROVENANCE_CLASS}} |
| Security Baseline | {{SECURITY_BASELINE}} (e.g., OWASP ASVS v5.0 / ISO/IEC 27001:2022) | observed |
| Data Classification Ceiling | {{DATA_CLASSIFICATION}} (public / internal / confidential / restricted) | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Trust Boundaries & Crossing Controls

| Boundary ID | Untrusted Source -> Protected Zone | Protocol & AuthN (e.g., OpenID FAPI 2.0 / mTLS) | Input Validation & Egress Policy |
|---|---|---|---|
| `{{BOUNDARY_ID}}` | {{TRUST_CROSSING_FLOW}} | {{PROTOCOL_AND_AUTHN}} | {{VALIDATION_AND_EGRESS_RULE}} |

## Security & Mitigation Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `THREAT-*` and `SEC-*`).

### Threat-to-Control Architecture

| Threat ID | Asset | STRIDE / OWASP Class | Likelihood / Impact | Selected Control & Compensating Defense | Owner |
|---|---|---|---|---|---|
| `{{THREAT_ID}}` | {{PROTECTED_ASSET}} | {{STRIDE_OR_OWASP_CLASS}} | {{LIKELIHOOD_IMPACT}} | {{SELECTED_SECURITY_CONTROL}} | {{CONTROL_OWNER}} |

### Alternatives Rejected (Architecture & Boundary Choices)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Threat Model | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot `03-cross-cutting/02-security/stride-threat-model-report.md`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Security Invariants, AuthZ & Handoff Interfaces {#interfaces}

### Enforceable Security Invariants & What Breaks If Violated

| Invariant ID [{{STABLE_ID}}] | Security Invariant & Numeric Bound | Failure Mode / What Breaks If Violated | Telemetry / SIEM Alert Ref |
|---|---|---|---|
| `{{SEC_INVARIANT_ID}}` | {{SECURITY_INVARIANT_BOUND}} | {{SECURITY_FAILURE_MODE}} | `{{SIEM_ALERT_REF}}` |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Residual Exposure & Open Unknowns {#risks}

| Risk / Residual Ref | Unmitigated Threat Vector & Severity | Detection Signal | Compensating Control, Rollback & Max Waiver TTL (`<= 90d`) | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{RESIDUAL_VECTOR_DETAIL}} | {{DETECTION_SIGNAL}} | {{COMPENSATING_CONTROL_AND_TTL}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Security Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Security & SARIF Gate | `{{SECURITY_VERIFY_CMD}}` | {{EXIT_CODE_SEC}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
