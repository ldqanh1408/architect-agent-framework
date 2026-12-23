# Blueprint Concerns, Mechanisms, Correspondence Rules & Adversarial Probes

Reference distillate of retained architectural patterns, cross-viewpoint correspondence rules, structural guardrails, and adversarial probes mapped across the 10 existing domain clusters.

## 1. Universal Structural Guardrails

- **Focus**: runtime components, ports, contracts, state invariants, failure isolation, and single-writer ownership.
- **Required Mechanisms**:
  1. Explicit component boundary and single-writer authority.
  2. Typed port and adapter contract (`in` / `out` / error semantics).
  3. Deterministic state transition and idempotent mutation rules.
  4. Bounded failure isolation, timeouts, and retry budgets.
- **Universal Red Probes (reject unless guarded in Sections 6 and 8)**:
  - `shared mutable ownership`: reject multiple writers mutating the same state/record without fencing or ownership transfer.
  - `leaky abstraction`: reject transport, storage, or vendor internals crossing a domain or API boundary.
  - `unbounded retry or missing timeout`: reject remote calls, queues, or workflows lacking explicit timeout, backoff, and DLQ/fallback limits.
  - `uncited assumption presented as fact`: reject ungrounded claims lacking verified source anchors or an explicit assumption label.

## 2. Domain Cluster Mechanisms & Failure-Mode Probes

| Domain Cluster | Retained Pattern Mechanisms | Adversarial Red Probes (Guard in S6 / S8) |
|---|---|---|
| `01_business_architecture` | `value-stream-analysis`, `data-mesh` (domain ownership & decision rights) | Reject solution-first modelling, unowned capabilities, or unmeasurable business outcomes without owner + metric oracle. |
| `02_domain_architecture` | `aggregate-root`, `domain-events`, `bounded-context` ACL (`anti-corruption-layer`), `published-language`, `cqrs`, `event-sourcing`, `saga`, `hexagonal-architecture`, `event-driven-architecture` | Reject anemic models, cross-context distributed transactions (`2PC`), duplicate domain language, or unversioned published schemas. |
| `03_application_architecture` | `hexagonal-architecture`, `clean-architecture`, `bff`, `gateway-aggregation`, `gateway-routing`, `sidecar`, `ambassador`, `cqrs`, `saga`, `anti-corruption-layer`, `published-language`, `transactional-outbox`, `strangler-fig`, `event-driven-architecture`, `pipes-and-filters`, `circuit-breaker`, `bulkhead`, `retry-with-backoff`, `rate-limiting`, `dead-letter-queue`, `consumer-driven-contracts` | Reject shared mutable ownership, leaky abstractions, dual-write DB+broker inconsistencies (require outbox/CDC), implicit runtime coupling, or unthrottled retries. |
| `04_ai_architecture` | `rag-pipeline`, `agentic-loop`, `multi-agent-orchestration`, `tool-use-pattern`, `hierarchical-memory`, `guardrail-pattern` | Reject unbounded agent autonomy, self-graded evaluation without independent oracle, prompt-only security control, or missing input/output guardrails (`CR-012`). |
| `05_data_architecture` | `cqrs`, `event-sourcing`, `transactional-outbox`, `event-driven-architecture`, `pipes-and-filters`, `data-mesh`, `lambda-architecture`, `kappa-architecture`, `lakehouse`, `change-data-capture`, `write-ahead-log`, `read-replica`, `data-classification`, `dead-letter-queue` | Reject dual-writer tables/streams, undefined grain, silent schema drift, unencrypted/unretained PII fields (`CR-013`), or missing CDC sync for read models (`CR-014`). |
| `06_infrastructure_architecture` | `immutable-infrastructure`, `infrastructure-as-code`, `sidecar`, `ambassador`, `service-mesh`, `blue-green-deployment`, `canary-release`, `gitops` | Reject snowflake manual infra, conflating process liveness with readiness, unowned shared platform resources, missing CPU/memory limits (`CR-004`), or workloads lacking ingress/egress `NetworkPolicy` (`CR-015`). |
| `07_security_architecture` | `zero-trust`, `defense-in-depth`, `secrets-management`, `oauth2-oidc`, `threat-modeling-stride`, `data-classification` | Reject authentication conflated with authorization, unrotated secrets, security controls without verification evidence, public APIs lacking IAM (`CR-003`), or unmitigated STRIDE threats (`CR-008`). |
| `08_quality_attribute_architecture` | `slo-driven-design`, `four-golden-signals`, `health-endpoint`, `distributed-tracing`, `structured-logging`, `circuit-breaker`, `bulkhead`, `retry-with-backoff`, `rate-limiting`, `chaos-engineering` | Reject non-measurable NFRs, average-only latency targets (require tail percentiles), SLOs without alerts (`CR-007`), high-availability targets >99.9% lacking RTO/RPO DR plans (`CR-016`), or untested recovery paths. |
| `09_delivery_architecture` | `strangler-fig`, `blue-green-deployment`, `canary-release`, `gitops`, `chaos-engineering`, `test-pyramid`, `consumer-driven-contracts`, `feature-flags` | Reject irreversible migrations, manual-only release gates, pipelines without explicit rollback strategies (`CR-010`), or untestable contract changes. |
| `10_documentation_architecture` | Traceability & correspondence governance across `CR-001..CR-016`, verbatim source anchors, structural uniqueness guards, freshness gates | Reject duplicate sources of truth, orphan pages outside the document tree, broken cross-viewpoint correspondence links, or self-attested completeness claims. |

