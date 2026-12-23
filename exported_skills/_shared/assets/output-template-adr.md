---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THE_DECISION_ITS_SCOPE_AND_WHAT_IT_RULES_OUT}}

## Detailed Description

> Which architectural forces competed, what option was chosen, and what trigger reverses it?

## 3. Executable Boilerplate

```markdown
{{MADR_RECORD_OR_TRADEOFF_MATRIX}}
```

## decision-context

{{WHAT_PROMPTED_THE_DECISION_AND_WHAT_IT_WEIGHED}}

## considered-alternatives

| Option | Why it was not taken | Under what evidence it would win |
|---|---|---|
| {{OPTION}} | {{REASON}} | {{REVERSAL_TRIGGER}} |

## chosen-trade-offs

{{WHAT_QUALITY_ATTRIBUTE_WAS_FAVORED_AND_WHAT_COST_WAS_ACCEPTED}}

## reversal-trigger

{{THE_MEASURABLE_THRESHOLD_THAT_INVALIDATES_THIS_DECISION}}

## Contracts and Invariants

State each as a numbered invariant the rest of the system can be checked against,
not as prose. An invariant nobody can test is a preference.

    {{INVARIANT_NAME}} [{{ID}}-1]
      {{WHAT_MUST_HOLD_AND_WHAT_BREAKS_IF_IT_DOES_NOT}}

## Ownership and Handoffs

| Concern | Owner | Handoff payload | Blocked until |
|---|---|---|---|
| {{CONCERN}} | {{OWNER}} | {{TYPED_REQUEST}} | {{CONDITION}} |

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
