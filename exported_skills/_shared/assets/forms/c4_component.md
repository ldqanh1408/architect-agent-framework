# Form Guidance: c4_component

## Class
Page Class: `diagram`

## Purpose
Component C4 diagram showing internal module decomposition.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
C4Component
  title Component diagram for API Service
  Container(api, "API", "FastAPI")
  Component(auth, "Auth Handler", "Security", "Validates JWT")
  Component(repo, "Repository", "SQLAlchemy", "Data access")
  Rel(auth, repo, "Queries user credentials")
```
