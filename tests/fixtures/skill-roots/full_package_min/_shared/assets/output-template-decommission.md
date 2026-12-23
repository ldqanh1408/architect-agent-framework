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
# {{DECOMMISSION_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Decommission Verdict & Boundary:** {{DECOMMISSION_SYSTEM_SCOPE_AND_TERMINATION_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This legacy system and data decommission plan aligns with ISO 15489-1:2016 (Records Management), ISO/IEC 27002:2022 Controls 8.10 (Information Deletion) and 8.14 (Redundancy), and FOCUS 1.0 (FinOps Cost Reclamation). National or regional retention and legal-hold statutes are never hardcoded here; jurisdictional schedules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Decommission Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Decommission Plan ID | `{{DECOMMISSION_ID}}` | {{PROVENANCE_CLASS}} |
| Target Legacy System / Assets | {{LEGACY_SYSTEM_REF}} | {{PROVENANCE_CLASS}} |
| Successor System / Replacement | {{SUCCESSOR_SYSTEM_REF}} | {{PROVENANCE_CLASS}} |
| Jurisdiction / Legal-Hold Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| Estimated Monthly Cost Reclaimed (FOCUS) | {{MONTHLY_COST_RECLAIMED}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Drain Checkpoints, Point-of-No-Return & Revocation Policy {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `MIG-*` and `ADR-*`, plus `SEAM-*`).

### Traffic Drain & Cutover Checkpoints

| Phase / Step | Entry Precondition | Drain / Dark-Launch Action | Zero-Traffic Soak Window (h) | Abort / Rollback Trigger | Owner |
|---|---|---|---:|---|---|
| {{DRAIN_PHASE}} | {{ENTRY_PRECONDITION}} | {{DRAIN_ACTION}} | {{SOAK_WINDOW_HOURS}} | {{ABORT_TRIGGER}} | {{PHASE_OWNER}} |

### Archive, Legal-Hold & Cryptographic Erasure Verification

| Data Store / Dataset | Retention & Legal-Hold Gate | Archive Destination & Digest | Erasure Method | Sign-Off Evidence |
|---|---|---|---|---|
| `{{DATA_STORE_REF}}` | {{LEGAL_HOLD_GATE}} | `{{ARCHIVE_DEST_DIGEST}}` | {{ERASURE_METHOD}} | {{SIGNOFF_EVIDENCE}} |

### Rollback Point-of-No-Return (PONR) & Cost Reclamation

| Milestone ID | Irreversible Action & What Breaks If Premature | PONR Pre-Check Gate | Reclaimed Resource & Monthly Delta |
|---|---|---|---|
| `{{MILESTONE_ID}}` | {{IRREVERSIBLE_ACTION}} | {{PONR_PRECHECK_GATE}} | {{RECLAIMED_RESOURCE_DELTA}} |

### Alternatives Rejected (Retirement Strategy)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Decommission Plan | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## DNS, IAM, Secret Revocation & Consumer Handoffs {#interfaces}

| Dependency / Identity | Type (DNS / IAM Role / Secret / Webhook) | Deprecation Notice Window (d) | Revocation Sequence & Audit Check | Blocked Until |
|---|---|---:|---|---|
| `{{DEPENDENCY_ID}}` | {{DEPENDENCY_TYPE}} | {{NOTICE_WINDOW_DAYS}} | {{REVOCATION_SEQUENCE}} | {{BLOCKED_UNTIL_CONDITION}} |

## Risks, Zombie Dependencies & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Zombie Caller, Legal-Hold, or Re-Enablement) | Detection Signal | Mitigation / Scream-Test Rollback | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{DECOMMISSION_RISK_DETAIL}} | {{DETECTION_SIGNAL}} | {{SCREAM_TEST_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{DECOMMISSION_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Zero-Traffic & Revocation Audit Gate | `{{DECOMMISSION_AUDIT_COMMAND}}` | {{EXIT_CODE_DECOMM_AUDIT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
