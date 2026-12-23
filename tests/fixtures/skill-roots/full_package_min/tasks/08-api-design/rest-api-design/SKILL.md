---
name: rest-api-design
description: "Design RESTful HTTP endpoints and OpenAPI specs. Use when owner-approved API resources, operations, representations and concurrency/cache requirements must be mapped into a stable HTTP contract: method and target, headers, media types, statuses, conditional requests, links and OpenAPI representation. Produces traceable protocol semantics and typed gaps without discovering domain resources, forcing CRUD, inventing fields/statuses/headers, or absorbing auth/error/pagination/idempotency/versioning policy. Do not use for generic API architecture, GraphQL/gRPC, domain/resource discovery, OpenAPI documentation alone, gateway design, database schemas, implementation or framework setup."
license: MIT
compatibility: "Agent Skills clients; filesystem read/write access; accepted API/domain operation, representation, HTTP capability and adjacent-contract evidence when supplied"
allowed-tools: "read_file search_files write_file terminal"
version: 2.1.0
author: Architect Agent Framework
metadata:
  hermes:
    tags: [architecture-task, api-design, rest, http-contract, openapi, compatibility]
---

# REST and HTTP API Contract Design

## Overview

`rest-api-design` maps accepted consumer operations and resource/representation semantics into a precise HTTP-facing contract. It defines request targets, methods, headers, representations, statuses, conditional/cache behavior, links and an OpenAPI rendering without treating HTTP conventions as domain authority.

It does not discover business resources or implement handlers. A route, controller, valid OpenAPI document, successful request or conventional status code alone does not prove semantic ownership, HTTP correctness, compatibility or client outcome.

## Fast Path

Take this route first. Leave it the moment a step cannot be answered from supplied authority.

1. **Check REST fits the interaction.** Resource-shaped state suits it; a workflow with many verbs may not. Route to `graphql-api-design` or `grpc-api-design` where those fit better rather than bending nouns.
2. **Model resources from the consumer's domain, not from your tables.** Names a caller recognises. Endpoints mirroring internal schema make every refactor a public break.
3. **Use the method semantics you are claiming.** Safe, idempotent, cacheable. A GET with side effects will be replayed by a proxy, a prefetcher, or a retry.
4. **Define the representation, its content type and its evolution rule.** Which fields, which are optional, and that unknown fields must be ignored. This is what lets you add anything later.
5. **Specify status codes per operation, including the unhappy ones.** Created, conflict, unprocessable, gone. Endpoints documenting only 200 leave every client to guess.
6. **Write the specification under the owned root**, classify every claim, and run postflight.

Leave the fast path for `## Workflow` when operations are long-running, when bulk changes must be transactional, when hypermedia is required, or when the same resource is exposed to consumers with different permissions.

## Worked Example

**Intake.** "Our API has /getCustomerList, /updateCustomerRecord and /doCancel. A crawler hit /doCancel?id=... and cancelled 60 subscriptions."

**What this skill produces** (excerpt from `openapi-3-1-specification.md`):

```markdown
## Resource Model

Resources, not procedures [RP-1]
  /getCustomerList     -> GET  /customers
  /updateCustomerRecord-> PATCH /customers/{id}
  /doCancel            -> POST /subscriptions/{id}/cancellation
  The last is a POST because it creates a cancellation and is not idempotent
  by nature; it is not a GET under any naming.

Method semantics [MS-1]
  | method | safe | idempotent | used for                        |
  |--------|------|------------|---------------------------------|
  | GET    | yes  | yes        | reads only, no state change     |
  | POST   | no   | no*        | create, non-idempotent actions  |
  | PATCH  | no   | no         | partial update                  |
  | DELETE | no   | yes        | remove                          |
  *POST on /cancellation carries Idempotency-Key per `idempotency-design`.
  The 60 cancellations are a GET that changed state: crawlers, link
  prefetchers and retry middleware all treat GET as free to repeat.

Representation and evolution [RE-1]
  Content-Type: application/json
  clients MUST ignore unknown fields; servers MUST NOT remove or rename within
  a major version (see `api-versioning-design`)

Status codes per operation [SC-1]
  POST /subscriptions/{id}/cancellation
    201 cancellation created
    409 already cancelled
    422 outside the cancellation window
    404 subscription not visible to this caller
  Documenting only 200 is why clients currently treat every non-200 alike.
```

**What it does not produce.** The service implementation, the subscription rules, the client migrations, or the gateway configuration. Those are handoffs to the API owners and the subscription domain.

## When to Use

Use when an accepted synchronous API boundary needs protocol-specific HTTP/REST mapping for known consumers and adjacent auth, error, pagination, idempotency and evolution contracts.

Do not use for API/domain discovery, protocol selection, GraphQL/gRPC, gateway topology, database modeling, implementation or documentation-only work. REST vocabulary alone is insufficient routing evidence.

