# Form Guidance: state_machine

## Class
Page Class: `mechanism`

## Purpose
Deterministic finite state machine transitions and guards.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Processing: [has_capacity] start_job
  Processing --> Success: complete_job
  Processing --> Failed: [retries_exhausted] fail_job
  Processing --> Retrying: [retries_available] retry_job
  Retrying --> Processing: tick
  Success --> [*]
  Failed --> [*]
```
