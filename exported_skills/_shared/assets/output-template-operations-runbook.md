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

> Deployment steps, rollback triggers, incident triage, and on-call escalation.

## Deployment Procedure

| Step | Action | Command / Tool | Verification Check |
|---|---|---|---|
| 1 | {{PRE_CHECK}} | {{COMMAND_1}} | {{CHECK_1}} |
| 2 | {{DEPLOY_STEP}} | {{COMMAND_2}} | {{CHECK_2}} |

## Rollback Procedure

| Trigger Condition | Rollback Action | RTO Target | Data Loss Impact |
|---|---|---|---|
| {{TRIGGER}} | {{ACTION}} | {{RTO}} | none / bounded |

## Incident Management and On-Call

| Severity | Response SLA | Escalation Target | Communication Channel |
|---|---|---|---|
| SEV-1 (Critical) | 15m | Lead Architect + SRE | #incident-critical |
| SEV-2 (Major) | 1h | Service On-Call | #service-alerts |

## Health Verification and Diagnostics

| Probe / Check | Endpoint / Metric | Healthy Threshold | Failure Indication |
|---|---|---|---|
| {{PROBE}} | {{ENDPOINT}} | {{THRESHOLD}} | {{FAILURE_SYMPTOM}} |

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
