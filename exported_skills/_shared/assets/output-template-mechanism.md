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
# {{MECHANISM_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Mechanism & Scope:** {{MECHANISM_PURPOSE_CROSS_CUTTING_SCOPE_AND_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This cross-cutting mechanism specification aligns with `arc42` Cross-Cutting Concepts, ISO/IEC/IEEE 42010:2022 (Architecture Description), and ISO/IEC/IEEE 15288:2023 (System Life Cycle Processes). National or regional regulatory mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Cross-Cutting Forces {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Mechanism ID | `{{MECHANISM_ID}}` | {{PROVENANCE_CLASS}} |
| Dependent Modules Requiring Identical Behavior | {{PARTICIPATING_MODULES}} | {{PROVENANCE_CLASS}} |
| Authoritative Write / State Path | {{AUTHORITATIVE_WRITE_PATH}} | {{PROVENANCE_CLASS}} |
| Driving Forces & Boundary Constraints | {{DRIVING_FORCES}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/handoff-envelope.schema.json`, `_shared/schemas/blocker-payload.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Architectural Decisions & Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `ADR-*` and `CAP-*`, plus `SEAM-*`).

### Mechanism Execution Sequence

| Step | Precondition / Trigger | State Transition / Algorithm | Numeric Bound (ms / retries / cap) | Owning Component |
|---|---|---|---|---|
| {{STEP_NUM}} | {{PRECONDITION_TRIGGER}} | {{STATE_TRANSITION_ALGORITHM}} | {{NUMERIC_BOUND}} | {{STEP_OWNER}} |

### Testable Mechanism Invariants & What Breaks If Violated

State each invariant as a verifiable predicate; an invariant without a falsifiable test condition is a preference.

| Invariant ID | Predicate | Failure Mode / What Breaks If Violated | Executable Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | {{INVARIANT_PREDICATE}} | {{VIOLATION_FAILURE_MODE}} | {{EXECUTABLE_CHECK}} |

### Alternatives Rejected (Why This Mechanism Over Alternatives)

| Option | Why Not Taken | What Breaks If Assumptions Drift | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_SHIFTED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Mechanism | `<= 350L` / `<= 2500` tok | `canonical` | `03-cross-cutting/` or Task SSOT; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT / `03-cross-cutting/` Hub; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## 3. Executable Boilerplate

```text
{{TYPED_SERVICE_OR_MECHANISM_CONTRACT}}
```

## Interfaces, Contracts & Handoffs {#interfaces}

Cross-module handoffs map 1:1 to `_shared/schemas/handoff-envelope.schema.json` (`handoff_id`, `producer_skill`, `consumer_owners`, `output_digest`, `stale_behavior`, `acceptance_oracle`).

| Concern / Seam | Owner | Typed Handoff Payload | Failure / Fallback Behavior | Blocked Until |
|---|---|---|---|---|
| {{HANDOFF_CONCERN}} | {{CONCERN_OWNER}} | {{TYPED_HANDOFF_PAYLOAD}} | {{FALLBACK_BEHAVIOR}} | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Trade-offs & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode & Cross-Module Blast Radius | Detection Signal | Mitigation / Bounded Degradation & Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{MECHANISM_RISK_DETAIL}} | {{DETECTION_SIGNAL}} | {{BOUNDED_DEGRADATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{MECHANISM_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
