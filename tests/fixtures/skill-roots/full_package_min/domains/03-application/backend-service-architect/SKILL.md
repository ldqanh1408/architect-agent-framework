---
name: backend-service-architect
description: "Designs backend service layers, business logic, and API controllers. Use when an accepted application capability needs a backend service/module boundary and the architecture must define deployable ownership, use-case orchestration, inbound/outbound ports, transaction and consistency boundaries, concurrency, side-effect publication, dependency failure, runtime state, and operability. Chooses the minimum sufficient service shape—existing module, modular component, worker, or independent service—without duplicating domain authority. Do not use for domain modeling, API contract design, database schema, event topology, gateway/BFF, framework/package layout, infrastructure sizing, performance tuning, or implementing one controller/service class."
license: MIT
compatibility: "Agent Skills clients; Python 3.10+ for validators; filesystem read/write access"
allowed-tools: "read_file search_files write_file terminal"
version: 2.1.0
author: Architect Agent Framework
metadata:
  hermes:
    tags: [backend-service, application-service, ports-adapters, transaction, concurrency, operability]
---

# Backend Service Architect

## Overview

`backend-service-architect` owns the application-architecture decision for realizing an accepted capability as a backend runtime boundary. It defines service/module responsibility, use-case orchestration, ports and adapters, state and transaction ownership, concurrency/effect semantics, dependency isolation, and operational handoffs while preserving canonical domain authority.

A class named `Service`, a controller plus repository, a container, or a separately deployed process is not evidence of a coherent service boundary. This skill does not default to microservices, hexagonal architecture, statelessness, queues, caches, reactive runtimes, or one database per service. The minimum answer may be an existing module or application service inside a modular monolith.

## Fast Path

Take this route first. Leave it the moment a step cannot be answered from supplied authority.

1. **Check the scope is one service's internals.** Boundaries between services are `microservice-architect`; the API contract is `api-architect`. This owns what happens inside.
2. **Separate the domain logic from the delivery and persistence mechanisms.** What the service decides versus how it is called and where it stores. Services without this separation cannot be tested without infrastructure.
3. **Define the transaction boundary explicitly.** What commits together. Boundaries that emerge from framework defaults produce partial writes nobody designed.
4. **Fix the error taxonomy the service exposes and how it maps outward.** Domain errors, validation, unavailable. Internal exceptions leaking to the API become an accidental contract.
5. **State the concurrency assumptions.** Whether handlers may run in parallel on the same entity, and what protects invariants. See `concurrency-design` where contention is real.

6. **Write the overview under the owned root**, classify every claim, and run postflight.

Leave the fast path for `## Operational Workflow` when the service owns state shared with another, when long-running operations must survive restarts, when it must support several delivery mechanisms, or when a legacy component must be wrapped.

## Worked Example

**Intake.** "Our subscription service has 90 endpoints, business rules in the controllers, and a bug where cancelling sometimes leaves the billing record active."

**What this skill produces** (excerpt from `00-overview/backend-service-architect-overview.md`):

```markdown
## Service Internals

Layer separation [LS-1]
  delivery   : HTTP handlers -- parse, authenticate, map errors. No decisions.
  domain     : Subscription aggregate -- state transitions and invariants
  persistence: repositories -- no business rules
  Today the cancellation rule exists in two controllers with slightly
  different conditions, which is the reported inconsistency.

Transaction boundary [TB-1]
  one transaction = one command on one Subscription aggregate
  cancellation commits: subscription.state, billing_schedule.stopped_at,
                        cancellation record
  Previously billing was stopped in a separate transaction after the response
  was sent. A failure between them leaves exactly the reported state.

Error taxonomy [ET-1]
  | domain error              | HTTP | retryable |
  |---------------------------|------|-----------|
  | SubscriptionNotFound      | 404  | no        |
  | AlreadyCancelled          | 409  | no        |
  | OutsideCancellationWindow | 422  | no        |
  | BillingUnavailable        | 503  | yes       |
  Mapping happens once, in delivery. Framework exceptions never reach the API.

Concurrency [CC-1]
  two commands on one subscription may arrive concurrently
  protection: optimistic version on the aggregate; the loser gets 409 and
  refetches. Not a lock -- contention is measured at 0.02% of commands.
```

