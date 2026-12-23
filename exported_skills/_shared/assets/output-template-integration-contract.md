---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THIS_PAGES_SCOPE_AND_WHAT_IT_RULES_OUT}}

## Detailed Description

> Third-party integrations, endpoints called, rate limits, and failure boundaries.

## Third-Party Endpoints and Protocols

| Provider | Endpoint / Service | Protocol | Payload Format |
|---|---|---|---|
| {{PROVIDER}} | {{ENDPOINT}} | HTTPS / gRPC / Webhook | JSON / Protobuf |

## Rate Limits and Quotas

| Service | Rate Limit (RPS) | Burst Limit | Daily Quota | Backoff Strategy |
|---|---|---|---|---|
| {{SERVICE}} | {{RPS}} | {{BURST}} | {{QUOTA}} | Exponential backoff with jitter |

## Failure Handling and Fallbacks

| Failure Mode | Detection | Retry Budget | Fallback Action |
|---|---|---|---|
| HTTP 429 | Retry-After header | max 3 retries | Queue for background drain |
| HTTP 5xx | Consecutive failures | max 2 retries | Open circuit breaker, return cached |
| Timeout | Socket timeout (5s) | 1 retry | Return degraded response |

## Authentication and Credential Lifecycle

| Provider | Auth Mechanism | Secret Storage | Rotation Interval |
|---|---|---|---|
| {{PROVIDER}} | OAuth2 / API Key | Secret Manager | 90 days |

## Traceability

| Claim | Classification | Source | Freshness |
|---|---|---|---|
| {{CLAIM}} | observed / provided / derived / decided / assumed / unknown | {{PATH_OR_ID}} | {{HASH_OR_DATE}} |

## Verification

| Gate | Command | Exit | Evidence time |
|---|---|---:|---|
| {{GATE}} | {{ARGV}} | {{EXIT}} | {{TIME}} |

## Open Decisions

{{REQUEST_PAYLOADS_OR_NONE}}
