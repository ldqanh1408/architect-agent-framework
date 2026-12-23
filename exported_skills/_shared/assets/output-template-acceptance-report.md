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
# {{ACCEPTANCE_REPORT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Acceptance Verdict & Boundary:** {{ACCEPTANCE_SCOPE_VERDICT_AND_RELEASE_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This acceptance report aligns with ISO/IEC/IEEE 29119-2:2021 (Software Testing Processes), ISO/IEC 25010:2023 (Product Quality Model), and IEEE Std 1012-2024 (System, Software, and Hardware Verification and Validation). National or regional acceptance mandates are never hardcoded here; jurisdictional compliance schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days). Never record an acceptance verdict without an executed command `argv`, numeric `exit_code`, and UTC timestamp on the same evidence row.

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Report ID | `{{REPORT_ID}}` | {{PROVENANCE_CLASS}} |
| Target Release / Baseline | {{RELEASE_BASELINE}} | {{PROVENANCE_CLASS}} |
| Evaluator Scope | {{EVALUATOR_SCOPE}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/handoff-envelope.schema.json`, `_shared/schemas/repair-receipt.schema.json`, `_shared/schemas/blocker-payload.schema.json` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Acceptance Criteria & Invariant Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `AUD-*` and `REQ-*`, or `GATE-*` and `REQ-*`).

| Criterion ID | Verification Method | Oracle Command (`argv`) | Exit | Verdict (`verified-pass` / `fail` / `partial` / `undetermined`) | Drift Summary | Evidence Timestamp (UTC) | Owner |
|---|---|---|---:|---|---|---|---|
| `{{CRITERION_ID}}` | {{VERIFICATION_METHOD}} | `{{ORACLE_COMMAND_ARGV}}` | {{CRITERION_EXIT_CODE}} | {{CRITERION_VERDICT}} | {{DRIFT_OR_NONE}} | `{{EVIDENCE_TIMESTAMP_UTC}}` | {{CRITERION_OWNER}} |

### System Invariants Checked & What Breaks If Violated

State every invariant as a testable predicate with numeric bounds rather than unquantified prose.

| Invariant ID | Predicate & Numeric Threshold | Failure Mode / What Breaks If Violated | Verification Ref |
|---|---|---|---|
| `{{INVARIANT_ID}}` | {{INVARIANT_PREDICATE_AND_THRESHOLD}} | {{VIOLATION_FAILURE_MODE}} | {{VERIFICATION_REF}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Report | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

Downstream release handoffs map 1:1 to `_shared/schemas/handoff-envelope.schema.json` (`handoff_id`, `producer_skill`, `consumer_owners`, `output_digest`, `validator_exit_code`, `anti_rot_passed`, `acceptance_oracle`).

| Concern | Receiving Owner | Typed Handoff Artifact / Payload | Blocked Until (Exit Condition) |
|---|---|---|---|
| {{HANDOFF_CONCERN}} | {{RECEIVING_OWNER}} | {{TYPED_HANDOFF_PAYLOAD}} | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Trade-offs & Open Unknowns {#risks}

Unresolved acceptance gaps or failed gates emit a structured payload conforming to `_shared/schemas/blocker-payload.schema.json` (`diagnostic_code`, `resolution_status`, `safe_interim_behavior`).

| Finding / Unknown Ref | Failure Mode & Drift Impact | Detection Signal | Compensating Control / Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{FINDING_REF}}` | {{DRIFT_IMPACT_DETAIL}} | {{DETECTION_SIGNAL}} | {{COMPENSATING_CONTROL_OR_NONE}} | {{FINDING_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ACCEPTANCE_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Repair Receipt Schema Gate | `python -B _shared/scripts/check_output_docs.py {{REPAIR_RECEIPT_PATH}} --strict` | {{EXIT_CODE_RECEIPT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
