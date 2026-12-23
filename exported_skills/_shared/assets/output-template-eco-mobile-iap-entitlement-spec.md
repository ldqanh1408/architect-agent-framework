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
# {{IAP_ENTITLEMENT_SPEC_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{CROSS_STORE_IAP_ENTITLEMENT_SCOPE}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This cross-store mobile in-app purchase (IAP) entitlement ledger specification aligns with RFC 7515 (JSON Web Signature), RFC 5280 (X.509 certificate path validation), ISO/IEC 27001:2022, Apple StoreKit 2 / App Store Server Notifications V2, and Google Play Billing v8/v9 RTDN technical protocols. Regional alternative-billing, cooling-off, or tax statutes are never hardcoded here; jurisdictional rules bind solely at runtime via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Entitlement Spec ID | `{{ENTITLEMENT_SPEC_ID}}` | {{PROVENANCE_CLASS}} |
| Supported Store Channels | `{{STORE_CHANNELS}}` (`apple_app_store` / `google_play` / `web_billing`) | {{PROVENANCE_CLASS}} |
| Platform Mode | `{{TARGET_PLATFORM}}` (`ios` / `android` / `cross-platform`) | {{PROVENANCE_CLASS}} |
| Owner Fitness Prefix | `{{OWNER_FIT_PREFIX}}` (`IOSK-FIT-*` / `GPLY-FIT-*`) | observed |
| Authoritative Schema | `_shared/schemas/mobile-store-manifest.schema.json` | observed |
| Entitlement Ledger Store Ref | `{{LEDGER_STORE_REF}}` | {{PROVENANCE_CLASS}} |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## StoreKit 2 JWS, Play RTDN & Ledger Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `FIN-*` and `MOB-*`, or `FIN-*` and `OPS-*`).

