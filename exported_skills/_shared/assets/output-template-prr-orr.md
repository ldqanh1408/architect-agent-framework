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
# {{READINESS_REVIEW_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Readiness Verdict & Scope:** {{READINESS_SERVICE_SCOPE_GO_LIVE_GATE_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This Production and Operational Readiness Review (PRR/ORR) aligns with ISO/IEC 20000-1:2018 (IT Service Management), ISO/IEC 25010:2023 (Reliability and Maintainability), ISO 22301:2019 (Business Continuity), and OpenSLO v1.0 error-budget governance. National or regional uptime or continuity mandates are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Operational Baseline {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Service / Release ID | `{{SERVICE_ID}}` | {{PROVENANCE_CLASS}} |
| Operational Tier & On-Call Rotation | {{TIER_AND_ONCALL}} | {{PROVENANCE_CLASS}} |
| Availability & Latency SLO Target | {{SLO_TARGETS}} | {{PROVENANCE_CLASS}} |
| Recovery Targets (RTO / RPO) | {{RTO_RPO_TARGETS}} | {{PROVENANCE_CLASS}} |
| Authoritative Schemas | `_shared/schemas/openslo-burnrate.schema.json`, `_shared/schemas/repair-receipt.schema.json`, `_shared/schemas/blocker-payload.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Go-Live Gates, Error-Budget & Rollback Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `OPS-*` and `SLO-*`, or `RES-*` and `OPS-*`).

### PRR / ORR Gate Checklist

| Readiness Domain (`slo-observability` / `capacity-load` / `backup-dr` / `security-secrets` / `rollback-runbook`) | Mandatory Numeric Criterion | What Breaks If Violated | Drill / Evidence Artifact | Gate Status (`ready` / `waived` / `blocked`) | Sign-Off Owner |
|---|---|---|---|---|---|
| {{READINESS_DOMAIN}} | {{NUMERIC_READINESS_CRITERION}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{DRILL_OR_EVIDENCE_REF}} | {{GATE_STATUS}} | {{SIGNOFF_OWNER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded PRR/ORR | `<= 350L` / `<= 2500` tok | `canonical` | Domain seams (`12-slo/`, `22-resilience/`) stay unsharded; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Interfaces, Contracts & Handoffs {#interfaces}

SLO indicators, burn-rate alerts, and release freezes map 1:1 to `_shared/schemas/openslo-burnrate.schema.json` (`service`, `indicator`, `objectives`, `burn_rate_alerts`, `blast_radius_budget`, `error_budget_policy`), and blocked go-live items emit `_shared/schemas/blocker-payload.schema.json`.

| Operational Concern (Delivery to SRE / NOC) | Runbook / Telemetry Asset | Burn-Rate Freeze Policy | Escalation SLA (min) | Owner |
|---|---|---|---:|---|
| {{OPERATIONAL_CONCERN}} | {{RUNBOOK_OR_TELEMETRY_REF}} | {{BURN_RATE_FREEZE_POLICY}} | {{ESCALATION_SLA_MIN}} | {{OPERATIONAL_OWNER}} |

## Risks, Failure Modes & Open Unknowns {#risks}

| Readiness Gap / Unknown Ref | Failure Mode & Blast Radius | Detection Signal | Rollback / Mitigation Runbook | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{READINESS_GAP_REF}}` | {{BLAST_RADIUS_IMPACT}} | {{DETECTION_SIGNAL}} | {{ROLLBACK_RUNBOOK_REF}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{READINESS_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| OpenSLO Burn-Rate Schema Gate | `python -B _shared/scripts/check_output_docs.py {{OPENSLO_ARTIFACT_PATH}} --strict` | {{EXIT_CODE_OPENSLO}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
