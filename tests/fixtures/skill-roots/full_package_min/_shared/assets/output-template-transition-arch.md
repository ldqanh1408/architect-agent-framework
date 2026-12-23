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
# {{TRANSITION_ARCH_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Transition & Coexistence Strategy:** {{BASELINE_TO_TARGET_TRANSITION_SCOPE_AND_COEXISTENCE_GOAL}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This transition architecture aligns with ISO/IEC/IEEE 42010:2022 (Baseline, Transition, and Target Architecture Descriptions), ISO/IEC/IEEE 15288:2023 (System Life Cycle Processes - Transition and Disposal), ISO/IEC 25010:2023 (Compatibility and Coexistence), and ISO/IEC 27001:2022 (Information Security Continuity during change). National or regional regulatory cutover freezes are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context, Baseline State & Transition Horizon {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Transition Program ID | `{{STABLE_ID}}` | {{PROVENANCE_CLASS}} |
| Baseline Architecture Ref | {{BASELINE_ARCH_REF}} | {{PROVENANCE_CLASS}} |
| Target Architecture Ref | {{TARGET_ARCH_REF}} | {{PROVENANCE_CLASS}} |
| Transition Pattern | {{TRANSITION_PATTERN}} | {{PROVENANCE_CLASS}} |
| Cutover Freeze Window / SLO | {{CUTOVER_WINDOW_SLO}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

### Transition Wave & Plateau Roadmap

| Wave / Plateau | Entry Gate | Capability Delta Delivered | Legacy Retired | Coexistence State | Target Exit Criterion |
|---|---|---|---|---|---|
| {{WAVE_ID}} | {{WAVE_ENTRY_GATE}} | {{CAPABILITY_DELTA}} | {{LEGACY_RETIRED}} | {{COEXISTENCE_STATE}} | {{WAVE_EXIT_CRITERION}} |

## Migration Decisions, Coexistence Rules & Invariants {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `MIG-*` and `ADR-*`, or `GOV-*` and `ADR-*`).

### Architectural Transition Decisions

| Decision ID | Wave Scope | Coexistence / Dual-Run Decision | Irreversibility / Point-of-No-Return | Approver |
|---|---|---|---|---|
| `{{DECISION_ID}}` | {{WAVE_SCOPE}} | {{COEXISTENCE_DECISION}} | {{IRREVERSIBILITY_GATE}} | {{APPROVER_ROLE}} |

### Testable Transition & Cutover Invariants (What Breaks If Violated)

State each as a verifiable invariant checked before traffic shift (single authoritative write system-of-record per entity to prevent split-brain, bounded rollback RTO/RPO before irreversible schema retirement, and measured shadow-traffic parity tolerance).

| Invariant ID | Quantified Rule | What Breaks If Violated | Detection / Parity Probe |
|---|---|---|---|
| `{{STABLE_ID}}-1` | {{INVARIANT_NAME}} — {{WHAT_MUST_HOLD}} | {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}} | `{{PARITY_PROBE_REF}}` |

### Alternatives Rejected (Transition & Coexistence Pattern)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Transition Plan | `<= 350L` / `<= 2500` tok | `canonical` | Allowed on Task SSOT slots and domain seams (`02-domains/.../{module}/`) as a single unsharded file |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); lists every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Cutover Interfaces, Dual-Run Contracts & Handoffs {#interfaces}

### Coexistence Adapters, Data Sync & Rollback Contracts

| Seam / Adapter | Legacy Endpoint | Target Endpoint | Sync / CDC Mode & Lag SLO | Rollback Trigger & Procedure |
|---|---|---|---|---|
| {{ADAPTER_SEAM}} | {{LEGACY_ENDPOINT}} | {{TARGET_ENDPOINT}} | {{CDC_SYNC_MODE_AND_SLO}} | {{ROLLBACK_PROCEDURE}} |

### Ownership & Handoffs

| Wave / Concern | Owner | Handoff Payload (Runbook / Cutover Receipt) | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Cutover Hazards & Open Unknowns {#risks}

Record every unverified rollback path, CDC lag hazard, or irreversible schema dependency as a typed blocker conforming to `_shared/schemas/blocker-payload.schema.json`.

| Risk / Unknown Ref | Failure Mode (Wave & Blast Radius) | Detection Signal | Rollback / Mitigation Strategy | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{WAVE_BLAST_RADIUS}} | {{DETECTION_SIGNAL}} | {{ROLLBACK_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

### Open Handoff & Blocker Payloads

{{REQUEST_PAYLOADS_OR_NONE}}

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Shadow Parity / Dry-Run Cutover Gate | `{{TRANSITION_VERIFY_ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
