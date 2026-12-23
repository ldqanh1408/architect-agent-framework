# Form Guidance: resilience_rollback

## Class
Page Class: `mechanism`

## Purpose
Circuit breaker, retry budgets and compensating rollbacks.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `text` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `text`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```text
PATTERN: CircuitBreakerWithCompensatingSaga
CIRCUIT_CONFIG:
  failure_threshold: 5
  recovery_timeout: 30s
  half_open_probes: 3
COMPENSATING_ACTIONS:
  step_3_failed -> undo_step_2() -> undo_step_1()
```
