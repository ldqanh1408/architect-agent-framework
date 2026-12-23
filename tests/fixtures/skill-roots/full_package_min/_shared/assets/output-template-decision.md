---
generated: true
primary_layer: "content"
produced_by: "{{PRODUCED_BY}}"
run: "{{RUN_ID}}"
source_digest: "{{SOURCE_DIGEST}}"
source_hashes: []
last_reviewed: "{{LAST_REVIEWED_YYYY_MM_DD}}"
review_cycle_days: 180
ssot_topic: "{{SSOT_TOPIC}}"
authority_role: "canonical"
diataxis_quadrant: "explanation"
---
# {{DECISION_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Decision:** {{DECISION_SUMMARY_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This MADR-aligned architecture decision record conforms to ISO/IEC/IEEE 42010:2022 (Architecture Description -- decision rationale and viewpoint correspondence) and ISO/IEC/IEEE 42020:2019 (Architecture Processes). National or regional regulatory drivers are never hardcoded here; jurisdictional compliance constraints bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Forces & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Decision ID | `{{DECISION_ID}}` | {{PROVENANCE_CLASS}} |
| Lifecycle Status | {{DECISION_STATUS}} (proposed / accepted / deprecated / superseded) | {{PROVENANCE_CLASS}} |
| Supersedes / Superseded By | `{{SUPERSEDED_REF_OR_NONE}}` | observed |
| Quality Drivers | {{QUALITY_DRIVERS}} | {{PROVENANCE_CLASS}} |
| Approving Roles | {{DECIDER_ROLES}} | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Architectural Forces & Constraints

{{FORCES_AND_BOUNDARY_CONSTRAINTS}}

## Architectural Decisions & Rejected Alternatives {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `ADR-*` and `REQ-*`).

### Chosen Option & Rationale (Why This Over Alternatives)

{{CHOSEN_OPTION_RATIONALE}}

- **Positive Consequences:** {{POSITIVE_CONSEQUENCES}}
- **Negative Consequences / Trade-Offs:** {{NEGATIVE_CONSEQUENCES}}

### Alternatives Considered & Rejected

| Option | Evaluation Criteria & Quantitative Delta | Why Rejected | What Breaks If Reversed | Reversal Trigger & Evidence |
|---|---|---|---|---|
| {{REJECTED_OPTION}} | {{QUANTITATIVE_CRITERIA_DELTA}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_REVERSED}} | {{REVERSAL_TRIGGER_EVIDENCE}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Decision Doc | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slots under `01-global-strategy/07-governance/decisions/`; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Invariants, Ownership & Downstream Handoffs {#interfaces}

### Testable Architectural Invariants & What Breaks If Violated

| Invariant ID [{{STABLE_ID}}] | Must Hold (Quantified Rule) | Failure Mode / What Breaks If Violated | Fitness Probe / Check |
|---|---|---|---|
| `{{INVARIANT_ID}}` | {{QUANTIFIED_INVARIANT_RULE}} | {{VIOLATION_FAILURE_MODE}} | `{{FITNESS_PROBE_REF}}` |

### Ownership & Handoff Contracts

| Concern | Owner | Handoff Artifact / Payload | Blocked Until |
|---|---|---|---|
| {{HANDOFF_CONCERN}} | {{CONCERN_OWNER}} | `{{TYPED_HANDOFF_PAYLOAD}}` | {{UNBLOCK_CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Trade-offs & Open Unknowns {#risks}

| Risk / Trade-off Ref | Consequence, Failure Mode & Affected Seams | Detection Signal | Mitigation / Reversal Plan | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{TRADEOFF_CONSEQUENCE_DETAIL}} | {{DETECTION_SIGNAL}} | {{MITIGATION_OR_REVERSAL_PLAN}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
