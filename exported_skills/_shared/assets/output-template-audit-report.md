---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THE_AUDIT_SCOPE_VERDICT_AND_CRITICAL_FINDINGS}}

## Detailed Description

> Which architectural invariants were audited, what non-conformities were found, and how are they remediated?

## audit-scorecard

| Invariant / Seam | Verdict | Evidence | Severity | Owner |
|---|---|---|---|---|
| {{INVARIANT}} | pass / fail / blocked | {{EVIDENCE}} | {{SEVERITY}} | {{OWNER}} |

## non-conformities

{{CODED_FINDINGS_AND_THE_CLAUSE_EACH_VIOLATED}}

## evidence-trace

{{VERBATIM_QUOTES_AND_DIGESTS_PROVING_EACH_VERDICT}}

## remediation-plan

{{ORDERED_FIX_ACTIONS_AND_REVERIFICATION_GATES}}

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
