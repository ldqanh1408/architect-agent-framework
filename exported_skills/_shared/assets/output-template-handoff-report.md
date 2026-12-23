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
# Handoff Report: {{HANDOFF_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Handoff Verdict & Scope:** {{THE_HANDOFF_SCOPE_PRODUCER_CONSUMERS_AND_READINESS_VERDICT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This cross-skill handoff report defaults to `diataxis_quadrant: how-to` to match registered operational handoff seams (`handoff-escalation`, `sre-oncall-handoff`); override `diataxis_quadrant` to `reference` when bound to a registered `reference` slot. It conforms to `_shared/schemas/handoff-envelope.schema.json` (`schema_version: 2026.11`), ISO/IEC/IEEE 42020:2019 (architecture governance processes), and ISO/IEC 25010:2023 (product quality verification). Regional legal sign-offs are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Handoff ID | `{{HANDOFF_ID}}` | observed |
| Handoff Type | `{{HANDOFF_TYPE}}` | observed |
| Producer Skill | `{{PRODUCED_BY}}` | observed |
| Consumer Owners | {{CONSUMER_OWNERS}} | provided |
| Owned Root | `{{OWNED_ROOT}}` | observed |
| Authoritative Schema | `_shared/schemas/handoff-envelope.schema.json` | observed |
| Envelope Status | complete / blocked | observed |
| Multi-Agent OCC Mode | `{{MULTI_AGENT_BOOL}}` (ledger rev: `{{LEDGER_REVISION_OR_NONE}}`) | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Handoff Gate Rules, OCC & Side-Effect Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `GATE-*` and `ADR-*`, or `STAGE-*` and `RUN-*`).

State each handoff gate invariant as a deterministic check against `_shared/schemas/handoff-envelope.schema.json`:

    {{INVARIANT_NAME}} [{{STABLE_ID}}]
      Status "complete" requires validator_exit_code == 0, anti_rot_passed == true,
      and 16-64 hex output_digest. Status "blocked" requires non-null blocker_payload
      and zero speculative artifacts. When multi_agent is true, ledger_revision >= 1,
      slot_etags, and write_scope_lease are mandatory.

| Decision ID | Gate / OCC / Side-Effect Rule | Enforcement Condition | What Breaks If Violated | Owner |
|---|---|---|---|---|
| `{{DECISION_ID}}` | `side_effect_class: non_idempotent_external` requires `idempotency_key` (`>= 8` chars) and `compensation_policy` | Reject handoff on missing key or OCC mismatch | Duplicate external mutation or silent split-brain write | {{OWNER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Spec | `<= 350L` / `<= 2500` tok | `canonical` | Valid on both domain seams (`02-domains/.../{module}/`) and Task SSOT slots; required shape for all domain seams |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` on domain seams); list every shard in `shards[]` and Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (no leading `NN-`, H1-H3 max) |

## Artifact Readiness, Envelopes & Ownership Handoffs {#interfaces}

| Artifact Path | Stable IDs | Ready | Output Digest (LF SHA-256) | Validator Exit | Blocking Finding | Owner |
|---|---|---|---:|---:|---|---|
| `{{ARTIFACT_PATH}}` | `{{ARTIFACT_STABLE_IDS}}` | yes / no | `{{OUTPUT_DIGEST}}` | {{ARTIFACT_EXIT_CODE}} | {{BLOCKING_FINDING_OR_NONE}} | {{OWNER}} |

### Consumer Handoff & Stale-Upstream Contract

| Concern | Consumer Owner | Typed Handoff Payload | Stale Behavior | Blocked Until |
|---|---|---|---|---|
| {{CONCERN}} | {{CONSUMER_OWNER}} | {{TYPED_REQUEST}} | block / warn | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Blocking Conditions & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Assumption, Stale-Upstream, or OCC Conflict) | Detection Signal | Mitigation / Rollback & OCC Reload | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{ASSUMPTION_OR_CONFLICT_DETAIL}} | {{DETECTION_SIGNAL}} | {{MITIGATION_OR_OCC_RELOAD}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Acceptance Oracle {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Envelope Acceptance Oracle | `{{ACCEPTANCE_ORACLE_ARGV}}` | {{ACCEPTANCE_ORACLE_EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
