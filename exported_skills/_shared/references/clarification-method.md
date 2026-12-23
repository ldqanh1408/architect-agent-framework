# Socratic Requirement Clarification & EARS Methodology (`Stage 0`)

## 1. Six Load-Bearing Ambiguity Dimensions

1. **Actors, Tenancy & Trust Boundaries**: Human roles, external systems, multi-tenant isolation (`row-level`, `schema-per-tenant`, `database-per-tenant`), authentication and authorization authority.
2. **Core Domain Workflows & State Lifecycles**: Triggering events, preconditions, state machine transitions, idempotency, and compensation/rollback paths.
3. **Data Entities, System-of-Record & Retention**: Primary key grain, single-writer ownership, PII/PHI classification, retention duration, and cryptographic deletion rules.
4. **Scale, Throughput & Latency SLOs**: Quantified `P50`/`P95`/`P99` response times, peak RPS/TPS, `RPO` (Recovery Point Objective), and `RTO` (Recovery Time Objective).
5. **External Integrations & Wire Protocols**: Synchronous REST/gRPC vs. asynchronous event streams, webhook signature verification, timeout/retry budgets, and DLQ handling.
6. **Compliance, Deployment & Cost Constraints**: Regulatory regimes, cloud/region residency, zero-outbound or air-gapped constraints, and FinOps budget ceilings.

## 2. Five EARS Requirement Syntax Forms

- **Ubiquitous**: `The <system/module> shall <measurable response>.`
- **Event-Driven**: `When <specific trigger event>, the <system/module> shall <measurable response>.`
- **State-Driven**: `While <in specific operational state>, the <system/module> shall <measurable response>.`
- **Unwanted Behavior**: `If <fault or invalid condition>, then the <system/module> shall <deterministic error code and recovery action>.`
- **Optional Feature**: `Where <optional capability is enabled>, the <system/module> shall <measurable response>.`

## 3. Stable ID & Assumption Ledger Conventions

- Functional Requirements: `FR-001..N`
- Non-Functional / Quality Attributes: `NFR-001..N`
- Business Rules & Invariants: `BR-001..N`
- Core Data Entities: `ENT-001..N`
- Explicit Assumptions: `ASM-001..N` (each recording an owner, impact if false, and quantitative reversal trigger)
