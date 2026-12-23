# Output Contract: `backend-service-architect`

## Required Artifacts

- `architecture/02-domains/03_application_architecture/{submodule}/backend-service-architect/README.md` — page class `repository_documentation`
- `architecture/02-domains/03_application_architecture/{submodule}/backend-service-architect/00-overview/backend-service-architect-overview.md` — page class `overview`
- `architecture/02-domains/03_application_architecture/{submodule}/backend-service-architect/verification/fitness-self-check.md` — page class `verification`

## Starting Shapes

- `00-overview/backend-service-architect-overview.md` uses `_shared/assets/output-template-domain.md`.
- `verification/fitness-self-check.md` uses `_shared/assets/output-template-fitness.md`.

A template is a shape, not evidence. Every `{{...}}` placeholder must become sourced content or an explicit unknown before validation.

## Output Modules

Archetype `backend-service`, resolved by **named-archetype**. `backend-service-architect` is declared against the `backend-service` archetype.

A concern earns its own module when at least two of *consumers*, *change cadence* and
*approver* differ from the neighbouring concern. The last three columns are that evidence;
a proposal to merge two of these modules has to argue against them.

`{module}` is the business module the concern belongs to. A module is created only when its
`when:` holds — an empty folder is not a contract.

| Module | Path | Page class | ID prefix | `when:` | Consumers | Cadence | Approver |
|---|---|---|---|---|---|---|---|
| `api` | `01-{module}/11-api/{module}-api.md` | api_contract | `API-` | `evidence.has('inbound_port')` | caller-teams | caller-driven | api-architect |
| `events` | `01-{module}/12-events/{module}-events.md` | event_message | `MSG-` | `evidence.has('published_event') or evidence.has('consumed_event')` | subscriber-teams, data-governance | domain-fact-driven | event-driven-architect |
| `clients` | `01-{module}/13-clients/{module}-clients.md` | api_contract | `DEP-` | `evidence.has('outbound_call')` | dependency-owners, operators | dependency-driven | integration-adapter-architect |
| `data` | `01-{module}/14-data/{module}-data.md` | artifact | `ENTITY-` | `evidence.has('owned_state')` | data-governance, reporting-consumers | schema-driven | database-architect |
| `security` | `01-{module}/20-security/{module}-security.md` | mechanism | `SEC-` | `evidence.has('trust_boundary')` | security-review | threat-driven | security-architect |
| `observability` | `01-{module}/21-observability/{module}-observability.md` | mechanism | `OBS-` | `evidence.has('runtime_signal')` | operators, sre | incident-driven | observability-architect |
| `resilience` | `01-{module}/22-resilience/{module}-resilience.md` | mechanism | `RES-` | `evidence.has('external_dependency')` | operators | dependency-behaviour-driven | reliability-architect |

### Starting shape per page class

Every page class above resolves to exactly one B-template. Cross-module references go through
stable IDs, never prose: a page mentioning a sibling's element writes its ID so a rename is a
mechanical find.

| Page class | B-template |
|---|---|
| api_contract | `_shared/assets/output-template-api-contract.md` |
| artifact | `_shared/assets/output-template-artifact.md` |
| event_message | `_shared/assets/output-template-event-message.md` |
| mechanism | `_shared/assets/output-template-mechanism.md` |

### Module acceptance

- `api` — every operation names its errors, idempotency rule and compatibility rule.
- `events` — every event names its schema, ordering scope and deduplication key.
- `clients` — every outbound call names its timeout, retry budget and fallback.
- `data` — every entity names its owner, grain, lifecycle and retention.
- `security` — every trust boundary names its authentication, authorization and audit rule.
- `observability` — every signal names its emitter, cardinality bound and the question it answers.
- `resilience` — every dependency names its timeout, retry policy and degraded mode.

## Semantic Acceptance

The overview identifies scope, owner, current versus target state, concerns, dependencies, and navigation. Mechanism content covers component boundary, port and adapter, runtime flow, failure policy. Verification explicitly probes shared mutable ownership, leaky abstraction, implicit coupling. Every normative claim has classification and provenance.

## Completion Evidence

Record final paths and hashes, source hashes, stable-ID resolution, validator argv and exit, diagnostics, timestamp, and validator version. A self-check is supporting evidence only; executable gates are authoritative where available.