**What it does not produce.** The API contract, the billing system, the service boundaries, or the database schema. Those are handoffs to `api-architect`, `microservice-architect`, and `database-architect`.

## When to Use

Use when the requested decision spans several of these:

- assigning one accepted capability/use-case portfolio to a backend module, worker, or independently operated service;
- deciding whether a new deployable is justified by ownership, lifecycle, isolation, scaling, release, or failure evidence;
- defining inbound use-case ports, application-service orchestration, outbound dependency ports, and adapter ownership;
- locating transaction boundaries, consistency expectations, command deduplication, optimistic/pessimistic concurrency, and lost-update behavior;
- coordinating persistence with event/message/effect publication without claiming distributed atomicity;
- defining sync versus async dependencies, deadlines, cancellation, retries, backpressure, overload, degradation, and uncertain outcomes;
- separating domain rules from controllers, ORM models, frameworks, transport handlers, jobs, and external-client code;
- governing runtime state, configuration, health/readiness, observability, deployment compatibility, and operational responsibility;
- repairing a backend boundary with shared tables, cyclic dependencies, chatty calls, hidden side effects, retry amplification, or unowned failures.

Do not use for bounded-context/aggregate/domain-model decisions, public API semantics, data schema/storage selection, event-driven topology, workflow/saga design, gateway/BFF, framework-specific implementation, repository coding, Kubernetes/cloud topology, or isolated throughput optimization. Terms such as “backend,” “service,” “microservice,” “REST service,” “Spring service,” “hexagonal,” “clean architecture,” or “scalable” are insufficient unless runtime/application boundary authority is the requested decision.

## Authority and Boundaries

The package contract governs runtime inputs, lifecycle states, and required outputs. Resolve `{slot}` before writing. This skill owns only `<output_root>/architecture/02-domains/03_application_architecture/{submodule}/backend-service-architect/**`; domain models, APIs/events, schemas, source code, infrastructure, deployments, telemetry systems, and operational controls remain read-only.

This skill owns service/module applicability, application capability allocation, inbound/outbound port semantics, use-case orchestration boundary, local transaction/effect-publication semantics, dependency/failure/concurrency model, runtime-state classification, operability requirements, and typed handoffs. It does not invent business invariants, split bounded contexts, expose APIs, own data schemas, select framework/database/broker/cloud, set undeclared SLOs/capacity, implement services, or certify production behavior.

Domain/context/aggregate owners own vocabulary, invariants, commands, facts, and lifecycle. API/event/workflow/data/security/platform/observability/operations/migration/delivery/testing owners retain their surfaces. A service may own a deployable and its private state representation while the domain owner remains authoritative for business meaning.

Record claims as `provided`, `observed`, `derived`, `decided`, `assumed`, or `unknown`, with owner, source, revision/as-of date, confidence, and lifecycle. Keep proposed, accepted, implemented, built, deployed, ready, serving, observed, degraded, retired, and removed states distinct.

## Core Distinctions

- **Domain boundary**: model/language/invariant authority; not automatically a deployable.
- **Application service/use case**: coordinates domain behavior and ports for one actor intent; does not own domain rules.
- **Backend module/component**: code/runtime boundary within a deployable with explicit interfaces.
- **Backend service**: independently owned runtime/deployable boundary with contracts and operations.
- **Worker/job processor**: execution adapter for deferred work; not automatically a service or workflow.
- **Port**: technology-neutral need or use-case contract owned by the inside boundary.
- **Adapter**: technology/protocol-specific translation implementing or invoking a port.
- **Repository**: aggregate persistence abstraction where justified; not a universal wrapper over every table/query.
- **Transaction**: local atomicity boundary; not a promise across remote services.
- **Runtime state**: authoritative domain state, derived cache/read model, coordination state, configuration, ephemeral process state, or unknown—each needs an owner.

