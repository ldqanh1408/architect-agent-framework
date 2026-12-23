# Backend Service Architect — Open-Source Research Basis

Repositories inspected while designing this skill, the concepts adapted from each, and the ones deliberately rejected. Moved verbatim out of `SKILL.md` so it loads on demand rather than on every trigger.

These sources are references, not runtime authorities. Project evidence and `skill-contract.yml` remain authoritative for an execution.

## Sources Inspected

Relevant open-source `SKILL.md` files were inspected from a dedicated research directory:

- `sickn33/agentic-awesome-skills` at `f061e3b4bdeac5dfd64793404eddde91d7821ba2`: boundary/contract/resilience/observability concerns and separation from database, cloud, security, and performance owners. Its umbrella scope, product catalogue, microservice/event defaults, statelessness slogan, and “scalable from day one” claims were rejected. Checkout was incomplete on Windows because unrelated paths exceeded path limits; the relevant `SKILL.md` was read through `git show` at the exact commit.
- `wshobson/agents` at `c4b82b0ad771190355eb8e204b1329732a18449a`: inward dependencies, domain/application/adapter separation, explicit ports, in-memory testing, framework isolation, and context-bleed detection. Mandatory Clean/Hexagonal/DDD layering and interface-every-boundary assumptions were narrowed to justified seams.
- `paulpas/agent-skill-router` at `3346caf41794de89e3b48bf2aea0940c8a6a67ac`: port-first structure, application orchestration, adapter translation, composition root, dependency checks, and completion checkpoints. Its code templates contain domain-policy leakage and direct side-effect-after-save examples; those were explicitly not generalized.
- `j4flmao/agent-skills` at `da97393f4e451fd2a9002f00490c348b8ebc4c56`: package/port/adapter separation, application transaction boundary, composition/testing, blocking-versus-reactive consistency, and framework-specific pitfalls. Spring/Java annotations, arbitrary thresholds/defaults, package rules, and performance numbers were excluded.
- `marvinrichter/clarc` at `a8355b036a977300dfce1758af1c0d7e3371a26b`: small focused ports, external-boundary mocking, explicit dependency injection, concurrency-aware contracts, error simulation, and avoiding protocols for internal types. Swift syntax, default concrete dependencies, and platform-specific guidance were not adopted.

These sources are conceptual references, not domain, runtime, or operational authorities. No rule file, `AGENT.md`, `AGENTS.md`, or `CLAUDE.md` was read or changed. Accepted owner decisions, current system evidence, and the package contract govern execution.
