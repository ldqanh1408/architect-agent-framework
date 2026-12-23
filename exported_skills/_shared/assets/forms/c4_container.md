# Form Guidance: c4_container

## Class
Page Class: `diagram`

## Purpose
Container C4 diagram showing services, datastores and APIs.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
C4Container
  title Container diagram for System
  Person(user, "User", "A user")
  Container(api, "API Service", "Python/FastAPI", "Handles HTTP requests")
  ContainerDb(db, "Database", "PostgreSQL", "Stores entity records")
  Rel(user, api, "Uses", "HTTPS")
  Rel(api, db, "Reads/Writes", "SQL")
```
