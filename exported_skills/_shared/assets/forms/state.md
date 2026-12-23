# Form Guidance: state

## Class
Page Class: `diagram`

## Purpose
State diagram of entity lifecycle states and transitions.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
stateDiagram-v2
  [*] --> Pending
  Pending --> Active: approve
  Active --> Suspended: pause
  Suspended --> Active: resume
  Active --> Closed: terminate
  Closed --> [*]
```
