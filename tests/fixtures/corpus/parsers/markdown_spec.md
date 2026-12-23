# Billing Spec

The billing service SHALL emit ledger entries.

## Schema

```sql
CREATE TABLE ledger_entries (
    entry_id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL
);
```

## API

```yaml
openapi: 3.0.3
info: {title: Billing, version: "1.0"}
paths:
  /entries:
    get:
      summary: list entries
```

```
raw untagged block
```