Ports are introduced at volatile/testable boundaries, not one interface per class. Dependency inversion reduces technology coupling but does not justify needless abstractions or prove replaceability.

## Required Intake and Blocking Conditions

Resolve capability/use cases, canonical domain/context owner, actors/entry points, current components/deployables, team/runtime owner, state/data authority, transaction needs, inbound/outbound contracts, dependencies, side effects, consistency/concurrency, failure tolerance, lifecycle/release needs, supplied load/SLO evidence, current/target state, and target decision.

Obtain or mark unknown:

- current call/state/transaction paths, code ownership, data access, runtime topology, tests, incidents, and operations as bounded evidence;
- command/query/effect identity, retry/idempotency, deadlines/cancellation, expected dependency outcomes, and reconciliation surfaces;
- data publication/consumption compatibility and deployment/migration order;
- privacy/security, persistence, infrastructure, performance, and operational constraints from canonical owners.

Block when capability or domain authority is missing; service ownership is unassigned; boundary cuts one invariant/transaction without accepted consistency change; direct shared-table writes would bypass owners; a remote effect lacks idempotency/reconciliation; transaction plus publication atomicity is assumed without mechanism; concurrency semantics are absent where conflicting writes matter; runtime state has no authority/freshness; or design requires invented throughput, latency, availability, retry, pool, cache, framework, database, broker, or deployment defaults.

## Minimum-Sufficient Runtime Boundary

Compare before creating a service:

- extend an existing application service/module;
- add an internal module/component in the current deployable;
- add a background worker sharing the same ownership boundary;
- split a separately deployable service only when independent ownership/lifecycle/isolation/scaling/release evidence justifies distributed cost;
- use a specialized existing platform/service rather than building another backend boundary.

Assess capability cohesion, domain/context alignment, transaction/invariant cuts, team ownership, change coupling, deployment independence, failure isolation, load evidence, state/data ownership, compatibility, observability, operational burden, migration cost, and reversibility. “Can deploy separately” is not enough; independently useful ownership and failure semantics must exist.

## Operational Workflow

### 1. Frame the service decision
Define capability/use-case portfolio, owners, consumers, current pain, success evidence, current/target state, lifecycle horizon, and non-goals. Done when the decision is application-runtime architecture rather than domain, API, data, framework, or infrastructure work.

### 2. Build evidence and authority ledgers
Inventory accepted domain/API/event contracts, current modules/services, call/data/transaction paths, manifests, tests, incidents, telemetry, runbooks, and owner decisions with revision/freshness. Separate observed implementation from normative authority. Done when every current-state and target claim is evidenced or blocked.

### 3. Map capabilities and use cases
Map actor intent → inbound port/use case → domain command/query → state/effects → observable outcome, including alternate/failure paths. Identify capability cohesion and reasons operations change together. Done when every proposed responsibility traces to accepted domain authority and consumer need.

### 4. Evaluate boundary options
Compare existing module, internal component, worker, independent service, and reuse of an existing platform. Record team/deployable ownership, coupling, invariant/transaction impact, operational cost, rejected options, assumptions, and reversal triggers. Done when selected boundary is minimum sufficient and no microservice-by-fashion remains.

### 5. Define service identity and responsibility
Define stable service/module ID, owning team, capability statement, deployable/runtime identity if selected, data/state responsibility, consumers, dependencies, lifecycle, forbidden responsibilities, and decommission owner. Done when responsibility is cohesive and does not absorb API, domain, workflow, gateway, data, or platform authority.

### 6. Define inbound ports and execution model
For each use case define command/query identity, caller/adapter, input/output domain semantics, authorization handoff, validation layers, execution mode, transaction entry, idempotency/concurrency, cancellation/deadline, and errors. Transport adapters translate; they do not implement use cases. Done when entry points are replaceable without changing application semantics.

