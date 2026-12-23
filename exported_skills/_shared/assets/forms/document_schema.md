# Form Guidance: document_schema

## Class
Page Class: `data_entity`

## Purpose
Document store collection schema, validation and indexes.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `json` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `json`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```json
{
  "$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "tenantId", "name"],
    "properties": {
      "_id": {"bsonType": "objectId"},
      "tenantId": {"bsonType": "string"},
      "name": {"bsonType": "string"}
    }
  },
  "indexes": [
    {"key": {"tenantId": 1}, "name": "tenant_idx"}
  ]
}
```
