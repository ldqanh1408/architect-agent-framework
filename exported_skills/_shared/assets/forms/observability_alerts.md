# Form Guidance: observability_alerts

## Class
Page Class: `mechanism`

## Purpose
OpenTelemetry metrics, trace spans and alerting thresholds.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
telemetry:
  spans:
    - name: handle_request
      attributes: [service.name, tenant.id, http.status_code]
  metrics:
    - name: request_latency_seconds
      type: histogram
      buckets: [0.01, 0.05, 0.25, 1.0, 5.0]
alerts:
  - alert: HighErrorRate
    expr: rate(http_requests_total{status=~"5.."}[5m]) > 0.01
    severity: critical
```
