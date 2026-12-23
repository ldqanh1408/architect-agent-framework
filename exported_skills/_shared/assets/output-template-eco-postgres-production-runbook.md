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
# {{POSTGRES_RUNBOOK_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Runbook Scope & Guardrails:** {{POSTGRES_PRODUCTION_RUNBOOK_SCOPE}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This PostgreSQL 18/19 production operations runbook covers MVCC autovacuum freeze-age protection, Row-Level Security (RLS) under transaction-mode connection pooling, `pgvector` HNSW index tuning, zero-downtime DDL migrations, and outbox/WAL logical CDC parity. It aligns with ISO/IEC 25010:2023 (Reliability and Performance Efficiency) and ISO/IEC 27001:2022 (Multi-Tenant Access Isolation). Regional data-residency or retention statutes are never hardcoded here; jurisdictional rules bind solely at runtime via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Runbook ID | `{{RUNBOOK_ID}}` | {{PROVENANCE_CLASS}} |
| PostgreSQL Engine Version | `{{PG_VERSION}}` (`18` / `19`) | {{PROVENANCE_CLASS}} |
| Connection Pooler & Mode | `{{POOLER_ENGINE}}` (`pgbouncer` / `odyssey` / `supavisor` / `built-in`, `transaction` mode) | {{PROVENANCE_CLASS}} |
| Owner Fitness Prefix | `{{OWNER_FIT_PREFIX}}` (`PGVQ-FIT-*`) | observed |
| Authoritative Schema | `_shared/schemas/pg18-mvcc-rls-pgvector.schema.json` (plus `pg-kafka-ops-config.schema.json` legacy shim) | observed |
| Cluster Telemetry Ref | `{{PG_TELEMETRY_REF}}` | {{PROVENANCE_CLASS}} |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## MVCC, RLS Pooling, pgvector & Migration Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `PG-*` and `MIG-*`, or `PG-*` and `SEC-*`).

