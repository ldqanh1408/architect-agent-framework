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

> Pipeline stages, schedules, lineage, backfills, and data quality gates.

## 3. Executable Boilerplate

```yaml
{{PIPELINE_DAG_OR_STREAMING_SPECIFICATION}}
```

## Pipeline Stages and Schedules

| Stage ID | Name | Trigger / Schedule | Input Dataset | Output Dataset |
|---|---|---|---|---|
| {{STAGE_ID}} | {{STAGE_NAME}} | {{TRIGGER}} | {{INPUT}} | {{OUTPUT}} |

## Data Lineage and Backfill

| Dataset | Upstream Source | Transformation | Partitioning Key | Backfill Strategy |
|---|---|---|---|---|
| {{DATASET}} | {{UPSTREAM}} | {{TRANSFORM}} | {{PARTITION_KEY}} | {{BACKFILL}} |

## Data Quality Gates

| Gate ID | Dataset | Assertion / Check | Action on Failure |
|---|---|---|---|
| {{GATE_ID}} | {{DATASET}} | {{CHECK_RULE}} | fail / warn / quarantine |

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
