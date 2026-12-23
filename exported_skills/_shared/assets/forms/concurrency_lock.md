# Form Guidance: concurrency_lock

## Class
Page Class: `mechanism`

## Purpose
Concurrency control, optimistic locking and lease fencing.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `text` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `text`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```text
LOCK_MECHANISM: DistributedLeaseFencing
LEASE_TTL: 15s
FENCING_TOKEN: monotonic_sequence_id
ACQUISITION:
  lease = acquire_lease(resource_id, owner_id, ttl=15s)
VALIDATION:
  ASSERT lease.token >= last_observed_token
RELEASE:
  release_lease(resource_id, owner_id)
```
