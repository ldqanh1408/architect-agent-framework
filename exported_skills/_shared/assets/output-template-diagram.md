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
# {{TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line View & Scope:** {{THE_VIEW_ITS_SCOPE_AND_WHAT_IT_SHOWS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This architecture view aligns with ISO/IEC/IEEE 42010:2022 (Architecture Views and Viewpoints) and standardized visual notation disciplines (ISO/IEC 19510 BPMN, UML, and C4). National or regional regulatory constraints are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

{{THE_VIEW_CONTENT_AND_ITS_BOUNDARY}}

| Attribute | Value | Provenance |
|---|---|---|
| View ID | `{{STABLE_ID}}` | {{PROVENANCE_CLASS}} |
| Governing Viewpoint | {{VIEWPOINT_REF}} | {{PROVENANCE_CLASS}} |
| Sibling Diagram Source | `{{DIAGRAM_STEM}}.puml` | observed |
| Notation Standard | {{NOTATION_STANDARD}} | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## View Decisions & Diagram Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `VIEW-*` and `ADR-*`, or `REQ-*` and `ADR-*`).

### Diagram & Correspondence Invariants (What Breaks If Violated)

State each as a verifiable invariant checked against `{{DIAGRAM_STEM}}.puml`: every node, trust boundary, and directed edge must correspond 1:1 to a named SSOT component or interface with zero undocumented external sinks.

| Invariant ID | Quantified Correspondence Rule | What Breaks If Violated | Detection / Render Gate |
|---|---|---|---|
| `{{STABLE_ID}}-1` | {{INVARIANT_NAME}} — {{WHAT_MUST_HOLD}} | {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}} | `{{DIAGRAM_RENDER_ARGV}}` |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded View | `<= 350L` / `<= 2500` tok | `canonical` | Allowed on Task SSOT slots and domain seams (`02-domains/.../{module}/`) as a single unsharded file |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); lists every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## 3. Executable Boilerplate

```mermaid
{{MERMAID_DIAGRAM_SPECIFICATION}}
```

## Diagram Source, Interfaces & Handoffs {#interfaces}

### Rendered Diagram & Sibling Source

Diagram source is the sibling `.puml` with the same stem (`{{DIAGRAM_STEM}}.puml`).

```plantuml
{{PLANTUML_BODY}}
```

{{DIAGRAM_EXPLANATION}}

### Element-to-SSOT Interface Mapping

| Diagram Element | Role / Interface | Contract or Schema Ref | Boundary / Protocol |
|---|---|---|---|
| {{ELEMENT_NAME}} | {{ELEMENT_ROLE}} | {{CONTRACT_OR_SCHEMA_REF}} | {{BOUNDARY_AND_PROTOCOL}} |

### Ownership & Handoffs

| Concern | Owner | Handoff Payload | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Visual Ambiguities & Open Unknowns {#risks}

Record every unverified diagram element or drift hazard as a typed blocker conforming to `_shared/schemas/blocker-payload.schema.json` when unresolved.

| Risk / Unknown Ref | Failure Mode (Affected Diagram Element & Drift) | Detection Signal | Mitigation / Sync & Rollback Rule | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{AFFECTED_ELEMENT}} | {{DETECTION_SIGNAL}} | {{MITIGATION_OR_SYNC_RULE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

### Open Handoff & Blocker Payloads

{{REQUEST_PAYLOADS_OR_NONE}}

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| PlantUML Syntax / Render Gate | `{{DIAGRAM_RENDER_ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
