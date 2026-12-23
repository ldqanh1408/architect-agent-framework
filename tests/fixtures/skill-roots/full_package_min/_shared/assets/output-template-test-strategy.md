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
# {{TEST_STRATEGY_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Strategy & Risk Scope:** {{TEST_STRATEGY_SCOPE_QUALITY_RISK_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This test strategy aligns with ISO/IEC/IEEE 29119-1:2022 and 29119-2:2021 (Software Testing), ISO/IEC 25010:2023 (Product Quality Model), and ISO/IEC TS 42119-2 (Testing of AI Systems). National or regional safety-certification mandates are never hardcoded here; jurisdictional assurance overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Quality Risk Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Strategy ID | `{{STRATEGY_ID}}` | {{PROVENANCE_CLASS}} |
| Target System / Concern | {{TARGET_SYSTEM}} | {{PROVENANCE_CLASS}} |
| Primary Failure Mode Guarded | {{PRIMARY_FAILURE_MODE}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/repair-receipt.schema.json`, `_shared/schemas/experiment-or-spec.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Test Levels, Fixtures & Pass-Criteria Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `TEST-*` and `REQ-*`, plus `TST-FIT-*`).

### Risk-to-Test-Level Coverage Matrix

| Risk / Failure Mode | Test Level (`unit` / `contract` / `integration` / `chaos` / `e2e`) | Rationale for Level Selection | Fixtures & Environment Isolation | Observable Pass Predicate (numeric threshold) |
|---|---|---|---|---|
| {{FAILURE_MODE}} | {{TEST_LEVEL}} | {{LEVEL_RATIONALE}} | {{FIXTURES_AND_ENV}} | {{OBSERVABLE_PASS_PREDICATE}} |

### Flake Triage & Quarantine Policy

| Failure Signal | Deterministic Failure vs Flake Criterion | Max Re-run Budget | Quarantine & Escalation Rule |
|---|---|---|---|
| {{FAILURE_SIGNAL}} | {{FLAKE_DISTINCTION_RULE}} | {{MAX_RERUNS}} | {{QUARANTINE_ESCALATION_RULE}} |

### Alternatives Rejected (Test Architecture Choices)

| Option | Why Not Taken | What Breaks If Assumptions Drift | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_SHIFTED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Strategy | `<= 350L` / `<= 2500` tok | `canonical` | Domain seam `11-test-levels/` stays unsharded; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

Deterministic CI gate outputs map to `_shared/schemas/repair-receipt.schema.json` (`validator`, `exit_code`, `artifact_digest_sha256`, `coverage_status`), and statistical evaluation harnesses map to `_shared/schemas/experiment-or-spec.schema.json` (`alpha`, `power`, `srm_expected_ratios`).

| Test Gate / Harness | Trigger Stage (`PR` / `merge` / `release`) | Required Fixture / Seed Input | Emitted Evidence Artifact | Owner |
|---|---|---|---|---|
| {{TEST_HARNESS_NAME}} | {{TRIGGER_STAGE}} | {{FIXTURE_SEED_INPUT}} | {{EMITTED_EVIDENCE_ARTIFACT}} | {{HARNESS_OWNER}} |

## Risks, Trade-offs & Open Unknowns {#risks}

| Coverage Gap / Unknown Ref | Failure Mode (Untested Surface & Impact) | Detection Signal | Compensating Control / Rollback Guard | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{GAP_REF}}` | {{UNTESTED_SURFACE_IMPACT}} | {{DETECTION_SIGNAL}} | {{COMPENSATING_GUARD}} | {{GAP_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{TEST_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Test Execution Oracle | `{{TEST_SUITE_ARGV}}` | {{EXIT_CODE_TESTS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