## Ownership and Write Boundary

This task writes only `<output_root>/architecture/02-domains/_shared-contracts/02-apis/{api}/openapi-3-1-specification.md`, `<output_root>/architecture/02-domains/_shared-contracts/02-apis/api-endpoint-catalog.md` and `<output_root>/architecture/02-domains/_shared-contracts/02-apis/error-code-registry.md`. Domain models, API architecture, schemas, policies, code, routes, gateways, databases and deployments remain read-only.

This task owns HTTP contract scope; resource/operation-to-method/target mapping; request/response representation and header semantics; status and redirect mapping references; safety, idempotence, conditional and cache semantics; links; OpenAPI rendering; compatibility, traceability, contradictions, freshness and typed handoffs.

Domain/product owners define capabilities, identities, invariants and effects. API architecture defines consumer operations and representations. Auth, error, filtering, pagination, idempotency and versioning leaves own their policies. Security/privacy owns disclosure. Cache/concurrency owners define validators and preconditions. Runtime owners implement; testing verifies.

## Required Distinctions

- **Domain capability/operation** is owner-approved behavior; **HTTP operation** maps it to method, target, headers and representations.
- **Resource** is a stable API concept with identity/state/relationships; a noun, table, class or aggregate is not automatically a REST resource.

- **Representation** is a media-type-specific view of resource or outcome; it is not the domain entity, persistence row, DTO class or response envelope automatically.
- **Collection resource**, **member resource**, **subresource** and **operation/action resource** require supplied semantics; path nesting does not prove ownership or lifecycle.
- **Path segment**, **path parameter**, **query parameter**, **header**, **cookie** and **body field** have different routing/cache/visibility semantics.
- **GET/HEAD** are safe by HTTP intent; safety is not proven by framework routing and may still permit incidental effects that do not alter requested semantics.
- **PUT/DELETE and safe methods** are idempotent by intended effect; **POST/PATCH** are not universally non-idempotent/idempotent. Exact operation effects govern.
- **Method semantics** do not equal CRUD mechanically. Commands, calculations, searches and long-running operations need honest mapping or a different interaction style.
- **POST create**, **POST process**, **PUT replace**, **PATCH apply changes** and **DELETE remove association/resource** have distinct preconditions/effects.
- **PATCH document/media type** defines partial-change semantics; JSON Merge Patch, JSON Patch and custom patch are not interchangeable defaults.
- **Request content type** describes payload representation; **Accept** negotiates response representation; absence, unsupported type and unacceptable representation differ.
- **Content negotiation** selects a representation; API contract version negotiation is related but separately owned.
- **Status code** communicates protocol outcome; stable business/error meaning belongs to the operation/error contract. A standard list cannot invent mappings.
- **200/201/202/204** differ in representation, creation, accepted-not-complete and no-content semantics; command success does not choose one by convention.
- **Location** can identify a created or redirect target under exact semantics; it does not prove creation completion or authorization.
- **202 Accepted** means accepted for processing, not durable enqueue, eventual success, idempotency or an operation-resource contract.
- **Redirect** changes client navigation/retry/cache behavior; 301/302/303/307/308 semantics and method preservation must not be guessed.
- **Conditional request** evaluates validators/preconditions such as `If-Match` or `If-None-Match`; it is not generic optimistic locking without exact representation/version authority.
- **ETag/entity tag** is an opaque validator for a selected representation; it is not automatically a database version, checksum or resource revision.

- **Precondition failure**, **conflict** and **business rejection** are distinct; 409/412/428 mappings require owner-approved semantics.
- **Cacheability** follows method/status/header and representation policy; GET is not automatically safe to cache and authorization does not automatically forbid caching.
- **Freshness**, **validation**, **invalidation**, **private/shared cache** and **no-store/no-cache** remain distinct. This leaf consumes cache policy rather than inventing it.
- **Link relation** has versioned semantics; URL presence, nested paths or a `links` object does not create hypermedia controls.

- **Bulk/batch** distinguishes request atomicity, item outcomes, ordering, limits and replay; an array payload does not define these.
- **Long-running operation** separates request acceptance, operation identity/state, cancellation and final result; 202 alone is insufficient.
- **OpenAPI document** represents contract syntax/metadata; validation, generation or diffing does not prove domain authority, runtime conformance or semantic compatibility.
- **OpenAPI version**, **API contract version**, **schema version**, **implementation build** and **deployment release** are separate identities.

- **Compatibility** includes methods, targets, headers, representations, statuses, defaults, ordering, side effects, cache/conditional behavior and clients—not schema shape alone.
- **Completion** means the HTTP contract is traceable and internally consistent—not implemented, deployed, adopted or successful.

