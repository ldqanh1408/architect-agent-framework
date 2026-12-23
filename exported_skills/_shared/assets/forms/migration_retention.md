# Form Guidance: migration_retention

## Class
Page Class: `mechanism`

## Purpose
Schema migration evolution, backfills and retention lifecycle.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `sql` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `sql`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```sql
-- V2__add_tenant_isolation.sql
ALTER TABLE records ADD COLUMN tenant_id UUID;
-- Backfill step in batches
UPDATE records SET tenant_id = DEFAULT_TENANT_ID WHERE tenant_id IS NULL;
ALTER TABLE records ALTER COLUMN tenant_id SET NOT NULL;
-- Retention policy
DELETE FROM audit_logs WHERE created_at < NOW() - INTERVAL '365 days';
```