| Decision ID | Policy / Invariant Rule | Quantitative Bound / Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | Verify Apple StoreKit 2 `signedTransactionInfo` and App Store Server Notifications V2 `signedPayload` JWS `x5c` chains server-side against Apple Root CA (never legacy `verifyReceipt`) | `server_side_jws_verified: true`; `original_tx_id_dedup_enforced: true`; `revocation_webhook_enabled: true` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_RTDN}}` | Process Google Play Billing v8/v9 Cloud Pub/Sub RTDN events idempotently via `UNIQUE(purchase_token)` and reconcile authoritative subscription state server-side before acknowledgement | `acknowledge_within_hours <= {{ACK_WITHIN_HOURS}}` h (`1..72` h); `purchase_token_unique_index: true`; `server_state_reconciliation: true` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_FINISH}}` | Invoke client `Transaction.finish()` (iOS) and server `acknowledge()` / `consume()` (Android) strictly after durable ledger commit | `0` client-trusted entitlement grants; `client_bypass_allowed: false` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_REVOKE}}` | Transition entitlements fail-closed on refund, chargeback, revocation, or grace-period expiry with append-only audit journal | Revocation propagation latency `<= {{REVOCATION_SLA_SEC}}` s; `0` silent negative-balance drift | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded IAP Spec | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## StoreKit 2, Play RTDN & Entitlement Ledger Interfaces {#interfaces}

Every structured artifact under `**/29-eco-mobile-apps/*.{json,yaml}` maps 1:1 to `_shared/schemas/mobile-store-manifest.schema.json`.

### Apple StoreKit 2 JWS Ledger Contract (`jws_entitlement_ledger`)

| Contract Attribute | Schema Field | Deterministic Rule / Invariant | Verification Evidence Ref |
|---|---|---|---|
| StoreKit API Version | `storekit_api_version` | `{{STOREKIT_API_VERSION}}` (StoreKit 2 JWS only; legacy receipt endpoint disabled) | `{{JWS_VERIFIER_REF}}` |
| JWS Chain Verification | `server_side_jws_verified` | Validate `RFC 7515` JWS `x5c` chain to pinned Apple Root CA + OCSP/CRL check (`true`) | `{{JWS_TEST_VECTOR_REF}}` |
| Transaction Deduplication | `original_tx_id_dedup_enforced` | `UNIQUE(original_transaction_id, transaction_id)` + `appAccountToken` ownership check (`true`) | `{{LEDGER_INDEX_DDL_REF}}` |
| Revocation & Renewal Webhooks | `revocation_webhook_enabled` | App Store Server Notifications V2 `DID_RENEW`, `GRACE_PERIOD_EXPIRED`, `REFUND`, `REVOKE` (`true`) | `{{ASSN_V2_HANDLER_REF}}` |

### Google Play Billing RTDN & Reconciliation Contract (`play_billing_rtdn_idempotency`)

| Contract Attribute | Schema Field | Deterministic Rule / Invariant | Verification Evidence Ref |
|---|---|---|---|
| Acknowledge SLA | `acknowledge_within_hours` | Acknowledge/consume within `{{ACK_WITHIN_HOURS}}` h (`1..72` h; prevents 72h auto-refund) | `{{PLAY_ACK_MONITOR_REF}}` |
| Purchase Token Idempotency | `purchase_token_unique_index` | `UNIQUE(purchase_token)` + `orderId` idempotency table (`true`) | `{{LEDGER_INDEX_DDL_REF}}` |
| Server State Reconciliation | `server_state_reconciliation` | Fetch authoritative state via `purchases.subscriptionsv2.get` on RTDN or missed-webhook sweep (`true`) | `{{PLAY_RECON_JOB_REF}}` |
| Account Binding | `obfuscatedExternalAccountId` | Bind purchase token to canonical `user_id` before granting cross-device entitlement | `{{ACCOUNT_BINDING_REF}}` |

### Cross-Store Unified Entitlement State Machine

| Entitlement State | Trigger Events (StoreKit 2 / Play RTDN) | Access Grant | Cross-Store Conflict & Precedence Rule |
|---|---|---|---|
| `ACTIVE` | `SUBSCRIBED` / `DID_RENEW` / `SUBSCRIPTION_PURCHASED` / `SUBSCRIPTION_RENEWED` | Enabled until `expires_at_utc` | Highest active tier across stores wins; record immutable provenance per `store_source` |
| `GRACE_PERIOD` | `DID_FAIL_TO_RENEW` (in grace) / `SUBSCRIPTION_IN_GRACE_PERIOD` | Enabled until `grace_expires_at_utc` | Emit billing-retry prompt without revoking access prematurely |
| `ON_HOLD` / `PAUSED` | `SUBSCRIPTION_ON_HOLD` / `SUBSCRIPTION_PAUSED` | Suspended (`entitled: false`) | Retain subscription linkage for automatic resume on payment recovery |
| `REVOKED` / `EXPIRED` | `REFUND` / `REVOKE` / `EXPIRED` / `SUBSCRIPTION_REVOKED` / `SUBSCRIPTION_EXPIRED` | Revoked fail-closed (`entitled: false`) | Append reversal entry to ledger; re-evaluate remaining active store subscriptions |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{IAP_LEDGER_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Failure Modes & Compensating Controls {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Impact & Failure Mode | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF_UNACK}}` | Unacknowledged Google Play purchase triggers automatic store refund after `72` h while user retains entitlement | Run dead-letter retry + scheduled unacknowledged-purchase reconciliation sweep every `15` min (`acknowledge_within_hours <= 24`) | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_DUPEGRANT}}` | Cross-account "Restore Purchases" replays `originalTransactionId` or `purchaseToken` onto a second user account | Enforce `UNIQUE(original_transaction_id)` and `UNIQUE(purchase_token)` with deterministic transfer/conflict policy | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_MISSEDHOOK}}` | Dropped Pub/Sub RTDN or ASSN V2 notification leaves refunded/revoked user permanently entitled | Run periodic server-side delta reconciliation against StoreKit Server API and `purchases.subscriptionsv2.get` | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Audit Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Mobile Store Compliance Gate | `python -B _shared/scripts/validators/check_mobile_store_compliance.py {{OUTPUT_SCHEMA_TARGET}} --strict` | {{EXIT_CODE_DOMAIN}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
