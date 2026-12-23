# Pipeline Design

The nightly_orders DAG SHALL run at 02:00 UTC and complete SLA checks before 05:00 UTC.
Backfill runs MUST partition writes by execution date so re-running a partition is idempotent.
Data quality assertions SHALL reject null order_id values before loading into fact_orders.