### 7. Define application orchestration
Specify domain objects/services invoked, outbound ports, ordering, local transaction scope, effect intents, commit boundary, and response semantics. Keep invariants in domain owners and distributed coordination in workflow owners. Done when application services coordinate rather than contain hidden business policy or infrastructure calls.

### 8. Define outbound ports and adapters
For each persistence, external API, message, clock, identity, file, or platform dependency define why a port is valuable, semantic operation, result/error model, consistency/freshness, idempotency, timeout/cancellation, and adapter translation. Avoid god ports and speculative replaceability. Done when infrastructure cannot leak framework/ORM/provider types into application/domain contracts.

### 9. Define state and transaction ownership
Classify each state store/read model/cache/config/ephemeral datum; define canonical writer, readers, local atomic boundary, isolation/concurrency, version/precondition, duplicate command behavior, and recovery. Route physical schema/store choices to data owners. Done when no shared write ownership or implicit distributed transaction remains.

### 10. Design commit and side-effect publication
For each domain event/integration message/external effect define when intent is recorded relative to commit, atomic outbox/inbox or alternative mechanism if required, message identity, publication state, retry, deduplication, ordering scope, reconciliation, and crash windows. A direct publish after commit is not atomic. Done when crash-before/after-commit paths cannot silently lose or duplicate effects without known handling.

### 11. Design dependency failure semantics
Classify dependencies as required/optional/async; define deadline propagation, timeout owner, cancellation, retry eligibility/budget handoff, circuit/bulkhead/load-shed handoffs, fallback authority, stale/partial behavior, and uncertain-result reconciliation. Avoid retry multiplication across layers. Done when each dependency failure yields an explicit service outcome and cannot amplify outages unchecked.

### 12. Design concurrency and overload behavior
Using supplied workload evidence, define conflicting operations, optimistic/pessimistic/serialized strategy, idempotency scope, resource/concurrency limits as owner handoffs, queue/backpressure semantics, admission/load shedding, fairness, and graceful shutdown/drain. Do not invent throughput or pool sizes. Done when races, duplicates, hot keys, saturation, and shutdown have testable outcomes.

### 13. Define security and data-protection handoffs
Specify trust boundaries, subject/tenant context, authorization checks required at domain operations, service identity, secret/config needs, sensitive fields, audit events, input/output limits, SSRF/injection/deserialization surfaces, and least-privilege requests. Security owners choose mechanisms. Done when no caller header, gateway assertion, or internal network location silently grants authority.

### 14. Define runtime, health, and configuration contracts
Classify immutable build config, environment config, secrets, dynamic policy, and feature controls; define startup validation, dependency readiness, liveness, readiness, draining, graceful shutdown, background task ownership, and stateful/stateless evidence. “Stateless” excludes hidden local correctness state, not all memory. Done when lifecycle behavior is explicit without selecting infrastructure.

### 15. Define observability and operations handoffs
Specify service/use-case/dependency IDs, correlation/causation, structured outcomes/reason codes, transaction/effect-publication state, saturation/backpressure, security/audit events, health semantics, operator queries, safe repair/replay controls, and runbook needs. Route telemetry storage, dashboards, alerts, SLOs, on-call, and capacity to owners. Done when an operator can distinguish invalid request, domain rejection, conflict, dependency failure, overload, defect, and uncertain effect.

### 16. Define evolution, deployment, and migration
Specify contract compatibility, expand/migrate/contract order, mixed-version behavior, state/schema/message coordination, rolling deployment constraints, feature-control ownership, rollout/rollback, data backfill/cutover, service extraction/merge path, and retirement. Done when old/new instances and consumers can coexist or an explicit outage/residual risk is accepted.