## HTTP Contract Evidence Tuple

Bind claims to stable run/API/version/consumer/operation/capability/resource/target/method/representation/media/header/status/link/precondition/cache/error/source IDs; exact domain/API/auth/error/filter/page/idempotency/version/policy/client revisions; inputs, effects, safety/idempotence, method/target, content negotiation, status/outcome, validators/preconditions, cache behavior and compatibility; environment, provenance, applicability, freshness, uncertainty and invalidation trigger.

Keep proposed, accepted, documented, OpenAPI-valid, implemented, routed, deployed, requested, returned, received, interpreted, observed, deprecated, stale and retired states separate.

## Required Intake

Require use/consumer/owner; exact API/version and accepted operations/resources/representations; identity and relationship semantics; inputs, outcomes, effects and concurrency; media/profile constraints; adjacent auth/error/filter/page/idempotency/version contracts; conditional/cache requirements; links/discovery; bulk/async behavior; security/privacy/disclosure; current clients/contracts/runtime evidence; compatibility/deprecation; comparators and stop/freshness criteria.

Block rather than infer resources, names, pluralization, paths, nesting, methods, fields, bodies, media types, statuses, headers, links, safety/idempotence, validators, preconditions, cache policy, errors, auth, pagination, versioning, bulk/async behavior or implementation.

## Blocking Conditions

Block when API/domain/operation authority is absent; tables/classes/nouns create resources; CRUD generates methods; paths expose service/database topology; resource identity or representation meaning is ambiguous; method safety/idempotence conflicts with effects; PATCH semantics are undefined; status comes from a generic list; 202 is called completion/durability; errors/auth/page/idempotency/version policy is duplicated or missing; content negotiation/default representation is unresolved; validators map to internal versions without authority; precondition/conflict semantics collapse; cache directives lack data/security owner; links have no relation semantics; bulk atomicity or async lifecycle is unclear; OpenAPI is generated from controllers as normative authority; compatibility omits behavior; or completion relies on route/controller existence, OpenAPI validation, generated SDK, integration test, successful request or status code alone.

Return stable IDs, blocked operations/mappings, missing authority/evidence, safe partial contract, owner and exact resume condition.

## Minimum-Sufficient Design

Map only accepted operations with the least protocol surface needed by evidenced consumers. Preserve specialist seams. Do not default to plural kebab-case nouns, nested URLs, CRUD, GET/POST/PUT/PATCH/DELETE coverage, JSON, envelopes, `/api` or `/v1`, OpenAPI 3.1, Problem Details, JWT/API keys, 200/201/202/204/400/401/403/404/409/422/500, ETags, cache headers, HATEOAS, bulk endpoints or long-running operation resources.

## Workflow

