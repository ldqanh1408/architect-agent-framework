# Domain Rules: `backend-service-architect`

## Focus

Runtime components, ports, contracts, state, failure isolation, and deployable ownership.

## Mechanism Rules

- **Component Boundary:** identify owner, trigger, state/algorithm, concrete contract, failure behavior, and test oracle.
- **Port And Adapter:** identify owner, trigger, state/algorithm, concrete contract, failure behavior, and test oracle.
- **Runtime Flow:** identify owner, trigger, state/algorithm, concrete contract, failure behavior, and test oracle.
- **Failure Policy:** identify owner, trigger, state/algorithm, concrete contract, failure behavior, and test oracle.

## Concern Rules

- **Service Boundaries:** trace to source, state the architectural consequence, define enforcement, and name the recovery or decision route.
- **Concurrency:** trace to source, state the architectural consequence, define enforcement, and name the recovery or decision route.
- **Throughput:** trace to source, state the architectural consequence, define enforcement, and name the recovery or decision route.

## Red-Capable Probes

- Seed a case exhibiting **shared mutable ownership** and require the validator/reviewer to reject it with a specific diagnostic.
- Seed a case exhibiting **leaky abstraction** and require the validator/reviewer to reject it with a specific diagnostic.
- Seed a case exhibiting **implicit coupling** and require the validator/reviewer to reject it with a specific diagnostic.
