# Form Guidance: chaos_recovery

## Class
Page Class: `verification`

## Purpose
Failure injection scenarios, blast radius and recovery playbooks.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
chaos_experiment:
  name: kill_primary_database_node
  blast_radius: single_instance
  fault:
    action: stop_container
    target: postgres-primary
  hypothesis:
    replica_promotes_within_seconds: 15
    error_rate_spike_max_percent: 2.0
```
