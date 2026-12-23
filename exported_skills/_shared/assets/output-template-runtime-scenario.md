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
# {{TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Runtime Flow & Boundary:** {{THE_RUNTIME_SCENARIO_AND_THE_FLOW_IT_TRACES}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This runtime scenario aligns with W3C Trace Context (distributed context propagation) and ISO/IEC 19510 process choreography semantics. Callers whose slot contract declares `"reference"` (such as `agent-workflow-design`'s `runtime_scenario` slot) must override `diataxis_quadrant` to match their slot contract. National or regional routing or residency mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Execution Preconditions {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Scenario Trigger | {{SCENARIO_TRIGGER}} | {{PROVENANCE_CLASS}} |
| Entry Actor / Principal | {{ENTRY_ACTOR}} | {{PROVENANCE_CLASS}} |
| Preconditions | {{EXECUTION_PRECONDITIONS}} | {{PROVENANCE_CLASS}} |
| Consistency & Idempotency Mode | {{CONSISTENCY_AND_IDEMPOTENCY_MODE}} | {{PROVENANCE_CLASS}} |
| Timeout / Retry Budget | {{TIMEOUT_AND_RETRY_BUDGET}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Execution Flow Trace

| Step | Actor | Action | System Response | Source / Span |
|---|---|---|---|---|
| {{STEP}} | {{ACTOR}} | {{ACTION}} | {{RESPONSE}} | {{SOURCE}} |

## Control Flow Decisions & Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `RUN-*` and `ADR-*`, or `REQ-*` and `ADR-*`).

### Alternate Paths, Compensations & Failure Modes

| Branch / Decision ID | Trigger Condition | Compensating Action / DLQ | Idempotency Guarantee |
|---|---|---|---|
| `{{DECISION_ID}}` | {{FAILURE_TRIGGER_CONDITION}} | {{COMPENSATING_ACTION}} | {{IDEMPOTENCY_GUARANTEE}} |

### Testable Runtime Invariants & What Breaks If Violated

State each as a verifiable invariant the rest of the system can be checked against, not as prose. An invariant nobody can test is a preference.

| Invariant ID | Quantified Rule | What Breaks If Violated | Detection / Trace Span Ref |
|---|---|---|---|
| `{{STABLE_ID}}-1` | {{INVARIANT_NAME}} — {{WHAT_MUST_HOLD}} | {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}} | `{{SPAN_OR_PROBE_REF}}` |

### Alternatives Rejected (Coordination & Saga Pattern)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Flow | `<= 350L` / `<= 2500` tok | `canonical` | Allowed on Task SSOT slots and domain seams (`02-domains/.../{module}/`) as a single unsharded file |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); lists every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

| Concern | Owner | Handoff Payload (Event / API / Trace) | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Race Conditions & Open Unknowns {#risks}

Record every unresolved concurrency, ordering, or backpressure assumption as a typed blocker conforming to `_shared/schemas/blocker-payload.schema.json`.

| Risk / Unknown Ref | Failure Mode (Concurrency or Ordering Hazard) | Detection Signal | Mitigation / Circuit Breaker & Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{CONCURRENCY_HAZARD}} | {{DETECTION_SIGNAL}} | {{CIRCUIT_BREAKER_OR_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

### Open Handoff & Blocker Payloads

{{REQUEST_PAYLOADS_OR_NONE}}

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Contract / Trace Replay Gate | `{{ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
