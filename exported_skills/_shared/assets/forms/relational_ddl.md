# Form Guidance: relational_ddl

## Class
Page Class: `data_entity`

## Purpose
Relational SQL DDL schema with keys, indexes and isolation.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `sql` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `sql`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```sql
CREATE TABLE accounts (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL,
    account_number VARCHAR(64) NOT NULL UNIQUE,
    balance NUMERIC(18, 4) NOT NULL DEFAULT 0.0000,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
);
CREATE INDEX idx_accounts_tenant ON accounts(tenant_id);
```