## 3. Cross-Viewpoint Correspondence Rules (`CR-001`..`CR-016`)

| ID | Rule Type | Source -> Target Viewpoint | Normative Invariant |
|---|---|---|---|
| `CR-001` | `MustExist` | Bounded Context -> C4 Container | Every Bounded Context maps to >= 1 C4 Container. |
| `CR-002` | `AttributeMatch` | Tactical DDD -> Database | Every Aggregate Root maps to a primary persistence table or document schema. |
| `CR-003` | `MustExist` | API -> IAM | Every public API endpoint references an explicit authentication/authorization scheme. |
| `CR-004` | `MustExist` | C4 Container -> Infrastructure | Every C4 Container defines CPU and memory resource bounds. |
| `CR-005` | `MustExist` | Event -> Message Broker | Every Domain Event maps to a topic or queue channel. |
| `CR-006` | `MustExist` | Infrastructure -> Cost (FinOps) | Every infra resource (VM, DB, cache) has a FinOps cost estimate entry. |
| `CR-007` | `MustExist` | SLO -> Observability | Every SLO has at least one alerting rule enforcing it. |
| `CR-008` | `MustExist` | Threat Model -> Security Control | Every STRIDE threat links to a documented control or mitigation. |
| `CR-009` | `AttributeMatch` | API -> AsyncAPI | Every service-published async event has an AsyncAPI contract entry. |
| `CR-010` | `MustExist` | Deployment -> Rollback | Every deployment pipeline declares an explicit rollback strategy. |
| `CR-011` | `MustExist` | Context Map -> Integration Pattern | Every upstream/downstream context pair names an integration pattern (ACL, OHS, Published Language). |
| `CR-012` | `MustExist` | AI Agent -> Guardrail | Every AI agent defines explicit input and output guardrails. |
| `CR-013` | `AttributeMatch` | Data Schema -> Compliance | Every PII or sensitive field declares retention policy and encryption standard. |
| `CR-014` | `MustExist` | Tactical DDD -> Data Pipeline | Every Aggregate Root with downstream read models declares CDC or event sync. |
| `CR-015` | `MustExist` | Infrastructure -> Network Policy | Every Kubernetes workload defines allowed ingress/egress `NetworkPolicy`. |
| `CR-016` | `AttributeMatch` | SLO -> Disaster Recovery | Every >99.9% availability component defines a DR procedure with explicit RTO and RPO. |

## 4. Adversarial Probe & Verification Binding

When authoring or reviewing specialist domain specifications:

1. **Section 6 & Section 8 Probe Binding**: Every applicable cluster failure mode and structural guardrail acts as an adversarial red probe (`Reject <failure_mode> without explicit guard`) that Section 6 (State Lifecycle, Concurrency & Guards) and Section 8 (Security, Observability, Recovery & Ownership Handoffs) MUST explicitly mitigate.
2. **Deterministic Verification Axes**: Satisfy valid frontmatter/ownership bounds, complete 10-Section Spine headings with zero unexpanded placeholders, domain `id_prefix`/`fitness_prefix` traceability, character-accurate source anchors, non-cloned cross-sibling specs, and explicit `CR-*` correspondence links.
