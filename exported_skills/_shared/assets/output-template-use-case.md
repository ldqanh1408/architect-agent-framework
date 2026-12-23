---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THIS_USE_CASES_GOAL_ACTORS_AND_BOUNDARY}}

## Detailed Description

> Who initiates the interaction, what preconditions must hold, and how do primary and alternate flows complete?

## actors-and-preconditions

{{INITIATING_ACTORS_SYSTEM_BOUNDARY_AND_REQUIRED_PRECONDITIONS}}

## primary-flow

{{ORDERED_INTERACTION_STEPS_AND_STATE_TRANSITIONS}}

## alternate-and-exception-flows

{{BRANCHING_GUARDS_FAILURE_CONDITIONS_AND_COMPENSATING_RECOVERY}}

## postconditions

{{OBSERVABLE_STATE_CHANGES_AND_EMITTED_EVENTS}}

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