1. **Frame the HTTP contract.** Record API/version, consumers, accepted operations/resources, owner, current/target, success, non-goals and write boundary. Done when protocol mapping—not API/domain discovery—is required.
2. **Resolve authorities.** Identify product/domain, API, representation/schema, auth/security, error, filtering/pagination, idempotency/concurrency, cache/version, client and runtime owners. Done when this task cannot invent semantics.
3. **Freeze sources.** Inventory exact domain/API/schema/policy/client/current HTTP/OpenAPI/runtime revisions. Done when every mapping is reproducible and time-bound.
4. **Define concepts.** Establish capability, operation, resource, identity, URI/target, representation, method, status, validator, cache and OpenAPI meanings. Done when convention cannot transfer authority.
5. **Bound consumers/operations.** Map accepted consumer jobs, capabilities, inputs, effects, outcomes and exclusions. Done when no endpoint exists only because code/table exists.
6. **Map resource candidates.** Consume owner-approved identities/lifecycles/relationships and test resource versus operation mapping. Done when nouns cannot self-author resources.
7. **Define target identities.** Specify canonical request targets, parameters, aliases and relationship paths from semantics. Done when URL hierarchy cannot leak internal topology.
8. **Map methods from effects.** Evaluate safety, idempotence, creation/replacement/partial-change/removal/command semantics. Done when CRUD tables cannot choose verbs.
9. **Define request parameters.** Map path/query/header/body locations, absence/default/null/duplicate and encoding only from accepted contracts. Done when framework signatures cannot define public inputs.
10. **Define representations.** Map media types, schema/field meaning, content negotiation and projection/profile references. Done when JSON/envelopes cannot default.
11. **Define success outcomes.** Map each operation outcome to status, representation and headers under exact preconditions. Done when common status lists cannot decide.
12. **Integrate error contracts.** Reference stable error reasons/codes/status/disclosure/client actions without redesigning taxonomy. Done when raw exceptions cannot become HTTP policy.
13. **Integrate auth contracts.** Reference credential presentation, principal/policy enforcement and challenge/concealment seams. Done when security schemes cannot invent IAM.
14. **Integrate collection seams.** Reference filtering, sorting, pagination, projection and count contracts. Done when list conventions cannot drift.
15. **Integrate idempotency/retry.** Record method-level intent and operation-specific duplicate/uncertain-outcome references. Done when HTTP idempotence cannot substitute for deduplication.
16. **Define conditional/concurrency semantics.** Map validators, preconditions, lost-update behavior and conflict references from authority. Done when ETag cannot equal row version by default.
17. **Define cache semantics.** Map allowed stores, freshness/validation, vary dimensions and sensitive/private behavior from cache/security owners. Done when GET cannot imply cacheability.
18. **Define links/discovery.** Specify only owner-approved link relations, target templates and lifecycle. Done when links objects cannot create hypermedia semantics.
19. **Define bulk/async seams.** Map item atomicity/results or operation-resource acceptance/state/cancellation where accepted. Done when arrays/202 cannot hide lifecycle decisions.
20. **Render OpenAPI.** Represent admitted targets, operations, parameters, schemas, responses, headers, security references and examples with exact artifact identity. Done when OpenAPI remains a rendering, not authority.
21. **Map compatibility/evolution.** Trace target/method/header/media/status/default/cache/side-effect changes and client behavior. Done when structural diff cannot prove compatibility.
22. **Map conformance evidence.** Define provider/consumer tests, examples and runtime observations bound to exact revisions. Done when schema validation cannot prove behavior.
23. **Adversarially verify.** Test nouns-as-resources, CRUD-as-REST, PATCH-as-idempotent, GET-as-cacheable, ETag-as-version, 202-as-success, OpenAPI-as-runtime and HATEOAS-as-maturity. Done when each yields evidence, correction, gap or blocker.
24. **Issue typed handoffs and publish.** Route missing API/domain, auth/error/collection/idempotency/version/cache, client/runtime/test work; record contract, uncertainty, digest and provenance. Done when consumers cannot read it as implementation approval.
25. **Close or resume safely.** Validate artifacts, coverage, blockers and invalidation triggers. Done when completion means HTTP contract passed—not implementation or outcome.

## Typed Outputs and Handoffs

- `rest_api_scope`: run/API/version/consumer/operation/resource IDs, authorities, bounds, sources and stop criteria.
- `rest_resource_operation_record`: capability/resource/identity/target/method/effects/safety/idempotence and owner revisions.
- `rest_representation_record`: media/profile/schema/field/content-negotiation and compatibility semantics.
- `rest_outcome_record`: preconditions, success/status/headers/representation and referenced error behavior.
- `rest_conditional_cache_record`: validator/precondition/cache/Vary/privacy semantics and authority.
- `rest_openapi_record`: exact artifact/version/digest, represented contract IDs, omissions and evidence state.

- `rest_api_domain_handoff`: missing capabilities/resources/identities/operations/representations; no discovery or design proposed.
- `rest_adjacent_contract_handoff`: missing auth/error/filter/page/idempotency/version/cache/security decisions.
- `rest_implementation_conformance_handoff`: gateway/runtime/client/SDK/test/deployment work.

Every payload includes stable ID, producer, consumer/owner, API/operation/resource/source revisions, assumptions, unknowns, stale behavior and acceptance oracle.

## Resume Semantics

A blocker records run/API/operation/resource/target/method/representation/header/status/policy/client/evidence IDs, authority states, conflicts, requests, owners and resume point. On resume compare domain/API/schema/policy/client/OpenAPI/runtime revisions; preserve IDs, invalidate stale mappings and avoid duplicate research/tests/owner requests.

## Open-Source Research Basis

Recorded in `references/research-basis.md`: the repositories inspected for this skill, the concepts adapted from each, and the ones deliberately rejected. Load it when auditing provenance or revising the skill's boundaries; it is not required to execute the skill.

## Verification Checklist

- [ ] Trigger requests HTTP/REST mapping for accepted API/domain operations and representations
- [ ] Domain/API/schema/auth/error/collection/idempotency/cache/version/client authorities and exact revisions resolve
- [ ] Capability, operation, resource, target, representation, method, status, validator, cache and OpenAPI artifact remain distinct
- [ ] Method/target/status/header semantics trace to exact operation effects rather than CRUD conventions
- [ ] Adjacent auth/error/filter/page/idempotency/version/cache policies remain typed references
- [ ] OpenAPI is a traceable rendering; implementation and conformance remain separate evidence states
- [ ] Defaults, fields, methods, statuses, headers, media types, validators and cache policy remain sourced
- [ ] Completion means HTTP contract passed—not route, spec, deployment, adoption or outcome
- [ ] Resume invalidates stale mappings after domain/API/policy/client changes
- [ ] Only artifacts under the resolved rest-api-design run root are writable