### 17. Design verification and failure injection
Require domain/use-case unit tests through in-memory/fake adapters where useful, architecture dependency checks where justified, adapter/provider conformance, transaction/concurrency/idempotency tests, outbox/effect crash-window tests, dependency timeout/retry/cancellation tests, overload/drain/readiness tests, contract compatibility, security isolation, migration, and end-to-end smoke gates. Done when every load-bearing claim has executable evidence or an owned pending gate.

### 18. Adversarial review
Probe service-by-class/container, microservice fashion, domain-rule leakage, controller orchestration, ORM/framework leakage, interface-per-class, god ports/services, shared-table writes, remote calls inside local transactions, publish-after-commit loss, exactly-once claims, retry amplification, timeout-as-failure, cache-as-authority, unbounded concurrency, fake statelessness, readiness=liveness, and deployed=healthy claims. Done when findings are fixed, accepted with owner/evidence, or block completion.

### 19. Author and hand off
Write only `README.md`, `00-overview/backend-service-architect-overview.md`, and `verification/fitness-self-check.md` under the owned root. Include capability/boundary decision, ownership, use-case/port catalogue, runtime flow, state/transaction/effect matrix, dependency/failure/concurrency model, lifecycle/evolution, evidence, risks, and typed handoffs. Done when every decision traces capability → use case → state/effect/dependency → owner → proof.

### 20. Validate transactionally
Run package-declared final-state validators and record argv, exit, diagnostics, identity, timestamp, and source/artifact hashes. Dependency diagrams, import rules, mocks, unit tests, health endpoints, or artifact presence do not alone prove semantic correctness, production readiness, throughput, isolation, deployment, or operations. Done when fresh gates pass and no capability, authority, transaction, effect, failure, concurrency, security, lifecycle, or ownership blocker is hidden.

## Transaction and Effect Semantics

Keep one local transaction as small as accepted invariants and use-case semantics permit; do not place remote calls inside it to simulate atomicity. If state commit and message/effect intent must be atomic, request a transactional outbox or an equivalent proven mechanism. Delivery can still repeat; consumers need stable message/operation identity and deduplication or naturally idempotent effects.

Exactly-once processing is not assumed across process/network boundaries. A timeout does not prove failure. When a dependency may have committed, reconcile authoritative state before repeating. A cache/read model is derived state unless an owner explicitly establishes otherwise.

## Typed Handoffs

Emit stable IDs, source hashes, assumptions, unresolved questions, acceptance cases, and required evidence:

- domain/context/aggregate owners: capability, vocabulary, invariants, commands, events, and transaction expectations;
- API/BFF/gateway owners: inbound consumer contracts, edge adaptation, routing, and compatibility;
- event/workflow owners: integration messages, long-running coordination, retries, compensation, and correlation;
- data owners: state/schema/store, transactions/isolation, migrations, caches/read models, and retention;
- integration-adapter owners: external client/provider translation and conformance;
- security/identity/privacy owners: authentication, authorization, service/tenant identity, secrets, audit, and data protection;
- platform/reliability/performance owners: runtime, deployment, discovery, limits, SLO/capacity, resilience mechanisms, and scaling;
- observability/operations owners: telemetry, health, alerts, on-call, runbooks, repair/reconciliation, and incidents;
- migration/delivery/test owners: coexistence, rollout/rollback, extraction/merge, compatibility, failure injection, and gates.

Consumers must block on missing, stale, failed, or incompatible producer evidence and may not reconstruct domain/data/security authority from service code or diagrams.

## Blocking and Resume

Return deterministic `request_id`, kind, motivation, required evidence, owner, blocked files, safe interim behavior, and status. On resume compare capability/owner decisions, service/use-case/port contracts, domain/API/event/data/security dependencies, transaction/effect/concurrency model, implementation/runtime/deployment, migration state, and proof hashes/as-of dates. Mark dependents stale and revalidate. Never repeat a mutation, external effect, publish, replay, repair, migration, deployment, or retirement; inspect authoritative state first.

## Common Pitfalls

