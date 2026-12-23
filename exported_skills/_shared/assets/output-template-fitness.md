---
generated: true
primary_layer: "content"
produced_by: "{{PRODUCED_BY}}"
run: "{{RUN_ID}}"
source_digest: "{{SOURCE_DIGEST}}"
source_hashes: []
last_reviewed: "{{LAST_REVIEWED_YYYY_MM_DD}}"
review_cycle_days: 30
ssot_topic: "{{SSOT_TOPIC}}"
authority_role: "canonical"
diataxis_quadrant: "reference"
---
# {{TITLE}} - Fitness Self-Check [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Verdict / Probe Scope:** {{WHAT_WAS_PROBED_AND_THE_VERDICT}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

A self-check is supporting evidence, never the authoritative gate. Where an executable gate exists, it decides and this document records what it said. This fitness record aligns with ISO/IEC 25010:2023 (Product Quality Model) and IEEE 1012 (System and Software Verification and Validation). National or regional regulatory assertions are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

{{PROBE_SCOPE_AND_LIMITS}}

| Attribute | Value | Provenance |
|---|---|---|
| Target System / Slice | {{TARGET_SLICE}} | {{PROVENANCE_CLASS}} |
| Quality Model Baseline | ISO/IEC 25010:2023 / IEEE 1012 | observed |
| Probe Environment | {{PROBE_ENVIRONMENT}} | observed |
| Authoritative Gate Command | `{{ARGV}}` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Fitness Criteria & Evaluation Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (`*-FIT` criterion IDs are exempt from the prefix cap).

### Fitness Probe Matrix

For each criterion: record what was probed, how it was probed, and what the result licenses you to claim. "Reviewed" is not a method; name the concrete executable probe. Every `pass` or `fail` row must record the executed command `argv`, numeric exit code, and UTC ISO-8601 timestamp (otherwise mark `undetermined`).

| Criterion ID | Criterion | Probe Method | Evidence (Command `argv`) | Exit | Evidence Timestamp (UTC) | Result | Limits of the Claim |
|---|---|---|---|---:|---|---|---|
| `{{FIT_ID}}` | {{CRITERION}} | {{HOW_IT_WAS_PROBED}} | `{{PATH_OR_ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` | pass / fail / undetermined | {{WHAT_THIS_DOES_NOT_SHOW}} |

### Authority-Provided vs `ASSUMPTION-LOAD-BEARING` Expiry & Revisit Tracker

Separate verified `authority-provided` facts from `ASSUMPTION-LOAD-BEARING` hypotheses. Any expired or falsified load-bearing assumption must trigger re-probing or emit an `ASSUMPTION-LOAD-BEARING` blocker conforming to `_shared/schemas/blocker-payload.schema.json`.

| Claim / Assumption ID | Classification (`authority-provided` / `ASSUMPTION-LOAD-BEARING`) | Source or Hypothesis | What Breaks If Violated | Expiry / Revisit Date (YYYY-MM-DD) | Re-Probe Command (`argv`) | Owner |
|---|---|---|---|---|---|---|
| `{{ASSUMPTION_ID}}` | authority-provided / ASSUMPTION-LOAD-BEARING | {{SOURCE_OR_HYPOTHESIS}} | {{WHAT_BREAKS_IF_VIOLATED}} | `{{REVISIT_DATE_YYYY_MM_DD}}` | `{{REPROBE_ARGV}}` | {{ASSUMPTION_OWNER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Self-Check | `<= 350L` / `<= 2500` tok | `canonical` | Allowed on Task SSOT slots and domain seams (`02-domains/.../{module}/`) as a single unsharded file |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only (`allowed_on_domain_seams: false` under `02-domains/.../{module}/`); lists every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Task SSOT slots only (`allowed_on_domain_seams: false`); flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Evidence Handoffs & Provenance {#interfaces}

| Failing Criterion / Concern | Escalation Owner | Typed Repair / Handoff Payload | Blocked Until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Residual Risks, Failure Modes & Open Unknowns {#risks}

{{WHAT_REMAINS_UNVERIFIED_AND_WHO_ACCEPTED_IT}}

Unverified criteria or failed probes must emit a blocker conforming to `_shared/schemas/blocker-payload.schema.json` rather than marking the check as passing.

| Risk / Unknown Ref | Failure Mode & Unverified Scope | Detection Signal | Mitigation / Compensating Control & Rollback | Risk Acceptor | Re-Probe Trigger | Blocker Code (if open) |
|---|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{UNVERIFIED_SCOPE}} | {{DETECTION_SIGNAL}} | {{ACCEPTOR_AND_CONTROL}} | {{RISK_ACCEPTOR}} | {{REPROBE_TRIGGER}} | {{BLOCKER_CODE_OR_NONE}} |

### Open Handoff & Blocker Payloads

{{REQUEST_PAYLOADS_OR_NONE}}

## Verification & Traceability {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Authoritative Fitness Gate | `{{ARGV}}` | {{EXIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
