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
# {{API_CONTRACT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line API Contract & Boundary:** {{API_CONTRACT_SCOPE_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This interface contract aligns with OpenAPI Specification 3.1.0, IETF RFC 9457 (Problem Details for HTTP APIs, superseding RFC 7807), IETF RFC 8594 (Sunset HTTP Header), IETF RFC 9110 (HTTP Semantics), OpenID FAPI 2.0, and ISO/IEC 25010:2023 Compatibility and Security characteristics. National or regional privacy and retention statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Contract ID | `{{API_CONTRACT_ID}}` | {{PROVENANCE_CLASS}} |
| Owning Domain / Seam | `{{OWNING_DOMAIN_SEAM}}` | {{PROVENANCE_CLASS}} |
| Wire Spec Reference | `{{SPEC_REF_PATH}}` (link only; do not duplicate OpenAPI/Proto inline) | observed |
| AuthN / AuthZ Profile | {{AUTH_PROFILE_REF}} (e.g., OpenID FAPI 2.0 / OAuth 2.1 + DPoP) | {{PROVENANCE_CLASS}} |
| Payload & Latency Ceiling | `<= {{MAX_PAYLOAD_BYTES}}` bytes; `p99 <= {{P99_LATENCY_MS}}` ms | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## API Surface & Compatibility Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `API-*` and `ADR-*`).

### Versioning, Deprecation & Idempotency Rules

| Decision ID | Surface Policy | Breaking-Change / Sunset Rule | What Breaks If Violated | Owner |
|---|---|---|---|---|
| `{{DECISION_ID}}` | {{VERSIONING_AND_COMPATIBILITY_RULE}} | Notice `>= 90` days; emit IETF RFC 8594 Sunset response header; idempotency TTL `{{IDEMPOTENCY_TTL_HOURS}}` h (`409` on key mismatch) | {{WHAT_BREAKS_IF_VIOLATED}} | {{POLICY_OWNER}} |

### Alternatives Rejected (Protocol & Versioning Choices)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded API Contract | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slots under `02-domains/_shared-contracts/02-apis/`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## 3. Executable Boilerplate

```yaml
{{OPENAPI_OR_ASYNCAPI_CONTRACT}}
```

## Operations, Errors & Wire Contracts {#interfaces}

### Callable Operations

| Op ID [{{STABLE_ID}}] | Method / RPC | Request Schema | Response Schema | Idempotency Key | AuthZ Scope | Latency Budget (ms) |
|---|---|---|---|---|---|---:|
| `{{OPERATION_ID}}` | `{{METHOD_AND_PATH}}` | `{{REQUEST_SCHEMA_REF}}` | `{{RESPONSE_SCHEMA_REF}}` | {{IDEMPOTENCY_POLICY}} | `{{REQUIRED_SCOPE}}` | {{OP_P99_MS}} |

### Error Registry (IETF RFC 9457 Problem Details)

| Error Code | HTTP / gRPC Status | Type URN Suffix | Retryable | Trigger Condition & Client Remediation |
|---|---|---|---|---|
| `{{ERROR_CODE}}` | `{{STATUS_CODE}}` | `{{PROBLEM_TYPE_SUFFIX}}` | {{RETRYABLE_FLAG}} | {{ERROR_TRIGGER_AND_REMEDIATION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Breaking Changes & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Affected Endpoint / Consumer) | Detection Signal | Mitigation / Rollback & Deprecation Window | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{AFFECTED_SURFACE_DETAIL}} | {{DETECTION_SIGNAL}} | {{MITIGATION_OR_DEPRECATION_PLAN}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Contract Gates {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| API Contract & Lint Gate | `{{CONTRACT_TEST_CMD}}` | {{EXIT_CODE_CONTRACT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
