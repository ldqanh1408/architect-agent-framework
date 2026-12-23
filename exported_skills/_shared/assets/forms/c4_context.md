# Form Guidance: c4_context

## Class
Page Class: `diagram`

## Purpose
System context C4 diagram showing actors and boundary.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
C4Context
  title System Context diagram for System
  Person(user, "User", "A user of the system")
  System(system, "System", "Provides core services")
  Rel(user, system, "Uses")
```
