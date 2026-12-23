# Form Guidance: streaming

## Class
Page Class: `data_pipeline`

## Purpose
Continuous streaming pipeline topology, watermarks and windows.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
streaming_topology:
  source: kafka_clickstream
  watermark:
    field: event_time
    max_delay_seconds: 10
  window:
    type: tumbling
    duration: 60s
  sink: realtime_dashboard_redis
```