1. **Service class equals service boundary** — code naming substitutes for ownership/runtime cohesion.
2. **Microservice by default** — distribution cost appears without independent need.
3. **Controller as application service** — transport handling owns orchestration and transactions.
4. **Application service as domain model** — business rules become procedural scripts.
5. **Interface per class** — abstraction count grows without a volatile boundary.
6. **God service/port** — unrelated use cases and dependencies share one contract.
7. **Shared database writes** — service ownership and compatibility are bypassed.
8. **Remote call in transaction** — locks and failure coupling masquerade as atomicity.
9. **Publish after commit** — crash window silently loses integration effects.
10. **Exactly-once claim** — duplicate delivery/attempts and uncertain commits are ignored.
11. **Retry every layer** — load multiplies during dependency failure.
12. **Timeout equals failure** — committed remote effects repeat.
13. **Cache is source of truth** — stale derived state becomes authoritative.
14. **Stateless by slogan** — local correctness/session/job state is hidden.
15. **Readiness equals liveness** — traffic reaches an instance unable to serve safely.
16. **Tests equal readiness** — implementation evidence is reported as deployed/operated behavior.

## Open-Source Research Basis

Recorded in `references/research-basis.md`: the repositories inspected for this skill, the concepts adapted from each, and the ones deliberately rejected. Load it when auditing provenance or revising the skill's boundaries; it is not required to execute the skill.

## Verification Checklist

- [ ] Trigger requires backend application/runtime boundary authority; domain, API, data, event/workflow, gateway/BFF, framework, infra, tuning, implementation, and keyword-only requests are excluded
- [ ] Capability/use cases, domain owner, service/team owner, consumers, state/effects, dependencies, trust boundaries, lifecycle, current/target state, success evidence, and non-goals resolve
- [ ] Proposed, accepted, implemented, built, deployed, ready, serving, observed, degraded, retired, and removed states remain distinct
- [ ] Domain boundary, application service, module/component, backend service, worker, port, adapter, repository, transaction, and runtime-state categories are not conflated
- [ ] Existing module, internal component, worker, independent service, and existing platform were compared; selected boundary is minimum sufficient
- [ ] Every responsibility and use case traces to accepted capability/domain authority and one owning team
- [ ] Inbound adapters translate and application services orchestrate; domain policy and infrastructure details stay with canonical owners
- [ ] Ports are small and justified by volatile/testable boundaries; no interface-per-class or god port
- [ ] State ownership, local transactions, isolation/concurrency, duplicate commands, caches/read models, and recovery are explicit
- [ ] Commit/effect publication covers atomic intent, crash windows, identity, retries, deduplication, ordering, and reconciliation
- [ ] Dependencies define required/optional/async role, deadline/cancellation, retry ownership, fallback/degradation, overload, and uncertain outcomes
- [ ] Concurrency/backpressure/admission/shutdown behavior uses supplied evidence and contains no invented throughput, pool, or queue values
- [ ] Security, identity, privacy, data, infrastructure, SLO, capacity, and resilience mechanisms remain owned by canonical specialists
- [ ] Runtime config, secrets, startup, liveness, readiness, draining, background work, and statefulness are explicit
- [ ] Mixed-version compatibility, state/schema/message migration, rollout/rollback, extraction/merge, and retirement are owned
- [ ] Tests cover use cases, adapters, transactions, concurrency, idempotency, effect crash windows, dependency failures, overload/drain, security isolation, compatibility, and migration as applicable
- [ ] Typed handoffs preserve domain, API/edge, event/workflow, data, adapter, security, platform/reliability/performance, operations, migration/delivery/test ownership
- [ ] Diagrams/import checks/mocks/tests/health/artifact validity is not reported as semantic correctness, readiness, throughput, isolation, deployment, or operations
- [ ] Only required artifacts under the resolved backend-service-architect root are writable
- [ ] Final validators pass with fresh argv, exit, diagnostics, time, and source/artifact hashes