| Decision ID | Policy / Invariant Rule | Quantitative Bound / Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | Enforce proactive XID wraparound headroom via `autovacuum_freeze_max_age`, `vacuum_freeze_min_age`, and PostgreSQL 18+ AIO GUCs (`io_method`, `io_workers`, `io_max_concurrency`, `io_combine_limit`) | `autovacuum_freeze_max_age` in `100000000..1500000000`; `wraparound_alert_pct <= {{WRAPAROUND_ALERT_PCT}}` (`1..90%`); `io_method = {{IO_METHOD}}` (`worker` / `io_uring` / `sync`), `io_workers = {{IO_WORKERS}}`, `io_max_concurrency = {{IO_MAX_CONCURRENCY}}`, `io_combine_limit = {{IO_COMBINE_LIMIT}}` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_RLS}}` | Isolate multi-tenant RLS claims strictly inside transaction boundaries under pooled connections using `(SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)` InitPlan and forbid tautological `USING (true)` policies | `set_local_role_per_tx: true`; `tenant_claim_reset_on_checkin: true`; `force_row_level_security: true`; `0` `USING (true)` tenant policies | {{APPROVER_ROLE}} |
| `{{DECISION_ID_VEC}}` | Size `pgvector` HNSW graph parameters (`m`, `ef_construction`, `ef_search` per `src/hnsw.h` hard C bounds) and enable iterative scan for selective RLS/WHERE post-filtering | `m` in `2..100`; `ef_construction` in `4..1000` (`>= m`); `ef_search` in `1..1000`; `iterative_scan = {{ITERATIVE_SCAN_MODE}}` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_MIG}}` | Execute schema changes exclusively via expand-contract with strict `lock_timeout` guards, `CONCURRENTLY` index builds, and outbox/CDC parity checks | `lock_timeout <= {{LOCK_TIMEOUT_MS}}` ms (`<= 2000` ms); `statement_timeout <= {{STMT_TIMEOUT_MS}}` ms; `0` unguarded `ACCESS EXCLUSIVE` locks | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Runbook | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Operational Procedures, Tunables & Parity Interfaces {#interfaces}

Every structured config under `**/30-eco-data-engines/*.{json,yaml}` maps 1:1 to `_shared/schemas/pg18-mvcc-rls-pgvector.schema.json` (or `_shared/schemas/pg-kafka-ops-config.schema.json` for combined bundles).

### Procedure 1: MVCC Autovacuum Freeze & Wraparound Response (`autovacuum_freeze_age_guard`)

| Step | Parameter / Diagnostic Check | Target Setting / Command Action | Rollback / Safety Guard |
|---:|---|---|---|
| `1` | `autovacuum_freeze_max_age` / `vacuum_freeze_min_age` / `io_method` | `{{FREEZE_MAX_AGE}}` / `{{FREEZE_MIN_AGE}}` (`io_method: {{IO_METHOD}}`, `io_workers: {{IO_WORKERS}}`, `io_max_concurrency: {{IO_MAX_CONCURRENCY}}`, `io_combine_limit: {{IO_COMBINE_LIMIT}}`) | Never disable `autovacuum = on` globally; verify `RLIMIT_MEMLOCK` + container seccomp before enabling `io_uring`, or fall back to `worker` |
| `2` | Table XID age ranking (`age(relfrozenxid)`) | Alert at `wraparound_alert_pct = {{WRAPAROUND_ALERT_PCT}}%`; inspect `pg_stat_activity` and `pg_prepared_xacts` for blockers | Terminate idle-in-transaction sessions exceeding `{{IDLE_TX_TIMEOUT_MS}}` ms before freeze |
| `3` | Targeted freeze execution | Run throttled `VACUUM (FREEZE, ANALYZE, VERBOSE)` on top-aged relations with `vacuum_cost_limit` bound | Monitor WAL generation rate and replication lag `<= {{MAX_REPL_LAG_MB}}` MB |

### Procedure 2: Transaction-Mode RLS & Pooler Isolation (`rls_pool_transaction_mode`)

| Control | Schema Field | Mandatory SQL / Pooler Procedure | Verification Evidence |
|---|---|---|---|
| Per-Transaction Role & Claim | `set_local_role_per_tx` (`true`) | Execute `SET LOCAL ROLE {{APP_TENANT_ROLE}}` and `SELECT set_config('app.tenant_id', $1, true)` inside every transaction; enforce policy predicate `(SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)` InitPlan | `0` session-level `SET` statements in logs; `0` SQLSTATE `22P02` empty-GUC cast errors |
| Pool Check-In Hygiene | `tenant_claim_reset_on_checkin` (`true`) | Enforce `server_reset_query = DISCARD ALL` / pool transaction reset on connection return | Cross-tenant isolation integration test receipt `{{RLS_TEST_RECEIPT_REF}}` |
| Table-Owner Enforcement | `force_row_level_security` (`true`) | Apply `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`; audit `pg_policies` for `0` `USING (true)` clauses | `pg_policies` catalog dump digest `{{PG_POLICIES_DIGEST}}` |

### Procedure 3: `pgvector` HNSW Tuning, Zero-Downtime DDL & Outbox CDC Parity

| Subsystem | Schema Field / Parameter | Configured Target | Operational Invariant |
|---|---|---|---|
| `pgvector` HNSW Graph | `pgvector_hnsw_ef` (`m`, `ef_construction`, `ef_search`) | `m={{HNSW_M}}` (`2..100`), `ef_construction={{HNSW_EF_CONSTRUCT}}` (`4..1000`, `>= m`), `ef_search={{HNSW_EF_SEARCH}}` (`1..1000`) | Size `maintenance_work_mem` so graph build stays in RAM (exceeding it falls back to on-disk graph page access via `shared_buffers`, not disk sort); recall@10 `>= {{MIN_RECALL_AT_10}}` |
| Filtered Vector Recall | `pgvector_hnsw_ef.iterative_scan` | `{{ITERATIVE_SCAN_MODE}}` (`off` / `relaxed_order` / `strict_order`) | Prevents empty/under-filled result sets under selective RLS `WHERE` filters |
| Zero-Downtime DDL | `lock_timeout` / `NOT VALID` / `CONCURRENTLY` | Prefix every DDL SQL block with `SET LOCAL lock_timeout = '{{LOCK_TIMEOUT_MS}}ms'`; `ADD CONSTRAINT ... NOT VALID` then `VALIDATE CONSTRAINT` | Retry with backoff on lock acquisition timeout; never run unguarded `ALTER`/`CREATE INDEX`/`DROP`/`TRUNCATE` |
| Outbox / WAL CDC Parity | `outbox_cdc_parity` (`pattern`, `dlq_topic`) | Pattern `{{OUTBOX_CDC_PATTERN}}` (`transactional-outbox` / `wal-logical-cdc`); DLQ `{{DLQ_TOPIC}}` | Monitor `pg_replication_slots` retained WAL `<= {{MAX_SLOT_WAL_GB}}` GB |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter: `produced_by` single kebab-case slug, `source_hashes: [{path, sha256}]`, quoted `last_reviewed: "YYYY-MM-DD"`, `authority_role` in `{canonical, delta-only, shard}`, `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{PG_RUNBOOK_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Failure Modes & Compensating Controls {#risks}

| Risk / Unknown Ref | Impact & Failure Mode | Detection Signal | Mitigation / Rollback Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|---|
| `{{RISK_REF_WRAPAROUND}}` | Orphaned slot or long tx pins `xmin` -> XID wraparound shutdown | `age(relfrozenxid)` > `wraparound_alert_pct <= 75%` | `idle_in_transaction_session_timeout`, `max_slot_wal_keep_size`, throttled `VACUUM (FREEZE)` | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_RLSLEAK}}` | Session `SET app.tenant_id` leaks across PgBouncer pool | Session-level `SET` in logs or canary mismatch | `set_local_role_per_tx: true`, `tenant_claim_reset_on_checkin: true`, `DISCARD ALL` | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_DDLLOCK}}` | Unguarded `ALTER TABLE` blocks OLTP via `ACCESS EXCLUSIVE` queue | `pg_locks` blocked count or `lock_timeout` alert | `SET LOCAL lock_timeout <= 2000ms` retry loop, `CONCURRENTLY`, fast DDL abort | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Audit Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| PostgreSQL 18 MVCC / RLS Gate | `python -B _shared/scripts/validators/check_pg18_mvcc_rls.py {{OUTPUT_SCHEMA_TARGET}} --strict` | {{EXIT_CODE_DOMAIN}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
