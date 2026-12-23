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
# {{ROUTING_BLUEPRINT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{AI_ROUTING_CACHING_AND_SLA_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This multi-provider LLM API routing, prompt-caching, and structured-output blueprint aligns with ISO/IEC 42001, ISO/IEC 23894, ISO/IEC 25010:2023, RFC 8259 (JSON), and OpenTelemetry GenAI semantic conventions. Regional or national AI governance statutes are never hardcoded here; jurisdictional obligations bind solely at runtime via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Blueprint ID | `{{BLUEPRINT_ID}}` | {{PROVENANCE_CLASS}} |
| Primary / Fallback Providers | `{{PRIMARY_PROVIDER_ID}}` -> `{{FALLBACK_PROVIDER_ID}}` | {{PROVENANCE_CLASS}} |
| Owner Fitness Prefix | `{{OWNER_FIT_PREFIX}}` (`LAPI-FIT-*`) | observed |
| Authoritative Schema | `_shared/schemas/llm-inference-budget.schema.json` | observed |
| Telemetry & Cost Metering Ref | `{{FINOPS_TELEMETRY_REF}}` | {{PROVENANCE_CLASS}} |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Prompt-Caching, Failover & Structured-Output Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `LLM-*` and `API-*`, or `LLM-*` and `SLO-*`).

| Decision ID | Policy / Invariant Rule | Quantitative Bound / Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | Lock deterministic prefix ordering: static system instructions, tool schemas, and few-shot exemplars precede any dynamic context or timestamp | `static_system_prompt_first: true`; `no_dynamic_timestamps_in_prefix: true`; `target_prefix_hit_rate >= {{TARGET_PREFIX_HIT_RATE}}` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_ROUTE}}` | Route requests via tiered multi-provider cascade with circuit-breaker failover on HTTP `429`/`503`/`529` or TTFT threshold breach | `tiered_cascade_enabled: {{TIERED_CASCADE_BOOL}}`; `max_retry_attempts <= {{MAX_RETRY_ATTEMPTS}}` (`0..5`) | {{APPROVER_ROLE}} |
| `{{DECISION_ID_GRAMMAR}}` | Bound structured-output JSON Schema / CFG grammar compilation and constrained decoding latency with deterministic fallback | `structured_output_grammar_timeout_ms <= {{GRAMMAR_TIMEOUT_MS}}` ms (`>= 1` ms); max schema depth `<= {{MAX_SCHEMA_DEPTH}}` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_SLA}}` | Isolate interactive streaming SSE pools from asynchronous batch queues with explicit per-tenant token and spend ceilings | `ttft_p95_ms <= {{TTFT_P95_MS}}` ms; `tpot_p95_ms <= {{TPOT_P95_MS}}` ms; batch completion `<= 24` h | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Blueprint | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Prompt-Cache, Routing & Structured-Output Interfaces {#interfaces}

Every structured artifact under `**/28-eco-ai-inference/*.{json,yaml}` maps 1:1 to `_shared/schemas/llm-inference-budget.schema.json`.

### Deterministic Prompt-Prefix Layout (`prefix_cache_determinism`)

| Segment Order | Payload Segment | Mutability | Cache Alignment Rule |
|---:|---|---|---|
| `0` | Canonical System Instructions | Immutable per release SHA | Placed first (`static_system_prompt_first: true`); zero request IDs or clocks |
| `1` | Canonical Tool Definitions (sorted keys) | Immutable per tool registry version | Deterministic JSON key ordering; aligned to `kv_block_alignment_tokens = {{KV_BLOCK_ALIGN_TOKENS}}` |
| `2` | Static Few-Shot Exemplars & Domain Policy | Immutable per prompt template | Terminates at explicit provider cache breakpoint marker |
| `3` | Dynamic Per-Request Context, Timestamp & User Turn | Mutable per request | Strictly after breakpoint (`no_dynamic_timestamps_in_prefix: true`); tenant-scoped cache key |

### Multi-Provider Failover & Structured-Output Matrix

| Route Tier | Model ID (`primary_model_id` / `fallback_model_id`) | Failover Trigger | Grammar Timeout (ms) | Capability Parity & Fallback Policy |
|---|---|---|---:|---|
| Primary | `{{PRIMARY_MODEL_ID}}` | HTTP `429`/`503`/`529`, timeout `> {{PRIMARY_TIMEOUT_MS}}` ms, or error rate `> {{ERROR_RATE_PCT}}%` | `{{GRAMMAR_TIMEOUT_MS}}` | Strict JSON Schema / CFG decoding; reject unvalidated payloads |
| Fallback | `{{FALLBACK_MODEL_ID}}` | Primary circuit open or grammar timeout exceeded | `{{FALLBACK_GRAMMAR_TIMEOUT_MS}}` | Verified context window, tool-call parity, and deterministic repair parser |

### Streaming vs Asynchronous Batch SLA Contract (`decode_slo_ttft_tpot`)

| Execution Mode | TTFT p95 (ms) | TPOT p95 (ms) | Concurrency / Window | Idempotency & Cancellation Contract |
|---|---:|---:|---|---|
| Interactive Streaming (SSE) | `{{TTFT_P95_MS}}` | `{{TPOT_P95_MS}}` | `concurrency_target = {{CONCURRENCY_TARGET}}` | Client abort cancels upstream decode within `<= 250` ms; heartbeat every `15` s |
| Async Batch Pipeline | `N/A` (queued) | `N/A` (offline) | Batch SLA `<= {{BATCH_SLA_HOURS}}` h (`<= 24` h) | Deterministic `custom_id` dedup key; per-batch token cap `{{BATCH_MAX_TOKENS}}` |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{ROUTING_CONTRACT_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Failure Modes & Compensating Controls {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Impact & Failure Mode | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF_CACHEBUST}}` | Dynamic timestamp, session UUID, or unsorted tool map injected into prefix collapses hit rate below `{{TARGET_PREFIX_HIT_RATE}}` and multiplies token spend | Enforce static prefix lint in CI + runtime prefix SHA-256 telemetry alert when hit rate drops `> 10%` | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_GRAMMAR}}` | Unbounded recursive JSON Schema stalls FSM compilation beyond `structured_output_grammar_timeout_ms` | Pre-compile and cache grammar artifacts per schema digest; cap union fan-out and fallback to bounded repair | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_BLEED}}` | Shared prefix cache leaks tenant-specific RAG context or causes silent quality drop on fallback provider | Isolate cache namespaces per `tenant_id`; gate fallback model promotion on offline regression eval score `>= {{EVAL_FLOOR}}` | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Audit Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| LLM Inference Budget Gate | `python -B _shared/scripts/validators/check_llm_inference_budget.py {{OUTPUT_SCHEMA_TARGET}} --strict` | {{EXIT_CODE_DOMAIN}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
