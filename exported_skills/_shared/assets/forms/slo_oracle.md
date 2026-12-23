# Form Guidance: slo_oracle

## Class
Page Class: `verification`

## Purpose
Quantified SLO/SLI latency, throughput and availability budgets.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
slos:
  - name: api_latency_p99
    sli: histogram_quantile(0.99, rate(http_duration_bucket[5m]))
    target: "< 200ms"
    budget_window: 30d
  - name: availability
    sli: sum(rate(http_requests_total{status!~"5.."}[5m])) / sum(rate(http_requests_total[5m]))
    target: ">= 99.95%"
```
