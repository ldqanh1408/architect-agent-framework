# Form Guidance: event_stream_schema

## Class
Page Class: `data_entity`

## Purpose
Event stream topic schemas, partitioning and serialization.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
stream_name: transactions_stream
partitioning:
  key: account_id
  count: 16
retention:
  period_hours: 168
  cleanup_policy: compact
record_schema:
  key_type: string
  value_type: json
  fields:
    - account_id: string
    - amount: decimal
    - timestamp: int64
```
