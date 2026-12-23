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
# {{ATTESTATION_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{SUPPLY_CHAIN_ATTESTATION_SCOPE_AND_TRUST_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This supply-chain attestation specification aligns with SLSA v1.2 (Build and Source Tracks), CycloneDX 1.7 (`specVersion: "1.7"`), OpenVEX v0.2.0 (`openvex_version: "0.2.0"`), NIST SP 800-218 (SSDF), and ISO/IEC 5230:2020. National or regional supply-chain mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Trust Root & Track Targets {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Attestation Policy ID | `{{ATTESTATION_POLICY_ID}}` | {{PROVENANCE_CLASS}} |
| Artifact / Release Scope | {{ARTIFACT_SCOPE}} | {{PROVENANCE_CLASS}} |
| Authoritative Schema | `_shared/schemas/slsa12-vex-sbom.schema.json` | observed |
| Target SLSA v1.2 Build Level | {{SLSA_BUILD_LEVEL}} | {{PROVENANCE_CLASS}} |
| Target SLSA v1.2 Source Level | {{SLSA_SOURCE_LEVEL}} | {{PROVENANCE_CLASS}} |
| SBOM & VEX Formats | CycloneDX 1.7 (`specVersion: "1.7"`), OpenVEX v0.2.0 (`openvex_version: "0.2.0"`) | observed |
| Signing Root / Trust Anchor | `{{TRUST_ANCHOR_REF}}` | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## SLSA v1.2 Provenance, Signing & OpenVEX Triage Policy {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `AUDIT-*` and `ADR-*`, or `VEX-*` and `ADR-*`, plus `SEAM-*`).

Every provenance, SBOM, and exploitability record maps 1:1 to `_shared/schemas/slsa12-vex-sbom.schema.json` (`slsa_track.source`, `slsa_track.build`, `sbom_ref.specVersion: "1.7"`, and `vex_document.openvex_version: "0.2.0"`).

### SLSA v1.2 Source Track Provenance (`slsa_track.source`)

| Source ID | `source_repo_uri` | `verified_commit_digest` | `two_party_review_policy` | SLSA v1.2 Source Level |
|---|---|---|---|---|
| `{{SOURCE_TRACK_ID}}` | `{{SOURCE_REPO_URI}}` | `{{VERIFIED_COMMIT_DIGEST}}` | {{TWO_PARTY_REVIEW_POLICY}} | {{SLSA_SOURCE_LEVEL}} |

### Hermetic Build Provenance & Artifact Digest Signing (`slsa_track.build`)

| Artifact / Subject | SHA-256 Digest | SLSA v1.2 Builder Identity | Hermetic / Isolated Controls | Signature & Transparency Log Ref |
|---|---|---|---|---|
| `{{ARTIFACT_SUBJECT}}` | `{{ARTIFACT_SHA256}}` | `{{BUILDER_IDENTITY}}` | {{HERMETIC_CONTROLS}} | `{{SIGNATURE_LOG_REF}}` |

### CycloneDX 1.7 SBOM Lifecycle & Citations (`sbom_ref`)

| Component PURL | `specVersion` | `supportStatus` | `lifecycles` | `citations` |
|---|---|---|---|---|
| `{{COMPONENT_PURL}}` | `"1.7"` | {{SUPPORT_STATUS}} | {{LIFECYCLES_PHASE}} | `{{SBOM_CITATIONS}}` |

### OpenVEX v0.2.0 Exploitability Triage (`vex_document`)

| Vulnerability ID | Affected Component PURL | OpenVEX Status (not_affected / affected / fixed / under_investigation) | Justification / Impact Statement | Admission Gate Action | Triage Owner |
|---|---|---|---|---|---|
| `{{VULNERABILITY_ID}}` | `{{COMPONENT_PURL}}` | {{OPENVEX_STATUS}} | {{VEX_JUSTIFICATION}} | {{ADMISSION_ACTION}} | {{TRIAGE_OWNER}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Attestation Spec | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot or `03-cross-cutting/`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Attestation Predicates, Admission Policy & Handoffs {#interfaces}

| Seam / Stage | Producer (VCS / CI Builder / Scanner) | Predicate / Bundle Format | Consumer Admission Verifier | Rejection Condition |
|---|---|---|---|---|
| `{{SEAM_STAGE}}` | {{ATTESTATION_PRODUCER}} | {{PREDICATE_BUNDLE_FORMAT}} | {{ADMISSION_VERIFIER}} | {{REJECTION_CONDITION}} |

## Risks, Unverified Dependencies & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Compromised Builder, Stale VEX, or Transitive Gap Impact | Mitigation / Digest Pinning & TTL Re-Scan | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{SUPPLY_CHAIN_RISK_DETAIL}} | {{PINNING_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ATTESTATION_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| SLSA v1.2, CycloneDX 1.7 & OpenVEX v0.2.0 Verify Gate | `{{ATTESTATION_VERIFY_COMMAND}}` | {{EXIT_CODE_ATTEST_VERIFY}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
