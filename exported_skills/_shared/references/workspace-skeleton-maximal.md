# Canonical 5-Band Workspace Skeleton & 17 C3 Module Archetypes (`contracts/document-tree.yml`)

## 1. Five-Band Architecture Hierarchy

- **`architecture/00-plan/`**: `source-manifest.md` (`SRC-MANIFEST`), `concern-inventory.md` (`CONCERN-INV`), `document-tree-plan.md` (`TARGET-PLAN`).
- **`architecture/00-system-views/`**: `00-viewpoints/`, `01-context/` (C0/C1), `02-functional/` (Use Cases & BPMN), `03-structure/` (C2/C3 & UML), `04-deployment/`, `05-information/` (ERD), `06-runtime/` (Sequences & State Machines).
- **`architecture/01-global-strategy/`**: `00-context/`, `01-requirements/`, `02-strategy/`, `03-standards/`, `04-risks/`, `05-governance/` (ADRs, Reviews, Change Requests).
- **`architecture/02-domains/`**: `00-overview/`, `_shared-contracts/` (`00-core`, `01-data`, `02-apis`, `03-messages`, `04-external`, `05-state-machines`), and `<cluster_id>/<submodule>/` across 10 Domain Clusters.
- **`architecture/03-cross-cutting/` & `architecture/04-delivery/`**: Platform mechanisms, security, infrastructure, fitness functions, roadmap/WBS, quality gates, release playbooks, and operational runbooks.
