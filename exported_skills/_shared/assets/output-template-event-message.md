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
# {{EVENT_MESSAGE_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Event Contract & Boundary:** {{EVENT_FACT_SCOPE_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This event message contract aligns with AsyncAPI v3.0, CloudEvents v1.0.2, and Open Data Contract Standard (`ODCS v3.2.0`). Do not duplicate wire-format field prose already defined in the authoritative AsyncAPI schema. National or regional event-retention or audit statutes are never hardcoded here; jurisdictional overlays bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Message / Topic ID | `{{MESSAGE_ID}}` | {{PROVENANCE_CLASS}} |
| Business Fact Asserted (past tense) | {{DOMAIN_FACT_ASSERTED}} | {{PROVENANCE_CLASS}} |
| Single Producer Component & Trigger | {{SINGLE_PRODUCER_AND_TRIGGER}} | {{PROVENANCE_CLASS}} |
| AsyncAPI Spec Reference | `{{ASYNCAPI_SPEC_REF}}` | observed |
| Authoritative Schemas | `_shared/schemas/odcs-data-contract.schema.json`, `_shared/schemas/pg-kafka-ops-config.schema.json` | observed |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Delivery, Ordering & Schema Evolution Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `MSG-*` and `STREAM-*`).

| Decision ID | Partition Key & Ordering Scope | Delivery & Deduplication Guarantee (`at-least-once` / `EOS` + idempotency key) | Compatibility Rule (`BACKWARD` / `FULL_TRANSITIVE`) | What Breaks If Violated | Poison-Pill & DLQ Policy |
|---|---|---|---|---|---|
| `{{DECISION_ID}}` | {{PARTITION_KEY_AND_ORDERING}} | {{DELIVERY_AND_IDEMPOTENCY}} | {{COMPATIBILITY_MODE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{DLQ_AND_POISON_PILL_RULE}} |

### Alternatives Rejected (Messaging & Ordering Choices)

| Option | Why Not Taken | Reversal Trigger |
|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Event Page | `<= 350L` / `<= 2500` tok | `canonical` | Domain seams (`12-events/`, `12-domain-events/`) stay unsharded; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Task SSOT slots only; must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## 3. Executable Boilerplate

```json
{{CLOUDEVENTS_OR_BROKER_MESSAGE_SCHEMA}}
```

## Interfaces, Contracts & Handoffs {#interfaces}

Broker durability and transactional fencing invariants map to `_shared/schemas/pg-kafka-ops-config.schema.json` (`acks`, `min_insync_replicas`, `eos_transactional_id_fencing`, `schema_registry_compatibility`), and cross-team consumer handoffs map to `_shared/schemas/handoff-envelope.schema.json`.

| Consumer Component | Trigger / Filter Predicate | Side Effect & Idempotency Key | Retry Budget (attempts / max ms) & DLQ Target | Owner |
|---|---|---|---|---|
| {{CONSUMER_COMPONENT}} | {{CONSUMER_FILTER_PREDICATE}} | {{SIDE_EFFECT_AND_IDEMPOTENCY_KEY}} | {{RETRY_BUDGET_AND_DLQ}} | {{CONSUMER_OWNER}} |

## Risks, Trade-offs & Open Unknowns {#risks}

| Risk / Unknown Ref | Failure Mode (Out-of-Order, Replay Storm, or Schema Drift) | Detection Signal | Mitigation / Fencing & Rollback Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF}}` | {{EVENT_RISK_DETAIL}} | {{DETECTION_SIGNAL}} | {{FENCING_OR_MITIGATION}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Traceability {#verification}

### Traceability & Provenance Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{EVENT_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

### Verification & Audit Gate

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Broker / ODCS Schema Gate | `python -B _shared/scripts/check_output_docs.py {{BROKER_OR_ODCS_CONFIG_PATH}} --strict` | {{EXIT_CODE_SCHEMA}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
