---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THE_CHANGE_REQUEST_SCOPE_AND_BLAST_RADIUS}}

## Detailed Description

> What contract changes, who is affected, and how does the system roll back safely?

## change-impact-blast-radius

{{AFFECTED_MODULES_CONSUMERS_AND_UPSTREAM_SEAMS}}

## affected-contracts

| Contract ID | Change Type | Compatibility Impact | Consumer Migration |
|---|---|---|---|
| {{CONTRACT_ID}} | additive / breaking / deprecation | {{IMPACT}} | {{MIGRATION_RULE}} |

## migration-and-rollback

{{STEP_BY_STEP_CUTOVER_AND_COMPENSATING_ROLLBACK_PROCEDURE}}

## Traceability

| Claim | Classification | Source | Freshness |
|---|---|---|---|
| {{CLAIM}} | observed / provided / derived / decided / assumed / unknown | {{PATH_OR_ID}} | {{HASH_OR_DATE}} |

## Verification

| Gate | Command | Exit | Evidence time |
|---|---|---:|---|
| {{GATE}} | `{{ARGV}}` | {{EXIT}} | {{TIME}} |

## Open Decisions

{{REQUEST_PAYLOADS_OR_NONE}}
