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
# {{ROADMAP_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Roadmap & Horizons:** {{ROADMAP_SCOPE_HORIZONS_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This delivery roadmap specification aligns with ISO/IEC/IEEE 42020:2019 (Architecture Governance and Transition Processes), ISO/IEC/IEEE 42010:2022 (Architecture Description), ISO/IEC/IEEE 15288:2023 (System Lifecycle Processes), ISO/IEC/IEEE 12207:2026 (Software Lifecycle Processes), and DORA/SPACE engineering telemetry. National or regional statutory effective dates are never hardcoded here; external compliance deadlines bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Planning Horizons {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Roadmap ID | `{{ROADMAP_ID}}` | {{PROVENANCE_CLASS}} |
| Planning Horizon | {{PLANNING_HORIZON}} | {{PROVENANCE_CLASS}} |
| Program Owner | {{PROGRAM_OWNER}} | {{PROVENANCE_CLASS}} |
| Linked WBS / Transition Spec | `{{WBS_OR_TRANSITION_REF}}` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Sequencing Decisions & Phase Gates {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `PLAN-*` and `REQ-*`).

### Horizon Sequencing & Phase Gates

| Horizon / Phase | Strategic Goal | Prerequisite Requirements & ADRs | What Breaks If Reordered | Exit Gate Criterion | Owner |
|---|---|---|---|---|---|
| {{HORIZON_LABEL}} | {{STRATEGIC_GOAL}} | {{PREREQUISITE_REFS}} | {{WHAT_BREAKS_IF_REORDERED}} | {{EXIT_GATE_CRITERION}} | {{PHASE_OWNER}} |

### Alternatives Rejected (Sequencing & Delivery Strategy)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Roadmap | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot `04-delivery/00-planning/roadmap.md`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Milestones, Dependencies & Handoff Contracts {#interfaces}

### Critical-Path Milestones & Workstream Handoffs

| Milestone ID [{{STABLE_ID}}] | Target Window | Producing Workstream | Consuming Workstream | Deliverable / SDD Ref | Blocked Until |
|---|---|---|---|---|---|
| `{{MILESTONE_ID}}` | {{TARGET_WINDOW}} | {{PRODUCING_WORKSTREAM}} | {{CONSUMING_WORKSTREAM}} | `{{DELIVERABLE_REF}}` | {{BLOCKED_UNTIL_CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Schedule Slip & Open Unknowns {#risks}

| Risk / Slippage Ref | Failure Mode (Dependency Bottleneck & Blast Radius) | Detection Signal | Mitigation / De-Scoping & Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{BOTTLENECK_DETAIL}} | {{DETECTION_SIGNAL}} | {{FALLBACK_CONTINGENCY}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Delivery Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
