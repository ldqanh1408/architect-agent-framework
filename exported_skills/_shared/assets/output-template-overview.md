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
diataxis_quadrant: "explanation"
---
# {{OVERVIEW_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Topology & Verdict:** {{OVERVIEW_SCOPE_AND_NON_GOALS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This architectural overview aligns with `arc42` whitebox architecture, ISO/IEC/IEEE 42010:2022 (Architecture Description -- whitebox system overview, viewpoints, and correspondence rules), and Diataxis `explanation` purity. Unsharded overview pages stay `<= 350L` (`<= 2500` tokens) to satisfy strict single-file gating (`check_output_docs.py` enforces `SINGLE_FILE_MAX_LINES = 350` before overview-specific checks); Task SSOT overviews exceeding `350L` promote to a `100-180L` Hub (`shards[]`) plus flat `100-300L` H1-H3 sibling shards, while concern-module details stay in their owning module pages (`<= 350L`, SSOT-linked rather than duplicated). Jurisdictional overlays bind strictly via `jurisdictional-regulatory-research`.

## Context, Boundaries & Exclusions {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Overview Scope ID | `{{OVERVIEW_SCOPE_ID}}` | {{PROVENANCE_CLASS}} |
| Owner Role / Skill | `{{PRODUCED_BY}}` | observed |
| Viewpoint Reference | `{{VIEWPOINT_REF}}` | {{PROVENANCE_CLASS}} |
| Modules Covered | {{MODULES_COVERED}} | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Explicit Non-Goals & Boundary Ownership

| Boundary / Excluded Concern | Why Excluded Here | Owning Seam / Target Page | Handoff Contract |
|---|---|---|---|
| {{EXCLUDED_CONCERN}} | {{EXCLUSION_RATIONALE}} | `{{OWNING_SEAM_PATH}}` | `{{HANDOFF_CONTRACT_REF}}` |

## Architectural Decisions & Topology Rationale {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` on concern-module pages; overviews summarize cross-module topology without absorbing module-level specifications.

### Responsibility & Topology Decisions

| Decision / Seam ID | Responsibility Summary | Key Structural Choice | What Breaks If Violated | Reference Slot |
|---|---|---|---|---|
| `{{TOPOLOGY_DECISION_ID}}` | {{RESPONSIBILITY_SUMMARY}} | {{STRUCTURAL_CHOICE}} | {{WHAT_BREAKS_IF_VIOLATED}} | `{{REFERENCE_SLOT_PATH}}` |

### Alternatives Rejected (Why This Over Alternatives)

| Option | Why Not Taken | What Breaks If Assumptions Drift | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_SHIFTED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Overview | `<= 350L` / `<= 2500` tok | `canonical` | Strict unsharded limit (`> 350L` triggers `SPEC-SHARDING-REQUIRED`); `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Module Map, Handoffs & Reading Path {#interfaces}

### Module Map & Read-Next Navigation

| Module [{{STABLE_ID}}] | Accountable Guarantees | Upstream Inputs | Downstream Consumer / Read-Next Path |
|---|---|---|---|
| `{{MODULE_ID}}` | {{MODULE_GUARANTEES}} | {{UPSTREAM_INPUTS}} | `{{READ_NEXT_PATH}}` |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Boundary Drift & Open Unknowns {#risks}

| Risk / Drift Ref | Failure Mode & Cross-Boundary Blast Radius | Detection Signal | Mitigation / Rollback & Ownership Guardrail | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{BOUNDARY_DRIFT_DETAIL}} | {{DETECTION_SIGNAL}} | {{OWNERSHIP_GUARDRAIL}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
