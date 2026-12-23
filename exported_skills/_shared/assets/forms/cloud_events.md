# Form Guidance: cloud_events

## Class
Page Class: `event_message`

## Purpose
CloudEvents JSON envelope specification and attributes.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `json` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `json`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```json
{
  "specversion": "1.0",
  "type": "com.system.entity.created.v1",
  "source": "/services/entity-service",
  "id": "A234-1234-1234",
  "time": "2026-11-22T12:00:00Z",
  "datacontenttype": "application/json",
  "data": {
    "entityId": "ENT-001",
    "status": "created"
  }
}
```
