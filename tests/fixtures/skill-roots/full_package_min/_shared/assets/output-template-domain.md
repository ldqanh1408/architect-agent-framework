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
# {{DOMAIN_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Verdict / Key Decisions:** {{THE_DOMAIN_BOUNDARY_OWNED_CAPABILITIES_AND_WHAT_IT_RULES_OUT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

### Module Portfolio Reading Guide (SSOT Navigation)

| Reading Order | Artifact / Seam Slot | Diataxis Quadrant | What It Owns (Link via SSOT; Never Duplicate) |
|---|---|---|---|
| `1` | `00-overview.md` (`README.md`) | `explanation` | Domain boundary, capability scope, reading map, and cross-module handoffs |
| `2` | `11..14-*` Design Seams | `reference` | Owned aggregates, APIs, events, data grain, and seam invariants per concern module |
| `3` | `20..22-*` Failure / Security / Day-2 | `how-to` / `reference` | Threat surfaces, resilience drills, retention, observability, and operational runbooks |
| `4` | `99-fitness.md` (`fitness-self-check.md`) | `reference` | Executable fitness probes (`argv`, `exit`, UTC timestamp) and assumption expiry tracker |

This domain overview and seam specification defaults to `diataxis_quadrant: explanation` for `00-overview.md` domain overviews across all domain clusters; override `diataxis_quadrant` to `reference` or `how-to` only when authoring a registered `reference` or `how-to` seam or `repository_documentation` slot. It aligns with `arc42` whitebox decomposition, ISO/IEC/IEEE 42010:2022 (architecture viewpoints and correspondence), ISO/IEC 19510:2013 (BPMN 2.0 process semantics), and ISO/IEC 11179 (metadata and vocabulary registries). National or regional regulatory mandates are never hardcoded here; jurisdictional rules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Domain / Module ID | `{{DOMAIN_ID}}` | {{PROVENANCE_CLASS}} |
| Domain Cluster / Pack | `{{CLUSTER_OR_PACK}}` | observed |
| Owning Domain Skill | `{{PRODUCED_BY}}` | observed |
| Architecture Scope Pattern | {{DOMAIN_SCOPE_PATTERN}} | decided |
| Canonical Vocabulary / Glossary Ref | `{{VOCABULARY_REF}}` | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Domain Boundaries, Invariants & Alternatives {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `CAP-*` and `ADR-*`, or `ENTITY-*` and `MSG-*`). On `00-overview.md` (`page_class: overview`) and `99-fitness.md` (`page_class: verification`), cite the owning skill's `<OWNER>-FIT-*` prefix. When placed inside a `11-*`..`22-*` concern module under `02-domains/`, align owned IDs to that module's declared MOD-4 prefix.

{{FORCES_MECHANISM_AND_BOUNDARY}}

### Alternatives Rejected (Why This Over Alternatives)

| Option | Why This Was Rejected Over Chosen Approach | What Breaks If Assumed Condition Shifts | Reversal Evidence Trigger |
|---|---|---|---|
| {{OPTION}} | {{REASON}} | {{WHAT_BREAKS_IF_SHIFTED}} | {{REVERSAL_TRIGGER}} |

### Domain Invariants & What Breaks If Violated

State each domain invariant as a numbered testable predicate with explicit boundary conditions, what breaks if violated, and detection probe:

| Invariant ID | Quantified Rule / Boundary Condition | What Breaks If Violated | Detection / Probe Ref |
|---|---|---|---|
| `{{STABLE_ID}}` | {{INVARIANT_NAME}} — {{WHAT_MUST_HOLD}} | {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}} | `{{FITNESS_PROBE_REF}}` |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Spec | `<= 350L` / `<= 2500` tok | `canonical` | Valid on both domain seams (`02-domains/.../{module}/`) and Task SSOT slots; required shape for all domain seams |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` on domain seams); list every shard in `shards[]` and Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (no leading `NN-`, H1-H3 max) |

## Domain Seams, Owned Modules & Context Handoffs {#interfaces}

| Module / Seam Name | Stable ID | Inbound Inputs / Triggers | Emitted Outputs / Contracts | Consistency & Failure Contract |
|---|---|---|---|---|
| {{MODULE_OR_SEAM_NAME}} | `{{SEAM_OR_MODULE_ID}}` | {{INBOUND_INPUTS_OR_TRIGGERS}} | {{EMITTED_OUTPUTS_OR_CONTRACTS}} | {{CONSISTENCY_AND_FAILURE_CONTRACT}} |

### Ownership & Cross-Domain Handoffs

| Concern | Owner | Typed Handoff Payload | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Failure Modes & Open Unknowns {#risks}

| Risk / Open Decision Ref | Failure Mode & Blast Radius | Detection Signal | Mitigation / Rollback Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{COUPLING_OR_UNKNOWN_DETAIL}} | {{DETECTION_SIGNAL}} | {{MITIGATION_OR_BOUNDARY_GUARD}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
