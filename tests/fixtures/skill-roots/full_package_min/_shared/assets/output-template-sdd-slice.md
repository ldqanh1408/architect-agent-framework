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
# {{SLICE_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Slice Deliverable & Scope:** {{SLICE_SCOPE_DELIVERABLE_AND_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This SDD vertical slice contract aligns with ISO/IEC/IEEE 29119-2:2021 (Test Processes), ISO/IEC/IEEE 12207:2017 (Software Life Cycle Processes), and ISO/IEC/IEEE 42010:2022 (Architecture Description). National or regional regulatory mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Scope & Parent Spec Traceability {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Slice ID (`ticket_id`) | `{{TICKET_ID}}` | {{PROVENANCE_CLASS}} |
| SDD Level (`sdd_level`) | {{SDD_LEVEL}} | {{PROVENANCE_CLASS}} |
| Owning Domain Skill (`owning_domain_skill`) | `{{OWNING_DOMAIN_SKILL}}` | {{PROVENANCE_CLASS}} |
| Max Changed Files (`max_changed_files`) | {{MAX_CHANGED_FILES}} | {{PROVENANCE_CLASS}} |
| Parent Architecture Spec / ADR | `{{PARENT_SPEC_REF}}` | {{PROVENANCE_CLASS}} |
| Target Domain / Module | `{{TARGET_MODULE_PATH}}` | {{PROVENANCE_CLASS}} |
| Bounded Slice Scope (In / Out) | {{IN_OUT_SCOPE_BOUNDARY}} | {{PROVENANCE_CLASS}} |
| Feature Flag / Toggle Key | `{{FEATURE_FLAG_KEY_OR_NONE}}` | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/sdd-slice.schema.json`, `_shared/schemas/handoff-envelope.schema.json`, `_shared/schemas/blocker-payload.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Slice Contract Decisions, Invariants & Rollback {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `SDD-*` and `ADR-*`, or `STAGE-*` and `ADR-*`, plus `SEAM-*`).

Every slice write-scope isolation contract maps 1:1 to `_shared/schemas/sdd-slice.schema.json` (`ticket_id`, `sdd_level`, `owning_domain_skill`, `target_repo_paths`, `write_scope_allowlist`, `forbidden_modifications`, `max_changed_files`).

### Slice Write-Scope Isolation Contract (`_shared/schemas/sdd-slice.schema.json`)

| `ticket_id` | `sdd_level` | `owning_domain_skill` | `target_repo_paths` | `write_scope_allowlist` | `forbidden_modifications` | `max_changed_files` |
|---|---|---|---|---|---|---:|
| `{{TICKET_ID}}` | {{SDD_LEVEL}} | `{{OWNING_DOMAIN_SKILL}}` | `{{TARGET_REPO_PATHS}}` | `{{WRITE_SCOPE_ALLOWLIST}}` | `{{FORBIDDEN_MODIFICATIONS}}` | {{MAX_CHANGED_FILES}} |

### Bounded Acceptance Criteria & Contract Tests

| AC ID | Given / Precondition | When / Action | Then / Observable Outcome | Contract Test & Assertion Oracle |
|---|---|---|---|---|
| `{{AC_ID}}` | {{GIVEN_PRECONDITION}} | {{WHEN_ACTION}} | {{THEN_OUTCOME}} | {{CONTRACT_TEST_ORACLE}} |

### Slice Invariants & What Breaks If Violated

| Invariant ID | Predicate | Max Blast Radius / Timeout Bound | Failure Mode / What Breaks If Violated |
|---|---|---|---|
| `{{INVARIANT_ID}}` | {{INVARIANT_PREDICATE}} | {{MAX_BLAST_OR_TIMEOUT_BOUND}} | {{VIOLATION_FAILURE_MODE}} |

### Alternatives Rejected (Slice Cut & Scope Choices)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Rollback Slice & State Reversibility

| Rollback Step | Trigger Condition | Feature-Flag / Traffic Action | Data / Schema Reversibility | Max Recovery Time (s) |
|---|---|---|---|---:|
| {{ROLLBACK_STEP}} | {{ROLLBACK_TRIGGER}} | {{TOGGLE_OR_TRAFFIC_ACTION}} | {{DATA_REVERSIBILITY_PLAN}} | {{MAX_RECOVERY_SECONDS}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Slice Contract | `<= 350L` / `<= 2500` tok | `canonical` | `architecture/04-delivery/00-planning/sdd-specs/SDD-{NNN}-{slug}.md` or Task SSOT; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contract Bindings & Handoffs {#interfaces}

Parent-to-implementation handoffs map 1:1 to `_shared/schemas/handoff-envelope.schema.json` (`handoff_id`, `producer_skill`, `consumer_owners`, `output_digest`, `stale_behavior`, `acceptance_oracle`).

| Seam / Interface ID | Producer / Upstream Spec | Consumer / Implementation Target | Contract Schema / Digest | Verification Hook | Blocked Until |
|---|---|---|---|---|---|
| `{{SEAM_ID}}` | {{UPSTREAM_SPEC_PRODUCER}} | {{IMPLEMENTATION_TARGET}} | `{{CONTRACT_SCHEMA_OR_DIGEST}}` | {{VERIFICATION_HOOK}} | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Trade-offs & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Slice Scope or Coupling Risk) | Detection Signal | Mitigation / Bounded Fallback & Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{SLICE_RISK_DETAIL}} | {{DETECTION_SIGNAL}} | {{BOUNDED_FALLBACK}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{SLICE_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Slice Contract Test Gate | `{{SLICE_TEST_COMMAND}}` | {{EXIT_CODE_SLICE_TEST}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
