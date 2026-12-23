# Clean Architecture & Core GoF Design Patterns Reference

## 1. Clean Architecture Four-Layer Boundary Rules

Dependencies point strictly inward (`interfaces -> infrastructure -> application -> domain`):

1. **Domain Layer (`domain/`)**: Pure domain entities, value objects, invariants, ports (`Protocol`), and specifications. Zero external I/O, zero serialization parsing, zero framework coupling.
2. **Application Layer (`application/`)**: Use-case orchestrators, factories, builders, verification chains, and workflow state machines. Reaches external resources strictly through `domain/ports/`.
3. **Infrastructure Layer (`infrastructure/`)**: Concrete adapters implementing domain ports (repositories, contract gateways, AST/DDL extractors, external model/tool gateways).
4. **Interfaces Layer (`interfaces/`, `runtime/`, `cli/`)**: Composition root, CLI entrypoints, server adapters, and operator endpoints.

## 2. Six Core GoF & Boundary Patterns

1. **Gateway + Repository + Proxy Cache**: Route specification/configuration reads through one validated gateway with content-hash caching.
2. **Bridge + Ports & Adapters**: Decouple core orchestration from specialist skill/frame descriptors discovered across configured roots.
3. **Abstract Factory + Composite + Visitor**: Build homogeneous document-tree nodes and traverse them cleanly for ownership validation, wave partitioning, and workpack compilation.
4. **Strategy + Registry**: Select deterministic parsers, extractors, and serialization handlers declaratively without branching monoliths.
5. **Template Method + Decorator**: Compose the 10-Section page spine with domain output templates and contextualize authoring briefs from resolved contract metadata.
6. **Chain of Responsibility + Specification**: Compose independent deterministic verification predicates and surface targeted specialist review probes for unresolved risk seams.
