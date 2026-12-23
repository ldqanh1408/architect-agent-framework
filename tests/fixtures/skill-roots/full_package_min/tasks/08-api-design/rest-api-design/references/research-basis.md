# REST and HTTP API Contract Design — Open-Source Research Basis

Repositories inspected while designing this skill, the concepts adapted from each, and the ones deliberately rejected. Moved verbatim out of `SKILL.md` so it loads on demand rather than on every trigger.

These sources are references, not runtime authorities. Project evidence and `skill-contract.yml` remain authoritative for an execution.

## Sources Inspected

- `majiayu000/claude-skill-registry@ef926663574f5f7a0c19b0429b2540373279ed45`, `skills/api/api-design-principles/SKILL.md`: resource/method/status/version/pagination/error vocabulary. CRUD mappings, plural nouns, fixed pagination/status/version/auth defaults and implementation examples were rejected.
- Same revision, `skills/api/rest-api-design/SKILL.md`: compact REST convention boundary. Noun/plural/nesting rules, PATCH-idempotent claim, envelopes, `/v1`, pagination-for-all and fixed status mappings were rejected.
- Same revision, `skills/api/http-api/SKILL.md`: provider-specific raw HTTP integration anti-boundary. CloudBase endpoints, credentials, regions, table REST and implementation instructions were rejected.
- Same revision, `skills/api/openapi-foundations/SKILL.md`: OpenAPI artifact/governance anti-boundary. Mandatory naming, camelCase, parameter reuse, identifier priority, tags and vendor normalization were rejected.
- Local `domains/03_application_architecture/api-architect/SKILL.md`: canonical owner for consumer boundary, operation/resource semantics and interaction-style selection.


These sources are boundary evidence, not authority for resources, methods, targets, fields, media, statuses, headers, caching, clients or implementation.
