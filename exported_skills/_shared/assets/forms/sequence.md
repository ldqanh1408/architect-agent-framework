# Form Guidance: sequence

## Class
Page Class: `diagram`

## Purpose
Sequence diagram of runtime component interactions.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
sequenceDiagram
  autonumber
  Client->>API: POST /resource
  API->>DB: INSERT INTO resource
  DB-->>API: 201 Created
  API-->>Client: 201 Created (JSON)
```
