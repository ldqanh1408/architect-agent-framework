# Task Rules: `rest-api-design`

## Focus

Stable api semantics and evolution.

## Required Mechanisms

- **Operation Contract:** document inputs, algorithm, outputs, owner, failure handling, and verification.
- **Error Taxonomy:** document inputs, algorithm, outputs, owner, failure handling, and verification.
- **Idempotency:** document inputs, algorithm, outputs, owner, failure handling, and verification.
- **Compatibility:** document inputs, algorithm, outputs, owner, failure handling, and verification.

## Adversarial Cases

- Reject or route **HTTP-only specification**; assert the expected diagnostic and forbidden output behavior.
- Reject or route **ambiguous errors**; assert the expected diagnostic and forbidden output behavior.
- Reject or route **breaking drift**; assert the expected diagnostic and forbidden output behavior.

## Evidence

- Preserve schema with path/ID, freshness, and reproducible check.
- Preserve contract test with path/ID, freshness, and reproducible check.
- Preserve compatibility diff with path/ID, freshness, and reproducible check.
