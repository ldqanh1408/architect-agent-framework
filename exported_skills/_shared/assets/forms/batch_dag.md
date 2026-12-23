# Form Guidance: batch_dag

## Class
Page Class: `data_pipeline`

## Purpose
Batch DAG stages, task dependencies and execution schedules.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
dag:
  id: daily_sales_rollup
  schedule: "0 2 * * *"
  tasks:
    - id: extract_transactions
      operator: SQLExtractOperator
    - id: compute_metrics
      operator: SparkJobOperator
      dependencies: [extract_transactions]
    - id: load_analytics
      operator: WarehouseLoadOperator
      dependencies: [compute_metrics]
```
