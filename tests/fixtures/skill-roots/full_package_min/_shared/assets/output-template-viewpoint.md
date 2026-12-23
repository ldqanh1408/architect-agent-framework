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
diataxis_quadrant: "reference"
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Viewpoint Scope & Correspondence:** {{THIS_PAGES_SCOPE_AND_WHAT_IT_RULES_OUT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This architecture viewpoint conforms to ISO/IEC/IEEE 42010:2022 Clauses 6 and 8 (Architecture Descriptions, Correspondences, Architecture Viewpoints, and Model Kinds). National or regional governance mandates are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Stakeholders & Audience {#context}

> Which view serves which concern?

| Attribute | Value | Provenance |
|---|---|---|
| Viewpoint ID | `{{STABLE_ID}}` | {{PROVENANCE_CLASS}} |
| ISO/IEC/IEEE 42010 Frame | {{VIEWPOINT_FRAME}} | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Stakeholder Concerns Framed

{{THE_STAKEHOLDER_CONCERNS_THIS_VIEWPOINT_FRAMES}}

| Concern Ref | Stakeholder Group | Architecture Question Answered |
|---|---|---|
| {{CONCERN_REF}} | {{STAKEHOLDER_GROUP}} | {{ARCHITECTURE_QUESTION}} |

### Intended Audience & Usage

{{WHO_READS_VIEWS_BUILT_FROM_IT}}

## Viewpoint Decisions, Notation & Correspondence Rules {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `VIEW-*` and `ADR-*`, or `REQ-*` and `ADR-*`).

### Model Kinds & Notation Standards

{{THE_MODEL_KINDS_AND_NOTATION_USED}}

| Model Kind | Notation Standard | Permitted Elements | Forbidden Elements |
|---|---|---|---|
| {{MODEL_KIND}} | {{NOTATION_STANDARD}} | {{PERMITTED_ELEMENTS}} | {{FORBIDDEN_ELEMENTS}} |

### Correspondence Rules & What Breaks If Violated

{{WHAT_MUST_AGREE_BETWEEN_THIS_VIEW_AND_ITS_NEIGHBOURS}}

| Invariant ID | Correspondence Rule | What Breaks If Violated | Detection / Cross-View Probe |
|---|---|---|---|
| `{{STABLE_ID}}-1` | {{INVARIANT_NAME}} — {{WHAT_MUST_HOLD}} | {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}} | `{{CORRESPONDENCE_PROBE_REF}}` |

### Alternatives Rejected (Notation & Viewpoint Framing)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Viewpoint | `<= 350L` / `<= 2500` tok | `canonical` | Allowed on Task SSOT slots and domain seams (`02-domains/.../{module}/`) as a single unsharded file |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); lists every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Realising Views, Interfaces & Handoffs {#interfaces}

### Realising Views in Workspace

{{THE_VIEWS_IN_THIS_WORKSPACE_THAT_IMPLEMENT_IT}}

| View ID | View Title | Path (`.md` & `.puml`) | Owner | Sync Status |
|---|---|---|---|---|
| `{{VIEW_ID}}` | {{VIEW_TITLE}} | `{{VIEW_PATH}}` | {{OWNER}} | {{SYNC_STATUS}} |

### Ownership & Handoffs

| Concern | Owner | Handoff Payload | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, View Drift & Open Unknowns {#risks}

Record unresolved cross-view mismatches as typed blockers conforming to `_shared/schemas/blocker-payload.schema.json`.

| Risk / Unknown Ref | Failure Mode (Cross-View Inconsistency Impact) | Detection Signal | Mitigation / Reconciliation Rule | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{INCONSISTENCY_IMPACT}} | {{DETECTION_SIGNAL}} | {{RECONCILIATION_RULE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

### Open Handoff & Blocker Payloads

{{REQUEST_PAYLOADS_OR_NONE}}

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Cross-View Correspondence Gate | `{{ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
