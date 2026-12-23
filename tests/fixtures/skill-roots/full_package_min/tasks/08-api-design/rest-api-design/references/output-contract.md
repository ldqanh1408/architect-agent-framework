# Output Contract: `rest-api-design`

## Registry Deliverables

- OpenAPI 3.1 Specification
- API Endpoint Catalog
- Error Code Registry

## Deterministic Paths

- `architecture/02-domains/_shared-contracts/02-apis/{api}/openapi-3-1-specification.md` — page class `api_contract`
- `architecture/02-domains/_shared-contracts/02-apis/api-endpoint-catalog.md` — page class `api_contract`
- `architecture/02-domains/_shared-contracts/02-apis/error-code-registry.md` — page class `api_contract`

## Starting Shape

Each deliverable uses `_shared/assets/output-template-task.md`. A template is a shape, not evidence. Every `{{...}}` placeholder must become sourced content or an explicit unknown before validation.

## Semantic Acceptance

The artifact explains operation contract, error taxonomy, idempotency, compatibility and tests HTTP-only specification, ambiguous errors, breaking drift. It includes rationale, boundaries, failure behavior, explicit unknowns, claim-level provenance, and a reproducible verification oracle.
