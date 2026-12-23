---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THE_DELIVERY_PLAN_HORIZONS_AND_CRITICAL_PATH}}

## Detailed Description

> In what order are work packages delivered, what gates each milestone, and where is the critical path?

## delivery-milestones

| Milestone | Scope | Entry Criteria | Exit Gate | Owner |
|---|---|---|---|---|
| {{MILESTONE}} | {{SCOPE}} | {{ENTRY_CRITERIA}} | {{EXIT_GATE}} | {{OWNER}} |

## dependency-critical-path

{{ORDERED_DEPENDENCY_EDGES_AND_BLOCKING_SEAMS}}

## work-breakdown

{{EXECUTABLE_WORK_PACKAGES_AND_VERIFICATION_PROBES}}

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
