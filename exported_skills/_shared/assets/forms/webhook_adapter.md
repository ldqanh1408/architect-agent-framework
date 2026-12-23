# Form Guidance: webhook_adapter

## Class
Page Class: `api_contract`

## Purpose
Outbound webhook signature and delivery contract.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
webhook:
  event: resource.created
  method: POST
  headers:
    X-Signature-SHA256: hmac_sha256(payload, secret)
    X-Delivery-ID: uuid_v4
  retry_policy:
    max_retries: 5
    backoff_multipliers: [1, 2, 4, 8, 16]
```
