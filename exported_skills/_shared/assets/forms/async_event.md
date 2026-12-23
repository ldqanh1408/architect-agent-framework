# Form Guidance: async_event

## Class
Page Class: `api_contract`

## Purpose
AsyncAPI specification and message payload schemas.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
asyncapi: 3.0.0
info:
  title: Domain Events API
  version: 1.0.0
channels:
  userSignedUp:
    address: users.signed_up
    messages:
      userEvent:
        payload:
          type: object
          properties:
            userId:
              type: string
```
