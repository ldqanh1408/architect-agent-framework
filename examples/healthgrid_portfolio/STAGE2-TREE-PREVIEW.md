# HealthGrid Portfolio — Stage 2 Approved Document Tree Preview

> Generated live through `architect-runtime mcp --harness antigravity` (`profile: portfolio`) with live TypeSafe JEV (`jev-1.14.0`, Rail A dual-polarity need+exclusion scoring for both `DP-01` and `DP-TASK` grounded in lossless privacy-safe Markdown specification excerpts and full `skill-contract.yml` metadata, 0 output tokens), verified forensic Stage 1 audit (`PASS`), and structured Stage 2 approval (`approve_tree` -> `STAGE3_WAVE_AUTHORING`). Stopped cleanly after Stage 2 completion (0 Stage 3 pages authored).

## Summary

- **Source SRS:** `examples/healthgrid_portfolio/HealthGrid_SRS.md` (970 lines, 16 sections)
- **Harness:** `antigravity` (`max_parallel: null`, host-managed concurrency)
- **Profile / Depth:** `portfolio`
- **DP-01 Verdict:** `integration-adapter-architect` via `rail_a` (`confidence: 0.93`, 0 output tokens)
- **Active Domain Skills (54 across 9 clusters):** `integration-adapter-architect` (primary, `03-application`), `security-architect` (supporting, `07-security`), `master-data-architect` (supporting, `05-data`), `resilience-architect` (supporting, `08-quality-attribute`), `availability-architect` (supporting, `08-quality-attribute`), `identity-access-architect` (supporting, `07-security`), `application-security-architect` (supporting, `07-security`), `domain-capability-architect` (supporting, `02-domain`), `domain-model-architect` (supporting, `02-domain`), `migration-architect` (supporting, `09-delivery`), `solution-architect` (supporting, `01-business`), `api-architect` (supporting, `03-application`), `bounded-context-architect` (supporting, `02-domain`), `reliability-architect` (supporting, `08-quality-attribute`), `disaster-recovery-architect` (supporting, `08-quality-attribute`), `performance-architect` (supporting, `08-quality-attribute`), `workflow-architect` (supporting, `02-domain`), `database-architect` (supporting, `05-data`), `backend-service-architect` (supporting, `03-application`), `ddd-architect` (supporting, `02-domain`), `secret-management-architect` (supporting, `07-security`), `threat-modeling-architect` (supporting, `07-security`), `aggregate-architect` (supporting, `02-domain`), `context-mapping-architect` (supporting, `02-domain`), `infra-platform-architect` (supporting, `06-infrastructure`), `scalability-architect` (supporting, `08-quality-attribute`), `enterprise-integration-ipaas-architect` (supporting, `03-application`), `key-management-architect` (supporting, `07-security`), `observability-architect` (supporting, `08-quality-attribute`), `capacity-planning-architect` (supporting, `08-quality-attribute`), `enterprise-architect` (supporting, `01-business`), `event-driven-architect` (supporting, `03-application`), `testing-architect` (supporting, `09-delivery`), `workflow-orchestration-architect` (supporting, `03-application`), `operability-architect` (supporting, `09-delivery`), `business-process-architect` (supporting, `01-business`), `domain-event-architect` (supporting, `02-domain`), `architecture-decision-architect` (supporting, `10-documentation`), `specification-architect` (supporting, `10-documentation`), `sre-architect` (supporting, `09-delivery`), `zero-trust-architect` (supporting, `07-security`), `business-architect` (supporting, `01-business`), `deployment-architect` (supporting, `09-delivery`), `notification-messaging-architect` (supporting, `03-application`), `business-capability-architect` (supporting, `01-business`), `gateway-architect` (supporting, `03-application`), `storage-architect` (supporting, `06-infrastructure`), `modernization-architect` (supporting, `09-delivery`), `cloud-architect` (supporting, `06-infrastructure`), `value-stream-architect` (supporting, `01-business`), `rule-engine-architect` (supporting, `02-domain`), `network-security-architect` (supporting, `07-security`), `cloud-security-architect` (supporting, `07-security`), `release-architect` (supporting, `09-delivery`)
- **Active Task Skills (165 across 25 task families via dual-polarity `DP-TASK` `rail_a`):** `abac-design` (`0.93`), `actor-model-style` (`0.71`), `adr-authoring` (`0.89`), `aggregate-design` (`0.87`), `alerting-design` (`0.89`), `api-auth-design` (`0.93`), `api-filtering-design` (`0.73`), `api-rate-limit-quota-design` (`0.86`), `api-versioning-design` (`0.88`), `arch-review-task` (`0.74`), `arch-spec-authoring` (`0.77`), `architecture-comparison` (`0.90`), `assumption-discovery` (`0.92`), `async-design` (`0.93`), `audit-logging-design` (`0.94`), `auth-selection` (`0.89`), `autoscaling-design` (`0.69`), `backup-design` (`0.97`), `bcp-bia-drp-drill` (`0.95`), `bdd-example-mapping-spec` (`0.72`), `best-practice-audit` (`0.67`), `bitemporal-effective-dating-design` (`0.67`), `bulkhead-design` (`0.92`), `business-goal-analysis` (`0.66`), `business-process-modeling` (`0.78`), `caching-design` (`0.67`), `capability-mapping` (`0.77`), `capacity-planning-task` (`0.93`), `cell-based-style` (`0.76`), `change-impact-analysis` (`0.71`), `change-rollout-enablement-plan` (`0.84`), `chaos-engineering-task` (`0.73`), `chaos-testing-strategy` (`0.73`), `checklist-validation` (`0.67`), `circuit-breaker-design` (`0.89`), `class-diagram` (`0.68`), `cloud-landing-zone-guardrails` (`0.74`), `cloud-selection` (`0.77`), `complexity-analysis` (`0.83`), `compliance-review` (`0.83`), `component-diagram` (`0.83`), `conceptual-logical-physical-erd` (`0.80`), `concurrency-design` (`0.95`), `constraint-analysis` (`0.86`), `container-diagram` (`0.76`), `context-diagram` (`0.89`), `context-discovery` (`0.76`), `context-mapping` (`0.90`), `contract-testing-strategy` (`0.77`), `cost-analysis` (`0.75`), `cqrs-style` (`0.65`), `cross-cutting-catalog-index` (`0.71`), `dashboard-design` (`0.93`), `data-encryption-design` (`0.93`), `data-migration-design` (`0.85`), `database-selection` (`0.83`), `decision-log-authoring` (`0.79`), `delivery-roadmap-planning` (`0.87`), `dependency-discovery` (`0.94`), `deprecation-sunset-policy` (`0.68`), `dlq-design` (`0.91`), `domain-event-design` (`0.91`), `durable-execution-workflow-design` (`0.92`), `e2e-testing-strategy` (`0.92`), `eda-style` (`0.86`), `engineering-standards-conventions` (`0.61`), `enterprise-sso-scim-rebac-design` (`0.88`), `entity-discovery` (`0.92`), `erd-diagram` (`0.66`), `error-handling-design` (`0.90`), `event-sourcing-style` (`0.75`), `event-storming-facilitation` (`0.67`), `external-provider-contract` (`0.94`), `fallback-design` (`0.94`), `idempotency-design` (`0.97`), `inbox-design` (`0.86`), `incident-command-status-comms` (`0.64`), `indexing-design` (`0.72`), `ingress-design` (`0.61`), `integration-testing-strategy` (`0.86`), `ipaas-eip-cots-integration` (`0.79`), `iso29119-test-lifecycle` (`0.69`), `jurisdictional-regulatory-research` (`0.68`), `layered-style` (`0.70`), `load-balancing-design` (`0.84`), `load-testing-strategy` (`0.86`), `local-first-style` (`0.68`), `logging-design` (`0.94`), `maintainability-analysis` (`0.81`), `mdm-entity-resolution-design` (`0.97`), `metrics-design` (`0.87`), `microservice-style` (`0.76`), `migration-guide-authoring` (`0.85`), `modular-monolith-style` (`0.64`), `monitoring-selection` (`0.92`), `mtls-design` (`0.83`), `nfr-discovery` (`0.87`), `nhi-workload-identity-spiffe-design` (`0.66`), `oidc-design` (`0.86`), `omnichannel-notification-design` (`0.83`), `operational-view-modeling` (`0.93`), `otel-telemetry-pipeline-governance` (`0.85`), `outbox-design` (`0.90`), `owasp-asvs-appsec-controls` (`0.61`), `peak-event-load-shedding-plan` (`0.82`), `playbook-authoring` (`0.94`), `policy-definition` (`0.80`), `postmortem-coe-authoring` (`0.68`), `pros-cons-analysis` (`0.90`), `prr-orr-readiness` (`0.81`), `queue-performance-design` (`0.83`), `queue-selection` (`0.78`), `rbac-design` (`0.96`), `release-checklist-gate` (`0.67`), `replication-design` (`0.88`), `repository-design` (`0.88`), `requirement-analysis` (`0.77`), `rest-api-design` (`0.81`), `retention-design` (`0.96`), `retry-design` (`0.97`), `rfc-authoring` (`0.83`), `risk-analysis` (`0.94`), `risk-discovery` (`0.95`), `rollback-design` (`0.71`), `rolling-deployment-design` (`0.75`), `runbook-authoring` (`0.97`), `runtime-config-management-design` (`0.75`), `saga-design` (`0.82`), `scalability-analysis` (`0.93`), `schema-design`, `scope-definition` (`0.69`), `sdd-vertical-slice-blueprint` (`0.66`), `secops-detection-siem-soar` (`0.69`), `secrets-management-design` (`0.96`), `security-incident-forensics-ir` (`0.80`), `security-testing-strategy` (`0.91`), `sequence-diagram` (`0.67`), `sli-slo-design` (`0.86`), `stakeholder-analysis` (`0.76`), `stakeholder-mapping` (`0.65`), `state-diagram` (`0.92`), `stateful-upgrade-lifecycle-ops` (`0.81`), `storage-selection` (`0.69`), `stream-processing-topology` (`0.66`), `stress-testing-strategy` (`0.84`), `support-tiering-diagnostics-design` (`0.76`), `synthetic-prod-verification` (`0.68`), `system-decommissioning-plan` (`0.71`), `tco-analysis` (`0.69`), `tdm-tem-design` (`0.84`), `technology-comparison` (`0.67`), `threat-modeling-task` (`0.97`), `timeout-design` (`0.91`), `traceability-ledger-synthesis` (`0.84`), `traces-design` (`0.88`), `transition-migration-planning` (`0.93`), `uat-acceptance-signoff` (`0.70`), `ubiquitous-language-glossary` (`0.78`), `unit-testing-strategy` (`0.70`), `value-object-design` (`0.86`), `value-stream-mapping` (`0.63`), `viewpoint-correspondence-governance` (`0.60`), `webhook-design` (`0.81`), `work-breakdown-decomposition` (`0.63`), `workflow-design` (`0.97`)
- **Bounded Contexts (8):** `clinical-care`, `consent-and-privacy`, `diagnostics-and-pharmacy`, `interoperability-and-platform-ops`, `organization-and-identity`, `patient-registry-mpi`, `revenue-cycle`, `scheduling-and-adt`
- **Stage 1 Coverage:** `PASS` (with 20 verbatim-quoted `verified_evidence` entries across all 8 contexts)
- **Planned Pages:** `3,036` pages across all 6 bands (`19,249` sections, `759` Stage 3 wave batches, `1628 page forms fixed`)
- **Plan Digest:** `6e07566f8b515c90df242a3498f63a8973e0e0ab8f41569d903fd9c5348a59c8`

## Band Distribution

| Band | Pages | Highlights |
|---|---:|---|
| `architecture/` | 1 | Top-level workspace traceability manifest (`source-map.yml`) |
| `architecture/00-plan/` | 3 | `concern-inventory.md`, `document-tree-plan.md`, `source-manifest.md` |
| `architecture/00-system-views/` | 43 | ISO 42010 viewpoints, `c0-landscape.md` (portfolio), C1–C3, `context-diagram`, `container-diagram`, `erd-diagram`, `operational-view-modeling`, 8 per-context `uml-class-diagram.md`, deployment & UI flows |
| `architecture/01-global-strategy/` | 76 | Discovery & requirements baseline, BDD acceptance scenarios, `architecture-comparison`, tech selection (`auth`, `database`, `queue`, `monitoring`, `storage`), `cost-model.md`, `capacity-planning`, `risk-analysis`, `policy-definition`, `jurisdictional-regulatory-research`, `transition-migration-planning` |
| `architecture/02-domains/` | 2,805 | `segments.md`, `context-map.md`, `capability-mapping`, `context-mapping`, `aggregate-design`, `ubiquitous-language-glossary`, `_shared-contracts/`, `_shared-kernel/`, and 54 domain planes across all 9 clusters × 8 bounded contexts |
| `architecture/03-cross-cutting/` | 55 | Resilience (`outbox`, `inbox`, `retry`, `fallback`, `circuit-breaker`, `timeout`, `bulkhead`, `dlq`, `idempotency`, `concurrency`, `durable-execution-workflow`), security (`threat-modeling-task`, `mtls`, `oidc`, `nhi-workload-identity`, `enterprise-sso-scim-rebac`, `secrets-management`, RBAC/ABAC, API auth, audit, encryption), observability (`logging`, `metrics`, `traces`, `alerting`, `dashboard`, `sli-slo`), data (`backup`, `retention`, `replication`, `data-migration`), notifications & API versioning/errors |
| `architecture/04-delivery/` | 52 | Roadmap & WBS (`delivery-roadmap-planning`), `transition-migration-planning`, `migration-guide-authoring`, testing (`integration`, `e2e`, `security`, `contract`, `load`, `stress`, `tdm-tem`, `uat-acceptance-signoff`), deployment (`rolling`, `rollback`, `release-checklist-gate`, `change-rollout-enablement`), ops & DR (`bcp-bia-drp-drill`, `runbook-authoring`, `playbook-authoring`, `support-tiering-diagnostics`, `security-incident-forensics-ir`) |
| `architecture/tasks/` | 1 | Task-owned governance artifacts (`decision-log-authoring`) |

## Overview ASCII Tree (At a Glance)

```text
architecture/  (3,036 pages · 19,249 sections · 759 waves)
├── 00-plan/  (3 pages)
│   ├── concern-inventory.md
│   ├── document-tree-plan.md
│   └── source-manifest.md
├── 00-system-views/  (43 pages)
│   ├── 00-viewpoints/  (8 pages)
│   ├── 01-context/  (6 pages)
│   ├── 02-functional/  (5 pages)
│   ├── 03-structure/  (13 pages)
│   ├── 04-deployment/  (1 page)
│   ├── 05-information/  (6 pages)
│   ├── 06-runtime/  (1 page)
│   ├── 08-operational/  (1 page)
│   ├── 00-viewpoint-correspondence.md
│   └── visual-source-map.md
├── 01-global-strategy/  (76 pages)
│   ├── 00-context/  (6 pages)
│   ├── 01-requirements/  (4 pages)
│   ├── 02-requirements/  (11 pages)
│   ├── 02-strategy/  (3 pages)
│   ├── 03-standards/  (1 page)
│   ├── 03-strategy/  (25 pages)
│   ├── 04-risks/  (2 pages)
│   ├── 04-standards/  (4 pages)
│   ├── 05-governance/  (1 page)
│   ├── 06-risks/  (7 pages)
│   ├── 07-governance/  (9 pages)
│   ├── architecture.md
│   ├── composition-root.md
│   └── full-architecture-spec-document.md
├── 02-domains/  (2,805 pages)
│   ├── 00-overview/  (5 pages)
│   ├── 01-business/  (304 pages · 6 domain skills × 8 bounded contexts)
│   ├── 02-domain/  (432 pages · 9 domain skills × 8 bounded contexts)
│   ├── 03-application/  (432 pages · 8 domain skills × 8 bounded contexts)
│   ├── 05-data/  (104 pages · 2 domain skills × 8 bounded contexts)
│   ├── 06-infrastructure/  (168 pages · 3 domain skills × 8 bounded contexts)
│   ├── 07-security/  (480 pages · 9 domain skills × 8 bounded contexts)
│   ├── 08-quality-attribute/  (408 pages · 8 domain skills × 8 bounded contexts)
│   ├── 09-delivery/  (344 pages · 7 domain skills × 8 bounded contexts)
│   ├── 10-documentation/  (96 pages · 2 domain skills × 8 bounded contexts)
│   ├── _shared-contracts/  (31 pages)
│   └── _shared-kernel/  (1 page)
├── 03-cross-cutting/  (55 pages)
│   ├── 01-mechanisms/  (27 pages)
│   ├── 02-security/  (15 pages)
│   ├── 03-infrastructure/  (4 pages)
│   ├── 04-fitness-functions/  (1 page)
│   ├── 05-exceptions/  (6 pages)
│   ├── 00-cross-cutting-index.md
│   └── 00-overview.md
├── 04-delivery/  (52 pages)
│   ├── 00-planning/  (4 pages)
│   ├── 01-quality/  (23 pages)
│   ├── 02-operations/  (1 page)
│   ├── 02-release/  (7 pages)
│   ├── 03-ops/  (15 pages)
│   └── 04-audit/  (2 pages)
├── tasks/  (1 page)
│   └── run-default/  (1 page)
└── source-map.yml  [artifact · owner:traceability-ledger-synthesis]
```

## Full Planned ASCII Tree (3,036 Pages)

> Legend: `[page_class]` or `[page_class/form]` · `owner:<skill_id>` · `w<wave>` · `<sections>s`

### Root & Task Governance (`architecture/` — 2 pages)

```text
architecture/
├── tasks/  (1 page)
│   └── run-default/  (1 page)
│       └── decision-log-authoring/  (1 page)
│           └── adr-index-log.md  [overview] owner:decision-log-authoring · w0 · 6s
└── source-map.yml                [artifact] owner:traceability-ledger-synthesis · w0 · 6s
```

### `architecture/00-plan/` (3 pages)

```text
architecture/00-plan/
├── concern-inventory.md   [governance_record] owner:system-architect-agent · w1 · 7s
├── document-tree-plan.md  [planning] owner:system-architect-agent · w1 · 6s
└── source-manifest.md     [governance_record] owner:system-architect-agent · w1 · 7s
```

### `architecture/00-system-views/` (43 pages)

```text
architecture/00-system-views/
├── 00-viewpoints/  (8 pages)
│   ├── architecture-description-42010.md         [viewpoint] owner:viewpoint-correspondence-governance · w0 · 6s
│   ├── correspondence-rules.md                   [viewpoint] owner:system-architect-agent · w6 · 6s
│   ├── perspectives-aspects-catalog.md           [viewpoint] owner:viewpoint-correspondence-governance · w0 · 6s
│   ├── stakeholder-concern-matrix.md             [viewpoint] owner:system-architect-agent · w6 · 6s
│   ├── stakeholder-concerns-map.md               [viewpoint] owner:stakeholder-analysis · w0 · 6s
│   ├── stakeholder-influence-matrix.md           [viewpoint] owner:stakeholder-analysis · w0 · 6s
│   ├── stakeholder-matrix.md                     [viewpoint] owner:stakeholder-mapping · w0 · 6s
│   └── viewpoint-catalogue.md                    [viewpoint] owner:system-architect-agent · w6 · 6s
├── 01-context/  (6 pages)
│   ├── c0-landscape.md                           [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── c1-system-context.md                      [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── c4-context-diagram-mermaid-plantuml.md    [diagram/c4_container] owner:context-diagram · w0 · 7s
│   ├── dependency-map.md                         [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── operational-context-profile.md            [overview] owner:system-architect-agent · w6 · 6s
│   └── system-boundary-specification.md          [overview] owner:system-architect-agent · w6 · 6s
├── 02-functional/  (5 pages)
│   ├── business-capability-map.md                [overview] owner:system-architect-agent · w6 · 6s
│   ├── event-storming-canvas.md                  [diagram/c4_container] owner:event-storming-facilitation · w0 · 7s
│   ├── ui-screen-flows.md                        [ui_screen_flow] owner:system-architect-agent · w3 · 9s
│   ├── use-case-map.md                           [overview] owner:system-architect-agent · w6 · 6s
│   └── value-stream-specification.md             [overview] owner:system-architect-agent · w6 · 6s
├── 03-structure/  (13 pages)
│   ├── classes/  (8 pages)
│   │   ├── clinical-care/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   ├── consent-and-privacy/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   ├── diagnostics-and-pharmacy/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   ├── interoperability-and-platform-ops/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   ├── organization-and-identity/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   ├── patient-registry-mpi/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   ├── revenue-cycle/  (1 page)
│   │   │   └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   │   └── scheduling-and-adt/  (1 page)
│   │       └── uml-class-diagram.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── c2-container-view.md                      [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── c3-component-and-module-map.md            [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── c4-container-diagram-mermaid-plantuml.md  [diagram/c4_container] owner:container-diagram · w0 · 7s
│   ├── service-boundary-map.md                   [overview] owner:system-architect-agent · w6 · 6s
│   └── visual-source-map.md                      [overview] owner:traceability-ledger-synthesis · w0 · 6s
├── 04-deployment/  (1 page)
│   └── deployment-topology.md                    [diagram/c4_container] owner:system-architect-agent · w6 · 7s
├── 05-information/  (6 pages)
│   ├── conceptual-logical-physical-erd.md        [data_entity/aggregate_invariants] owner:conceptual-logical-physical-erd · w0 · 7s
│   ├── dfd-diagram.md                            [diagram/c4_container] owner:threat-modeling-task · w0 · 7s
│   ├── entity-attribute-spec.md                  [data_entity/aggregate_invariants] owner:system-architect-agent · w6 · 7s
│   ├── erd-and-information-model.md              [diagram/c4_container] owner:system-architect-agent · w6 · 7s
│   ├── erd-diagram-mermaid-plantuml.md           [diagram/c4_container] owner:erd-diagram · w0 · 7s
│   └── index-candidate-list.md                   [data_entity/aggregate_invariants] owner:system-architect-agent · w6 · 7s
├── 06-runtime/  (1 page)
│   └── 00-runtime-scenario-index.md              [overview] owner:system-architect-agent · w6 · 6s
├── 08-operational/  (1 page)
│   └── operational-viewpoint.md                  [viewpoint] owner:operational-view-modeling · w0 · 6s
├── 00-viewpoint-correspondence.md                [viewpoint] owner:viewpoint-correspondence-governance · w0 · 6s
└── visual-source-map.md                          [diagram/c4_container] owner:system-architect-agent · w6 · 7s
```

### `architecture/01-global-strategy/` (76 pages)

```text
architecture/01-global-strategy/
├── 00-context/  (6 pages)
│   ├── assumption-log.md                          [requirement] owner:assumption-discovery · w0 · 6s
│   ├── assumptions.md                             [requirement] owner:system-architect-agent · w1 · 6s
│   ├── business-goal-alignment-matrix.md          [requirement] owner:business-goal-analysis · w0 · 6s
│   ├── glossary.md                                [glossary] owner:system-architect-agent · w1 · 9s
│   ├── problem-brief-and-goals.md                 [overview] owner:system-architect-agent · w1 · 6s
│   └── system-scope-specification.md              [overview] owner:system-architect-agent · w1 · 6s
├── 01-requirements/  (4 pages)
│   ├── constraints.md                             [requirement] owner:system-architect-agent · w1 · 6s
│   ├── quality-attributes.md                      [requirement] owner:system-architect-agent · w1 · 6s
│   ├── requirements-baseline.md                   [requirement] owner:system-architect-agent · w1 · 6s
│   └── traceability-matrix.md                     [requirement] owner:system-architect-agent · w1 · 6s
├── 02-requirements/  (11 pages)
│   ├── atomic-requirements-register.md            [artifact] owner:traceability-ledger-synthesis · w0 · 6s
│   ├── bdd-acceptance-scenarios.md                [requirement] owner:bdd-example-mapping-spec · w0 · 6s
│   ├── constraint-matrix.md                       [requirement] owner:constraint-analysis · w0 · 6s
│   ├── error-budget-report-template.md            [requirement] owner:sli-slo-design · w0 · 6s
│   ├── iso-25010-nfr-specification.md             [requirement] owner:nfr-discovery · w0 · 6s
│   ├── nfr-traceability-map.md                    [requirement] owner:requirement-analysis · w0 · 6s
│   ├── requirement-specification-matrix.md        [requirement] owner:requirement-analysis · w0 · 6s
│   ├── slo-sla-contract-spec.md                   [requirement] owner:sli-slo-design · w0 · 6s
│   ├── slo-sli-definition-document.md             [requirement] owner:nfr-discovery · w0 · 6s
│   ├── traceability-matrix.md                     [artifact] owner:traceability-ledger-synthesis · w0 · 6s
│   └── urd-coverage-ledger.md                     [artifact] owner:traceability-ledger-synthesis · w0 · 6s
├── 02-strategy/  (3 pages)
│   ├── architecture-principles.md                 [standard_entry] owner:system-architect-agent · w1 · 6s
│   ├── solution-strategy.md                       [overview] owner:system-architect-agent · w1 · 6s
│   └── technology-selection.md                    [decision] owner:system-architect-agent · w1 · 6s
├── 03-standards/  (1 page)
│   └── engineering-standards.md                   [standard_entry] owner:system-architect-agent · w1 · 6s
├── 03-strategy/  (25 pages)
│   ├── style-assessments/  (23 pages)
│   │   ├── actor-model-assessment.md              [decision] owner:actor-model-style · w0 · 6s
│   │   ├── architecture-comparison-matrix.md      [decision] owner:architecture-comparison · w0 · 6s
│   │   ├── cell-based-architecture-spec.md        [decision] owner:cell-based-style · w0 · 6s
│   │   ├── cloud-selection-matrix.md              [decision] owner:cloud-selection · w0 · 6s
│   │   ├── complexity-rating-spec.md              [decision] owner:complexity-analysis · w0 · 6s
│   │   ├── cqrs-architectural-assessment.md       [decision] owner:cqrs-style · w0 · 6s
│   │   ├── database-selection-report.md           [decision] owner:database-selection · w0 · 6s
│   │   ├── eda-assessment-report.md               [decision] owner:eda-style · w0 · 6s
│   │   ├── event-sourcing-assessment.md           [decision] owner:event-sourcing-style · w0 · 6s
│   │   ├── idp-selection-matrix.md                [decision] owner:auth-selection · w0 · 6s
│   │   ├── inter-service-communication-plan.md    [mechanism/typed_service] owner:microservice-style · w0 · 7s
│   │   ├── layered-style-assessment.md            [decision] owner:layered-style · w0 · 6s
│   │   ├── local-first-assessment.md              [decision] owner:local-first-style · w0 · 6s
│   │   ├── microservices-tradeoff-assessment.md   [decision] owner:microservice-style · w0 · 6s
│   │   ├── modular-monolith-assessment.md         [decision] owner:modular-monolith-style · w0 · 6s
│   │   ├── observability-stack-matrix.md          [decision] owner:monitoring-selection · w0 · 6s
│   │   ├── pros-cons-breakdown.md                 [decision] owner:pros-cons-analysis · w0 · 6s
│   │   ├── queue-selection-report.md              [decision] owner:queue-selection · w0 · 6s
│   │   ├── read-write-model-separation-spec.md    [decision] owner:cqrs-style · w0 · 6s
│   │   ├── service-boundary-map.md                [overview] owner:microservice-style · w0 · 6s
│   │   ├── storage-selection-spec.md              [decision] owner:storage-selection · w0 · 6s
│   │   ├── tco-cost-model.md                      [decision] owner:cost-analysis · w0 · 6s
│   │   └── tech-benchmark-matrix.md               [decision] owner:technology-comparison · w0 · 6s
│   └── transition-architecture/  (2 pages)
│       ├── architecture-contracts-register.md     [artifact] owner:transition-migration-planning · w0 · 6s
│       └── baseline-target-gap-analysis.md        [decision] owner:transition-migration-planning · w0 · 6s
├── 04-risks/  (2 pages)
│   ├── cost-model.md                              [planning] owner:system-architect-agent · w1 · 6s
│   └── risk-and-debt-register.md                  [requirement] owner:system-architect-agent · w1 · 6s
├── 04-standards/  (4 pages)
│   ├── api-event-style-guide.md                   [api_contract/rest_openapi] owner:engineering-standards-conventions · w0 · 7s
│   ├── cloud-tagging-naming-standard.md           [artifact] owner:engineering-standards-conventions · w0 · 6s
│   ├── data-retention-policy.md                   [standard_entry] owner:retention-design · w0 · 6s
│   └── engineering-coding-standards.md            [artifact] owner:engineering-standards-conventions · w0 · 6s
├── 05-governance/  (1 page)
│   └── decisions/  (1 page)
│       └── 0000-deferred-register.md              [adr/madr] owner:system-architect-agent · w1 · 6s
├── 06-risks/  (7 pages)
│   ├── 3-year-tco-analysis-report.md              [decision] owner:tco-analysis · w0 · 6s
│   ├── architectural-risk-log.md                  [requirement] owner:risk-discovery · w0 · 6s
│   ├── infrastructure-capacity-model.md           [artifact] owner:capacity-planning-task · w0 · 6s
│   ├── iso-25010-maintainability-spec.md          [requirement] owner:maintainability-analysis · w0 · 6s
│   ├── risk-mitigation-plan.md                    [planning] owner:risk-discovery · w0 · 6s
│   ├── risk-mitigation-report.md                  [planning] owner:risk-analysis · w0 · 6s
│   └── scalability-limits-report.md               [requirement] owner:scalability-analysis · w0 · 6s
├── 07-governance/  (9 pages)
│   ├── decisions/  (2 pages)
│   │   ├── adr-markdown-document.md               [adr/madr] owner:adr-authoring · w0 · 6s
│   │   └── technical-rfc-document.md              [adr/madr] owner:rfc-authoring · w0 · 6s
│   ├── reviews/  (5 pages)
│   │   ├── architecture-review-report.md          [audit_report] owner:arch-review-task · w0 · 6s
│   │   ├── enterprise-architecture-policy.md      [standard_entry] owner:policy-definition · w0 · 6s
│   │   ├── quality-gate-pass-fail-audit.md        [audit_report] owner:checklist-validation · w0 · 6s
│   │   ├── regulatory-compliance-audit-report.md  [audit_report] owner:compliance-review · w0 · 6s
│   │   └── well-architected-audit-scorecard.md    [audit_report] owner:best-practice-audit · w0 · 6s
│   ├── architecture-evaluation-42030.md           [audit_report] owner:viewpoint-correspondence-governance · w0 · 6s
│   └── architecture-processes-42020.md            [artifact] owner:viewpoint-correspondence-governance · w0 · 6s
├── architecture.md                                [overview] owner:system-architect-agent · w1 · 6s
├── composition-root.md                            [mechanism/typed_service] owner:system-architect-agent · w1 · 7s
└── full-architecture-spec-document.md             [overview] owner:arch-spec-authoring · w0 · 6s
```

### `architecture/02-domains/` (2,805 pages)

#### Overview, Shared Contracts & Shared Kernel (37 pages)

```text
architecture/02-domains/
├── 00-overview/  (5 pages)
│   ├── business-capability-map.md               [overview] owner:capability-mapping · w0 · 6s
│   ├── context-map-diagram.md                   [diagram/c4_container] owner:context-mapping · w0 · 7s
│   ├── context-map.md                           [overview] owner:system-architect-agent · w2 · 6s
│   ├── domain-landscape.md                      [overview] owner:system-architect-agent · w2 · 6s
│   └── segments.md                              [overview] owner:system-architect-agent · w2 · 6s
├── _shared-contracts/  (31 pages)
│   ├── 00-core/  (1 page)
│   │   └── core-types-and-error-envelope.md     [data_entity/aggregate_invariants] owner:system-architect-agent · w2 · 7s
│   ├── 01-data/  (7 pages)
│   │   ├── constraint-specification.md          [data_entity/aggregate_invariants] owner:schema-design · w0 · 7s
│   │   ├── data-pipelines.md                    [data_pipeline/batch_dag] owner:system-architect-agent · w2 · 9s
│   │   ├── index-design-document.md             [data_entity/aggregate_invariants] owner:schema-design · w0 · 7s
│   │   ├── mdm-golden-record-spec.md            [artifact] owner:mdm-entity-resolution-design · w0 · 6s
│   │   ├── outbox-table-schema.md               [data_entity/aggregate_invariants] owner:outbox-design · w0 · 7s
│   │   ├── shared-data-entities.md              [data_entity/aggregate_invariants] owner:system-architect-agent · w2 · 7s
│   │   └── sql-ddl-nosql-schema-spec.md         [data_entity/aggregate_invariants] owner:schema-design · w0 · 7s
│   ├── 02-apis/  (9 pages)
│   │   ├── api-endpoint-catalog.md              [api_contract/rest_openapi] owner:rest-api-design · w0 · 7s
│   │   ├── api-filtering-spec.md                [api_contract/rest_openapi] owner:api-filtering-design · w0 · 7s
│   │   ├── api-rate-limit-quota-spec.md         [api_contract/rest_openapi] owner:api-rate-limit-quota-design · w0 · 7s
│   │   ├── api-versioning-policy.md             [api_contract/rest_openapi] owner:api-versioning-design · w0 · 7s
│   │   ├── cross-domain-api-contracts.md        [api_contract/rest_openapi] owner:system-architect-agent · w2 · 7s
│   │   ├── error-code-registry.md               [api_contract/rest_openapi] owner:rest-api-design · w0 · 7s
│   │   ├── idempotency-spec.md                  [api_contract/rest_openapi] owner:idempotency-design · w0 · 7s
│   │   ├── rfc-7807-error-spec.md               [api_contract/rest_openapi] owner:error-handling-design · w0 · 7s
│   │   └── webhook-architecture-spec.md         [api_contract/rest_openapi] owner:webhook-design · w0 · 7s
│   ├── 03-messages/  (1 page)
│   │   └── domain-events-and-messages.md        [event_message/cloud_events] owner:system-architect-agent · w2 · 7s
│   ├── 04-external/  (2 pages)
│   │   ├── external-provider-contracts.md       [api_contract/rest_openapi] owner:system-architect-agent · w2 · 7s
│   │   └── ipaas-cots-clean-core-spec.md        [mechanism/typed_service] owner:ipaas-eip-cots-integration · w0 · 7s
│   ├── 05-state-machines/  (2 pages)
│   │   ├── bitemporal-effective-dating-spec.md  [mechanism/typed_service] owner:bitemporal-effective-dating-design · w0 · 7s
│   │   └── cross-context-state-machines.md      [mechanism/typed_service] owner:system-architect-agent · w2 · 7s
│   ├── aggregate-boundary-spec.md               [data_entity/aggregate_invariants] owner:aggregate-design · w0 · 7s
│   ├── ddd-aggregate-model.md                   [data_entity/aggregate_invariants] owner:aggregate-design · w0 · 7s
│   ├── domain-entity-specification.md           [data_entity/aggregate_invariants] owner:entity-discovery · w0 · 7s
│   ├── domain-event-schema.md                   [event_message/cloud_events] owner:domain-event-design · w0 · 7s
│   ├── domain-state-machine-spec.md             [mechanism/typed_service] owner:workflow-design · w0 · 7s
│   ├── invariant-rules-documentation.md         [data_entity/aggregate_invariants] owner:aggregate-design · w0 · 7s
│   ├── repository-interface-spec.md             [api_contract/rest_openapi] owner:repository-design · w0 · 7s
│   ├── saga-orchestration-spec.md               [mechanism/typed_service] owner:saga-design · w0 · 7s
│   └── value-object-definitions.md              [data_entity/aggregate_invariants] owner:value-object-design · w0 · 7s
└── _shared-kernel/  (1 page)
    └── ubiquitous-language-glossary.md          [artifact] owner:ubiquitous-language-glossary · w0 · 6s
```

<details>
<summary><strong><code>architecture/02-domains/01-business/</code></strong> — 304 pages (6 domain skills × 8 bounded contexts)</summary>

Active skills: `business-architect`, `business-capability-architect`, `business-process-architect`, `enterprise-architect`, `solution-architect`, `value-stream-architect`

```text
architecture/02-domains/01-business/
├── clinical-care/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
├── consent-and-privacy/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
├── interoperability-and-platform-ops/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
├── organization-and-identity/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
├── patient-registry-mpi/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
├── revenue-cycle/  (38 pages)
│   ├── business-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
│   │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
│   │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
│   │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
│   │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
│   ├── business-capability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
│   │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
│   │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
│   │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
│   ├── business-process-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
│   │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
│   │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
│   │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
│   │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
│   ├── enterprise-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
│   │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
│   │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
│   │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
│   │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
│   ├── solution-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
│   │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
│   │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
│   │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
│   │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
│   │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
│   └── value-stream-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
│       ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
│       ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
│       ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
│       ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
└── scheduling-and-adt/  (38 pages)
    ├── business-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:business-architect · w4 · 6s
    │   ├── 11-bmm-outcomes.md         [overview] owner:business-architect · w4 · 6s
    │   ├── 12-biz-case-roi.md         [artifact] owner:business-architect · w4 · 6s
    │   ├── 13-operating-model.md      [diagram/c4_container] owner:business-architect · w4 · 7s
    │   ├── 20-kpi-scorecard.md        [verification/slo_oracle] owner:business-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:business-architect · w4 · 6s
    ├── business-capability-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:business-capability-architect · w4 · 6s
    │   ├── 11-capabilities.md         [overview] owner:business-capability-architect · w4 · 6s
    │   ├── 12-value-streams.md        [mechanism/typed_service] owner:business-capability-architect · w4 · 7s
    │   ├── 13-cap-tier-invest.md      [artifact] owner:business-capability-architect · w4 · 6s
    │   ├── 20-vst-handoff-ola.md      [requirement] owner:business-capability-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:business-capability-architect · w4 · 6s
    ├── business-process-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:business-process-architect · w4 · 6s
    │   ├── 11-bpmn-process-flow.md    [diagram/c4_container] owner:business-process-architect · w4 · 7s
    │   ├── 12-dmn-biz-rules.md        [mechanism/typed_service] owner:business-process-architect · w4 · 7s
    │   ├── 13-pcf-proc-taxonomy.md    [standard_entry] owner:business-process-architect · w4 · 6s
    │   ├── 20-proc-sla-controls.md    [audit_report] owner:business-process-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:business-process-architect · w4 · 6s
    ├── enterprise-architect/  (7 pages)
    │   ├── 00-overview.md             [overview] owner:enterprise-architect · w4 · 6s
    │   ├── 11-portfolio-roadmap.md    [planning] owner:enterprise-architect · w4 · 6s
    │   ├── 12-arb-review-charter.md   [decision] owner:enterprise-architect · w4 · 6s
    │   ├── 13-capability-heatmap.md   [overview] owner:enterprise-architect · w4 · 6s
    │   ├── 20-org-conway-bounds.md    [diagram/c4_container] owner:enterprise-architect · w4 · 7s
    │   ├── 21-std-exception-log.md    [artifact] owner:enterprise-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:enterprise-architect · w4 · 6s
    ├── solution-architect/  (7 pages)
    │   ├── 00-overview.md             [overview] owner:solution-architect · w4 · 6s
    │   ├── 11-context-view-scope.md   [viewpoint] owner:solution-architect · w4 · 6s
    │   ├── 12-integration-spine.md    [diagram/c4_container] owner:solution-architect · w4 · 7s
    │   ├── 13-nfr-tradeoff-matrix.md  [artifact] owner:solution-architect · w4 · 6s
    │   ├── 20-solution-adr-spine.md   [decision] owner:solution-architect · w4 · 6s
    │   ├── 21-delivery-wave-plan.md   [planning] owner:solution-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:solution-architect · w4 · 6s
    └── value-stream-architect/  (6 pages)
        ├── 00-overview.md             [overview] owner:value-stream-architect · w4 · 6s
        ├── 11-vsm-stages.md           [overview] owner:value-stream-architect · w4 · 6s
        ├── 12-bottleneck-wip.md       [mechanism/typed_service] owner:value-stream-architect · w4 · 7s
        ├── 13-vsm-service-bp.md       [diagram/c4_container] owner:value-stream-architect · w4 · 6s
        ├── 20-flow-efficiency.md      [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
        └── 99-fitness.md              [verification/slo_oracle] owner:value-stream-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/02-domain/</code></strong> — 432 pages (9 domain skills × 8 bounded contexts)</summary>

Active skills: `aggregate-architect`, `bounded-context-architect`, `context-mapping-architect`, `ddd-architect`, `domain-capability-architect`, `domain-event-architect`, `domain-model-architect`, `rule-engine-architect`, `workflow-architect`

```text
architecture/02-domains/02-domain/
├── clinical-care/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
├── consent-and-privacy/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
├── interoperability-and-platform-ops/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
├── organization-and-identity/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
├── patient-registry-mpi/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
├── revenue-cycle/  (54 pages)
│   ├── aggregate-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
│   │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
│   │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
│   │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
│   ├── bounded-context-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
│   │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
│   │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
│   │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
│   ├── context-mapping-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
│   │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
│   │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
│   │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
│   ├── ddd-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
│   │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
│   │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
│   │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
│   ├── domain-capability-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
│   │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
│   │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
│   │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
│   │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
│   ├── domain-event-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
│   │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
│   │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
│   │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
│   │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
│   ├── domain-model-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
│   │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
│   │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
│   │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
│   ├── rule-engine-architect/  (6 pages)
│   │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
│   │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
│   │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
│   │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
│   │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
│   └── workflow-architect/  (6 pages)
│       ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
│       ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
│       ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
│       ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
│       └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
└── scheduling-and-adt/  (54 pages)
    ├── aggregate-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:aggregate-architect · w4 · 6s
    │   ├── 11-agg-root-invar.md     [artifact] owner:aggregate-architect · w4 · 6s
    │   ├── 12-cmd-tx-scope.md       [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
    │   ├── 13-optimistic-lock.md    [mechanism/typed_service] owner:aggregate-architect · w4 · 7s
    │   ├── 20-agg-size-bounds.md    [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:aggregate-architect · w4 · 6s
    ├── bounded-context-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:bounded-context-architect · w4 · 6s
    │   ├── 11-ubiq-lexicon.md       [standard_entry] owner:bounded-context-architect · w4 · 6s
    │   ├── 12-ctx-boundaries.md     [overview] owner:bounded-context-architect · w4 · 6s
    │   ├── 13-model-isolation.md    [mechanism/typed_service] owner:bounded-context-architect · w4 · 7s
    │   ├── 20-ctx-team-align.md     [decision] owner:bounded-context-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:bounded-context-architect · w4 · 6s
    ├── context-mapping-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:context-mapping-architect · w4 · 6s
    │   ├── 11-ctx-rel-types.md      [overview] owner:context-mapping-architect · w4 · 6s
    │   ├── 12-acl-translators.md    [mechanism/typed_service] owner:context-mapping-architect · w4 · 7s
    │   ├── 13-ohs-published.md      [api_contract/rest_openapi] owner:context-mapping-architect · w4 · 7s
    │   ├── 20-upstream-drift.md     [artifact] owner:context-mapping-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:context-mapping-architect · w4 · 6s
    ├── ddd-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:ddd-architect · w4 · 6s
    │   ├── 11-subdomain-class.md    [overview] owner:ddd-architect · w4 · 6s
    │   ├── 12-ctx-map-graph.md      [diagram/c4_container] owner:ddd-architect · w4 · 7s
    │   ├── 13-distillation.md       [mechanism/typed_service] owner:ddd-architect · w4 · 7s
    │   ├── 20-anticorrupt-seams.md  [api_contract/rest_openapi] owner:ddd-architect · w4 · 7s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:ddd-architect · w4 · 6s
    ├── domain-capability-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:domain-capability-architect · w4 · 6s
    │   ├── 11-aggregates.md         [artifact] owner:domain-capability-architect · w4 · 6s
    │   ├── 12-domain-events.md      [event_message/cloud_events] owner:domain-capability-architect · w4 · 7s
    │   ├── 13-invariants.md         [mechanism/typed_service] owner:domain-capability-architect · w4 · 7s
    │   ├── 20-policies.md           [decision] owner:domain-capability-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-capability-architect · w4 · 6s
    ├── domain-event-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:domain-event-architect · w4 · 6s
    │   ├── 11-fact-event-cat.md     [event_message/cloud_events] owner:domain-event-architect · w4 · 7s
    │   ├── 12-cloudevents-env.md    [api_contract/rest_openapi] owner:domain-event-architect · w4 · 7s
    │   ├── 13-event-versioning.md   [mechanism/typed_service] owner:domain-event-architect · w4 · 7s
    │   ├── 20-outbox-dispatch.md    [runtime_scenario] owner:domain-event-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-event-architect · w4 · 6s
    ├── domain-model-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:domain-model-architect · w4 · 6s
    │   ├── 11-entity-value-obj.md   [data_entity/aggregate_invariants] owner:domain-model-architect · w4 · 7s
    │   ├── 12-domain-services.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
    │   ├── 13-state-lifecycle.md    [mechanism/typed_service] owner:domain-model-architect · w4 · 7s
    │   ├── 20-model-conformance.md  [test_strategy] owner:domain-model-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:domain-model-architect · w4 · 6s
    ├── rule-engine-architect/  (6 pages)
    │   ├── 00-overview.md           [overview] owner:rule-engine-architect · w4 · 6s
    │   ├── 11-dmn-decision-tbl.md   [mechanism/typed_service] owner:rule-engine-architect · w4 · 7s
    │   ├── 12-rule-precedence.md    [requirement] owner:rule-engine-architect · w4 · 6s
    │   ├── 13-explain-trace.md      [audit_report] owner:rule-engine-architect · w4 · 6s
    │   ├── 20-rule-release-sim.md   [test_strategy] owner:rule-engine-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:rule-engine-architect · w4 · 6s
    └── workflow-architect/  (6 pages)
        ├── 00-overview.md           [overview] owner:workflow-architect · w4 · 6s
        ├── 11-state-machine-fsm.md  [mechanism/typed_service] owner:workflow-architect · w4 · 7s
        ├── 12-saga-compensate.md    [runtime_scenario] owner:workflow-architect · w4 · 6s
        ├── 13-human-task-wait.md    [mechanism/typed_service] owner:workflow-architect · w4 · 7s
        ├── 20-workflow-timeout.md   [requirement] owner:workflow-architect · w4 · 6s
        └── 99-fitness.md            [verification/slo_oracle] owner:workflow-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/03-application/</code></strong> — 432 pages (8 domain skills × 8 bounded contexts)</summary>

Active skills: `api-architect`, `backend-service-architect`, `enterprise-integration-ipaas-architect`, `event-driven-architect`, `gateway-architect`, `integration-adapter-architect`, `notification-messaging-architect`, `workflow-orchestration-architect`

```text
architecture/02-domains/03-application/
├── clinical-care/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
├── consent-and-privacy/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
├── interoperability-and-platform-ops/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
├── organization-and-identity/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
├── patient-registry-mpi/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
├── revenue-cycle/  (54 pages)
│   ├── api-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
│   │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
│   │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
│   │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
│   │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
│   ├── backend-service-architect/  (8 pages)
│   │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
│   │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
│   │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
│   │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
│   │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
│   ├── enterprise-integration-ipaas-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
│   ├── event-driven-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
│   │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
│   │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
│   │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
│   │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
│   ├── gateway-architect/  (6 pages)
│   │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
│   │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
│   │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
│   │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
│   │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
│   ├── integration-adapter-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
│   │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
│   ├── notification-messaging-architect/  (7 pages)
│   │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
│   │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
│   │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
│   │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
│   └── workflow-orchestration-architect/  (6 pages)
│       ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
│       ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
│       ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
│       └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
└── scheduling-and-adt/  (54 pages)
    ├── api-architect/  (7 pages)
    │   ├── 00-overview.md            [overview] owner:api-architect · w4 · 6s
    │   ├── 11-openapi-contract.md    [api_contract/rest_openapi] owner:api-architect · w4 · 7s
    │   ├── 12-api-auth-scopes.md     [mechanism/typed_service] owner:api-architect · w4 · 7s
    │   ├── 13-rate-quota-burst.md    [requirement] owner:api-architect · w4 · 6s
    │   ├── 20-schema-version-evo.md  [decision] owner:api-architect · w4 · 6s
    │   ├── 21-gateway-cap-plan.md    [mechanism/typed_service] owner:api-architect · w4 · 7s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:api-architect · w4 · 6s
    ├── backend-service-architect/  (8 pages)
    │   ├── 00-overview.md            [overview] owner:backend-service-architect · w4 · 6s
    │   ├── 11-api.md                 [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
    │   ├── 12-events.md              [event_message/cloud_events] owner:backend-service-architect · w4 · 7s
    │   ├── 13-clients.md             [api_contract/rest_openapi] owner:backend-service-architect · w4 · 7s
    │   ├── 14-data.md                [artifact] owner:backend-service-architect · w4 · 6s
    │   ├── 20-security.md            [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
    │   ├── 21-observability.md       [mechanism/typed_service] owner:backend-service-architect · w4 · 7s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:backend-service-architect · w4 · 6s
    ├── enterprise-integration-ipaas-architect/  (6 pages)
    │   ├── 00-overview.md            [overview] owner:enterprise-integration-ipaas-architect · w4 · 6s
    │   ├── 11-cots-cleancore.md      [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
    │   ├── 12-ipaas-eip-flows.md     [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 6s
    │   ├── 13-canonical-mapping.md   [artifact] owner:enterprise-integration-ipaas-architect · w4 · 6s
    │   ├── 20-cots-upgrade-drift.md  [mechanism/typed_service] owner:enterprise-integration-ipaas-architect · w4 · 7s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:enterprise-integration-ipaas-architect · w4 · 6s
    ├── event-driven-architect/  (7 pages)
    │   ├── 00-overview.md            [overview] owner:event-driven-architect · w4 · 6s
    │   ├── 11-asyncapi-contracts.md  [event_message/cloud_events] owner:event-driven-architect · w4 · 7s
    │   ├── 12-part-key-order.md      [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
    │   ├── 13-saga-compensations.md  [runtime_scenario] owner:event-driven-architect · w4 · 6s
    │   ├── 20-idempotent-inbox.md    [requirement] owner:event-driven-architect · w4 · 6s
    │   ├── 21-dlq-poison-triage.md   [mechanism/typed_service] owner:event-driven-architect · w4 · 7s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:event-driven-architect · w4 · 6s
    ├── gateway-architect/  (6 pages)
    │   ├── 00-overview.md            [overview] owner:gateway-architect · w4 · 6s
    │   ├── 11-ingress-routes.md      [api_contract/rest_openapi] owner:gateway-architect · w4 · 7s
    │   ├── 12-gw-rate-limits.md      [requirement] owner:gateway-architect · w4 · 6s
    │   ├── 13-gw-tls-oidc.md         [mechanism/typed_service] owner:gateway-architect · w4 · 6s
    │   ├── 20-gw-capacity.md         [artifact] owner:gateway-architect · w4 · 6s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:gateway-architect · w4 · 6s
    ├── integration-adapter-architect/  (7 pages)
    │   ├── 00-overview.md            [overview] owner:integration-adapter-architect · w4 · 6s
    │   ├── 11-provider-contract.md   [api_contract/rest_openapi] owner:integration-adapter-architect · w4 · 7s
    │   ├── 12-translation.md         [artifact] owner:integration-adapter-architect · w4 · 6s
    │   ├── 13-failure-mapping.md     [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
    │   ├── 20-credentials.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
    │   ├── 21-idempotency.md         [mechanism/typed_service] owner:integration-adapter-architect · w4 · 7s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:integration-adapter-architect · w4 · 6s
    ├── notification-messaging-architect/  (7 pages)
    │   ├── 00-overview.md            [overview] owner:notification-messaging-architect · w4 · 6s
    │   ├── 11-broker-ingress.md      [diagram/c4_container] owner:notification-messaging-architect · w4 · 7s
    │   ├── 12-routing-ratelimit.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
    │   ├── 13-dlq-replay.md          [mechanism/typed_service] owner:notification-messaging-architect · w4 · 7s
    │   ├── 20-delivery-semantics.md  [event_message/cloud_events] owner:notification-messaging-architect · w4 · 7s
    │   ├── 21-schema-governance.md   [mechanism/typed_service] owner:notification-messaging-architect · w4 · 6s
    │   └── 99-fitness.md             [verification/slo_oracle] owner:notification-messaging-architect · w4 · 6s
    └── workflow-orchestration-architect/  (6 pages)
        ├── 00-overview.md            [overview] owner:workflow-orchestration-architect · w4 · 6s
        ├── 11-dag-execution.md       [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
        ├── 12-durable-replay.md      [runtime_scenario] owner:workflow-orchestration-architect · w4 · 6s
        ├── 13-activity-retry.md      [mechanism/typed_service] owner:workflow-orchestration-architect · w4 · 7s
        ├── 20-signal-timers.md       [event_message/cloud_events] owner:workflow-orchestration-architect · w4 · 7s
        └── 99-fitness.md             [verification/slo_oracle] owner:workflow-orchestration-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/05-data/</code></strong> — 104 pages (2 domain skills × 8 bounded contexts)</summary>

Active skills: `database-architect`, `master-data-architect`

```text
architecture/02-domains/05-data/
├── clinical-care/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
├── consent-and-privacy/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
├── interoperability-and-platform-ops/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
├── organization-and-identity/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
├── patient-registry-mpi/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
├── revenue-cycle/  (13 pages)
│   ├── database-architect/  (7 pages)
│   │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
│   │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
│   │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
│   │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
│   │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
│   └── master-data-architect/  (6 pages)
│       ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
│       ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
│       ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
│       ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
│       └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
└── scheduling-and-adt/  (13 pages)
    ├── database-architect/  (7 pages)
    │   ├── 00-overview.md                 [overview] owner:database-architect · w4 · 6s
    │   ├── 11-schema-normal-forms.md      [data_entity/aggregate_invariants] owner:database-architect · w4 · 7s
    │   ├── 12-indexing-partitioning.md    [mechanism/typed_service] owner:database-architect · w4 · 7s
    │   ├── 13-tx-isolation-locks.md       [requirement] owner:database-architect · w4 · 6s
    │   ├── 20-query-plan-tuning.md        [mechanism/typed_service] owner:database-architect · w4 · 7s
    │   ├── 21-connection-pooling.md       [mechanism/typed_service] owner:database-architect · w4 · 7s
    │   └── 99-fitness.md                  [verification/slo_oracle] owner:database-architect · w4 · 6s
    └── master-data-architect/  (6 pages)
        ├── 00-overview.md                 [overview] owner:master-data-architect · w4 · 6s
        ├── 11-golden-record-schema.md     [data_entity/aggregate_invariants] owner:master-data-architect · w4 · 7s
        ├── 12-entity-resolution-match.md  [mechanism/typed_service] owner:master-data-architect · w4 · 7s
        ├── 13-survivorship-rules.md       [mechanism/typed_service] owner:master-data-architect · w4 · 7s
        ├── 20-stewardship-syndication.md  [overview] owner:master-data-architect · w4 · 6s
        └── 99-fitness.md                  [verification/slo_oracle] owner:master-data-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/06-infrastructure/</code></strong> — 168 pages (3 domain skills × 8 bounded contexts)</summary>

Active skills: `cloud-architect`, `infra-platform-architect`, `storage-architect`

```text
architecture/02-domains/06-infrastructure/
├── clinical-care/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
├── consent-and-privacy/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
├── interoperability-and-platform-ops/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
├── organization-and-identity/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
├── patient-registry-mpi/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
├── revenue-cycle/  (21 pages)
│   ├── cloud-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
│   │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
│   │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
│   │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
│   ├── infra-platform-architect/  (7 pages)
│   │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
│   │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
│   │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
│   │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
│   │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
│   └── storage-architect/  (7 pages)
│       ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
│       ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
│       ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
│       └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
└── scheduling-and-adt/  (21 pages)
    ├── cloud-architect/  (7 pages)
    │   ├── 00-overview.md           [overview] owner:cloud-architect · w4 · 6s
    │   ├── 11-region-az-plan.md     [diagram/c4_container] owner:cloud-architect · w4 · 7s
    │   ├── 12-subnet-cidr.md        [artifact] owner:cloud-architect · w4 · 6s
    │   ├── 13-nat-egress-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
    │   ├── 20-compute-rights.md     [artifact] owner:cloud-architect · w4 · 6s
    │   ├── 21-transit-gw-map.md     [mechanism/typed_service] owner:cloud-architect · w4 · 7s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:cloud-architect · w4 · 6s
    ├── infra-platform-architect/  (7 pages)
    │   ├── 00-overview.md           [overview] owner:infra-platform-architect · w4 · 6s
    │   ├── 11-topology.md           [diagram/c4_container] owner:infra-platform-architect · w4 · 7s
    │   ├── 12-provisioning.md       [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
    │   ├── 13-networking.md         [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
    │   ├── 20-infra-secrets.md      [mechanism/typed_service] owner:infra-platform-architect · w4 · 7s
    │   ├── 21-cost.md               [artifact] owner:infra-platform-architect · w4 · 6s
    │   └── 99-fitness.md            [verification/slo_oracle] owner:infra-platform-architect · w4 · 6s
    └── storage-architect/  (7 pages)
        ├── 00-overview.md           [overview] owner:storage-architect · w4 · 6s
        ├── 11-storage-class.md      [data_entity/aggregate_invariants] owner:storage-architect · w4 · 7s
        ├── 12-presigned-access.md   [mechanism/typed_service] owner:storage-architect · w4 · 7s
        ├── 13-quota.md              [mechanism/typed_service] owner:storage-architect · w4 · 7s
        ├── 20-storage-lifecycle.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
        ├── 21-storage-retention.md  [mechanism/typed_service] owner:storage-architect · w4 · 7s
        └── 99-fitness.md            [verification/slo_oracle] owner:storage-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/07-security/</code></strong> — 480 pages (9 domain skills × 8 bounded contexts)</summary>

Active skills: `application-security-architect`, `cloud-security-architect`, `identity-access-architect`, `key-management-architect`, `network-security-architect`, `secret-management-architect`, `security-architect`, `threat-modeling-architect`, `zero-trust-architect`

```text
architecture/02-domains/07-security/
├── clinical-care/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
├── consent-and-privacy/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
├── interoperability-and-platform-ops/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
├── organization-and-identity/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
├── patient-registry-mpi/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
├── revenue-cycle/  (60 pages)
│   ├── application-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
│   │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
│   │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
│   │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
│   │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
│   │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
│   ├── cloud-security-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
│   │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
│   │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
│   ├── identity-access-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
│   │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
│   │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
│   │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
│   │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
│   ├── key-management-architect/  (7 pages)
│   │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
│   │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
│   │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
│   │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
│   │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
│   ├── network-security-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
│   │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
│   │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
│   │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
│   ├── secret-management-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
│   │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
│   │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
│   │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
│   │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
│   ├── security-architect/  (8 pages)
│   │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
│   │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
│   ├── threat-modeling-architect/  (6 pages)
│   │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
│   │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
│   │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
│   └── zero-trust-architect/  (7 pages)
│       ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
│       ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
│       ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
│       ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
│       ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
│       ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
│       └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
└── scheduling-and-adt/  (60 pages)
    ├── application-security-architect/  (7 pages)
    │   ├── 00-overview.md              [overview] owner:application-security-architect · w4 · 6s
    │   ├── 11-stride-attack-surf.md    [mechanism/typed_service] owner:application-security-architect · w4 · 6s
    │   ├── 12-input-ssrf-sanitize.md   [requirement] owner:application-security-architect · w4 · 6s
    │   ├── 13-authz-object-check.md    [mechanism/typed_service] owner:application-security-architect · w4 · 7s
    │   ├── 20-sast-dast-gate-spec.md   [test_strategy] owner:application-security-architect · w4 · 6s
    │   ├── 21-sec-bug-remediate.md     [artifact] owner:application-security-architect · w4 · 6s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:application-security-architect · w4 · 6s
    ├── cloud-security-architect/  (7 pages)
    │   ├── 00-overview.md              [overview] owner:cloud-security-architect · w4 · 6s
    │   ├── 11-org-scp-guardrails.md    [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
    │   ├── 12-workload-identity.md     [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
    │   ├── 13-cspm-cnapp-posture.md    [audit_report] owner:cloud-security-architect · w4 · 6s
    │   ├── 20-ebpf-runtime-defense.md  [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
    │   ├── 21-blast-radius.md          [mechanism/typed_service] owner:cloud-security-architect · w4 · 7s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:cloud-security-architect · w4 · 6s
    ├── identity-access-architect/  (6 pages)
    │   ├── 00-overview.md              [overview] owner:identity-access-architect · w4 · 6s
    │   ├── 11-oidc-saml-fed.md         [api_contract/rest_openapi] owner:identity-access-architect · w4 · 7s
    │   ├── 12-rebac-abac-pol.md        [mechanism/typed_service] owner:identity-access-architect · w4 · 6s
    │   ├── 13-scim-iga-prov.md         [mechanism/typed_service] owner:identity-access-architect · w4 · 7s
    │   ├── 20-pam-jit-grant.md         [runtime_scenario] owner:identity-access-architect · w4 · 6s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:identity-access-architect · w4 · 6s
    ├── key-management-architect/  (7 pages)
    │   ├── 00-overview.md              [overview] owner:key-management-architect · w4 · 6s
    │   ├── 11-kms-hsm-hierarchy.md     [artifact] owner:key-management-architect · w4 · 7s
    │   ├── 12-envelope-byok-hyok.md    [mechanism/typed_service] owner:key-management-architect · w4 · 7s
    │   ├── 13-cbom-pqc-agility.md      [artifact] owner:key-management-architect · w4 · 6s
    │   ├── 20-dynamic-secrets.md       [mechanism/typed_service] owner:key-management-architect · w4 · 7s
    │   ├── 21-pki-revocation.md        [mechanism/typed_service] owner:key-management-architect · w4 · 6s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:key-management-architect · w4 · 6s
    ├── network-security-architect/  (6 pages)
    │   ├── 00-overview.md              [overview] owner:network-security-architect · w4 · 6s
    │   ├── 11-zone-microseg.md         [diagram/c4_container] owner:network-security-architect · w4 · 7s
    │   ├── 12-waf-ddos-shield.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
    │   ├── 13-egress-firewall.md       [mechanism/typed_service] owner:network-security-architect · w4 · 6s
    │   ├── 20-netflow-detect.md        [mechanism/typed_service] owner:network-security-architect · w4 · 7s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:network-security-architect · w4 · 6s
    ├── secret-management-architect/  (6 pages)
    │   ├── 00-overview.md              [overview] owner:secret-management-architect · w4 · 6s
    │   ├── 11-vault-namespaces.md      [mechanism/typed_service] owner:secret-management-architect · w4 · 6s
    │   ├── 12-lease-rotation.md        [runtime_scenario] owner:secret-management-architect · w4 · 6s
    │   ├── 13-workload-attest.md       [mechanism/typed_service] owner:secret-management-architect · w4 · 7s
    │   ├── 20-secret-scan-gate.md      [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:secret-management-architect · w4 · 6s
    ├── security-architect/  (8 pages)
    │   ├── 00-overview.md              [overview] owner:security-architect · w4 · 6s
    │   ├── 11-authn.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
    │   ├── 12-authz.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
    │   ├── 13-session.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
    │   ├── 14-crypto.md                [mechanism/typed_service] owner:security-architect · w4 · 7s
    │   ├── 20-secrets.md               [mechanism/typed_service] owner:security-architect · w4 · 7s
    │   ├── 21-audit.md                 [mechanism/typed_service] owner:security-architect · w4 · 7s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:security-architect · w4 · 6s
    ├── threat-modeling-architect/  (6 pages)
    │   ├── 00-overview.md              [overview] owner:threat-modeling-architect · w4 · 6s
    │   ├── 11-trust-boundaries.md      [diagram/c4_container] owner:threat-modeling-architect · w4 · 7s
    │   ├── 12-stride-dfds.md           [mechanism/typed_service] owner:threat-modeling-architect · w4 · 6s
    │   ├── 13-mitigation-map.md        [artifact] owner:threat-modeling-architect · w4 · 6s
    │   ├── 20-threat-drift-rev.md      [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
    │   └── 99-fitness.md               [verification/slo_oracle] owner:threat-modeling-architect · w4 · 6s
    └── zero-trust-architect/  (7 pages)
        ├── 00-overview.md              [overview] owner:zero-trust-architect · w4 · 6s
        ├── 11-pdp-pep-enforcement.md   [mechanism/typed_service] owner:zero-trust-architect · w4 · 7s
        ├── 12-continuous-auth-ctx.md   [requirement] owner:zero-trust-architect · w4 · 6s
        ├── 13-microseg-policy-map.md   [diagram/c4_container] owner:zero-trust-architect · w4 · 7s
        ├── 20-pii-data-lineage.md      [artifact] owner:zero-trust-architect · w4 · 6s
        ├── 21-control-attest-map.md    [audit_report] owner:zero-trust-architect · w4 · 6s
        └── 99-fitness.md               [verification/slo_oracle] owner:zero-trust-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/08-quality-attribute/</code></strong> — 408 pages (8 domain skills × 8 bounded contexts)</summary>

Active skills: `availability-architect`, `capacity-planning-architect`, `disaster-recovery-architect`, `observability-architect`, `performance-architect`, `reliability-architect`, `resilience-architect`, `scalability-architect`

```text
architecture/02-domains/08-quality-attribute/
├── clinical-care/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
├── consent-and-privacy/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
├── interoperability-and-platform-ops/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
├── organization-and-identity/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
├── patient-registry-mpi/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
├── revenue-cycle/  (51 pages)
│   ├── availability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
│   │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
│   │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
│   │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
│   │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
│   ├── capacity-planning-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
│   │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
│   ├── disaster-recovery-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
│   │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
│   ├── observability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
│   │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
│   │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
│   │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
│   ├── performance-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
│   │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
│   │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
│   │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
│   │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
│   ├── reliability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
│   │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
│   │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
│   ├── resilience-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
│   │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
│   │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
│   │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
│   │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
│   │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
│   └── scalability-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
│       ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
│       ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
│       ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
│       ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
└── scheduling-and-adt/  (51 pages)
    ├── availability-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:availability-architect · w4 · 6s
    │   ├── 11-rto-rpo.md              [reliability_slo_policy] owner:availability-architect · w4 · 6s
    │   ├── 12-failover.md             [runtime_scenario] owner:availability-architect · w4 · 6s
    │   ├── 13-quorum.md               [mechanism/typed_service] owner:availability-architect · w4 · 7s
    │   ├── 20-ha-drill.md             [verification/slo_oracle] owner:availability-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:availability-architect · w4 · 6s
    ├── capacity-planning-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:capacity-planning-architect · w4 · 6s
    │   ├── 11-demand-fcst.md          [artifact] owner:capacity-planning-architect · w4 · 6s
    │   ├── 12-headroom-cap.md         [artifact] owner:capacity-planning-architect · w4 · 6s
    │   ├── 13-saturation.md           [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
    │   ├── 20-elastic-cap.md          [mechanism/typed_service] owner:capacity-planning-architect · w4 · 7s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:capacity-planning-architect · w4 · 6s
    ├── disaster-recovery-architect/  (7 pages)
    │   ├── 00-overview.md             [overview] owner:disaster-recovery-architect · w4 · 6s
    │   ├── 11-bia-rpo-rto.md          [requirement] owner:disaster-recovery-architect · w4 · 6s
    │   ├── 12-fail-runbook.md         [runtime_scenario] owner:disaster-recovery-architect · w4 · 6s
    │   ├── 13-dr-verify.md            [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
    │   ├── 20-cap-model.md            [artifact] owner:disaster-recovery-architect · w4 · 6s
    │   ├── 21-surge-scale.md          [mechanism/typed_service] owner:disaster-recovery-architect · w4 · 7s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:disaster-recovery-architect · w4 · 6s
    ├── observability-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:observability-architect · w4 · 6s
    │   ├── 11-signals.md              [event_message/cloud_events] owner:observability-architect · w4 · 7s
    │   ├── 12-slo.md                  [requirement] owner:observability-architect · w4 · 6s
    │   ├── 20-alerting.md             [mechanism/typed_service] owner:observability-architect · w4 · 7s
    │   ├── 21-telemetry-retention.md  [mechanism/typed_service] owner:observability-architect · w4 · 7s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:observability-architect · w4 · 6s
    ├── performance-architect/  (7 pages)
    │   ├── 00-overview.md             [overview] owner:performance-architect · w4 · 6s
    │   ├── 11-latency-slo.md          [requirement] owner:performance-architect · w4 · 6s
    │   ├── 12-scale-cap.md            [artifact] owner:performance-architect · w4 · 6s
    │   ├── 13-load-soak.md            [test_strategy] owner:performance-architect · w4 · 6s
    │   ├── 20-bottlenecks.md          [mechanism/typed_service] owner:performance-architect · w4 · 7s
    │   ├── 21-backpressure.md         [mechanism/typed_service] owner:performance-architect · w4 · 7s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:performance-architect · w4 · 6s
    ├── reliability-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:reliability-architect · w4 · 6s
    │   ├── 11-test-levels.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
    │   ├── 12-performance.md          [mechanism/typed_service] owner:reliability-architect · w4 · 7s
    │   ├── 13-resilience-drills.md    [mechanism/typed_service] owner:reliability-architect · w4 · 7s
    │   ├── 20-quality-gates.md        [test_strategy] owner:reliability-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:reliability-architect · w4 · 6s
    ├── resilience-architect/  (7 pages)
    │   ├── 00-overview.md             [overview] owner:resilience-architect · w4 · 6s
    │   ├── 11-quorum-spec.md          [requirement] owner:resilience-architect · w4 · 6s
    │   ├── 12-cell-split.md           [mechanism/typed_service] owner:resilience-architect · w4 · 7s
    │   ├── 13-load-shed.md            [runtime_scenario] owner:resilience-architect · w4 · 6s
    │   ├── 20-chaos-plan.md           [test_strategy] owner:resilience-architect · w4 · 6s
    │   ├── 21-carbon-cap.md           [artifact] owner:resilience-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:resilience-architect · w4 · 6s
    └── scalability-architect/  (6 pages)
        ├── 00-overview.md             [overview] owner:scalability-architect · w4 · 6s
        ├── 11-shard-key.md            [data_entity/aggregate_invariants] owner:scalability-architect · w4 · 7s
        ├── 12-scale-unit.md           [overview] owner:scalability-architect · w4 · 6s
        ├── 13-autoscale.md            [mechanism/typed_service] owner:scalability-architect · w4 · 7s
        ├── 20-scale-test.md           [test_strategy] owner:scalability-architect · w4 · 6s
        └── 99-fitness.md              [verification/slo_oracle] owner:scalability-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/09-delivery/</code></strong> — 344 pages (7 domain skills × 8 bounded contexts)</summary>

Active skills: `deployment-architect`, `migration-architect`, `modernization-architect`, `operability-architect`, `release-architect`, `sre-architect`, `testing-architect`

```text
architecture/02-domains/09-delivery/
├── clinical-care/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
├── consent-and-privacy/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
├── interoperability-and-platform-ops/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
├── organization-and-identity/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
├── patient-registry-mpi/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
├── revenue-cycle/  (43 pages)
│   ├── deployment-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
│   │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
│   │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
│   │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
│   ├── migration-architect/  (7 pages)
│   │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
│   │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
│   │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
│   │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
│   │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
│   │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
│   ├── modernization-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
│   │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
│   │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
│   │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
│   ├── operability-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
│   │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
│   │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
│   │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
│   ├── release-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
│   │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
│   │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
│   │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
│   │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
│   ├── sre-architect/  (6 pages)
│   │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
│   │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
│   │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
│   │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
│   │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
│   └── testing-architect/  (6 pages)
│       ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
│       ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
│       ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
│       ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
│       └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
└── scheduling-and-adt/  (43 pages)
    ├── deployment-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:deployment-architect · w4 · 6s
    │   ├── 11-pipeline.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
    │   ├── 12-environments.md         [artifact] owner:deployment-architect · w4 · 6s
    │   ├── 13-release-strategy.md     [decision] owner:deployment-architect · w4 · 6s
    │   ├── 20-rollback.md             [mechanism/typed_service] owner:deployment-architect · w4 · 7s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:deployment-architect · w4 · 6s
    ├── migration-architect/  (7 pages)
    │   ├── 00-overview.md             [overview] owner:migration-architect · w4 · 6s
    │   ├── 11-strangler-cutover.md    [planning] owner:migration-architect · w4 · 6s
    │   ├── 12-dual-write-parity.md    [mechanism/typed_service] owner:migration-architect · w4 · 7s
    │   ├── 13-release-smoke-probe.md  [test_strategy] owner:migration-architect · w4 · 6s
    │   ├── 20-toil-runbook-index.md   [runtime_scenario] owner:migration-architect · w4 · 6s
    │   ├── 21-sre-oncall-handoff.md   [artifact] owner:migration-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:migration-architect · w4 · 6s
    ├── modernization-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:modernization-architect · w4 · 6s
    │   ├── 11-strangler-seams.md      [planning] owner:modernization-architect · w4 · 6s
    │   ├── 12-anti-corrupt-gw.md      [mechanism/typed_service] owner:modernization-architect · w4 · 7s
    │   ├── 13-wave-roadmap.md         [planning] owner:modernization-architect · w4 · 6s
    │   ├── 20-decom-sunset.md         [mechanism/typed_service] owner:modernization-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:modernization-architect · w4 · 6s
    ├── operability-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:operability-architect · w4 · 6s
    │   ├── 11-operator-runbook.md     [runtime_scenario] owner:operability-architect · w4 · 6s
    │   ├── 12-diag-telemetry.md       [mechanism/typed_service] owner:operability-architect · w4 · 7s
    │   ├── 13-config-safe-chg.md      [verification/slo_oracle] owner:operability-architect · w4 · 6s
    │   ├── 20-support-tiering.md      [requirement] owner:operability-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:operability-architect · w4 · 6s
    ├── release-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:release-architect · w4 · 6s
    │   ├── 11-release-manifest.md     [artifact] owner:release-architect · w4 · 6s
    │   ├── 12-slsa-provenance.md      [supply_chain_dossier] owner:release-architect · w4 · 6s
    │   ├── 13-release-gates.md        [verification/slo_oracle] owner:release-architect · w4 · 6s
    │   ├── 20-freeze-cutover.md       [planning] owner:release-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:release-architect · w4 · 6s
    ├── sre-architect/  (6 pages)
    │   ├── 00-overview.md             [overview] owner:sre-architect · w4 · 6s
    │   ├── 11-openslo-budgets.md      [reliability_slo_policy] owner:sre-architect · w4 · 6s
    │   ├── 12-toil-ceilings.md        [artifact] owner:sre-architect · w4 · 6s
    │   ├── 13-incident-coe.md         [audit_report] owner:sre-architect · w4 · 6s
    │   ├── 20-orr-readiness.md        [verification/slo_oracle] owner:sre-architect · w4 · 6s
    │   └── 99-fitness.md              [verification/slo_oracle] owner:sre-architect · w4 · 6s
    └── testing-architect/  (6 pages)
        ├── 00-overview.md             [overview] owner:testing-architect · w4 · 6s
        ├── 11-iso29119-strat.md       [test_strategy] owner:testing-architect · w4 · 6s
        ├── 12-contract-tests.md       [test_strategy] owner:testing-architect · w4 · 6s
        ├── 13-synth-test-data.md      [artifact] owner:testing-architect · w4 · 6s
        ├── 20-flake-oracle.md         [verification/slo_oracle] owner:testing-architect · w4 · 6s
        └── 99-fitness.md              [verification/slo_oracle] owner:testing-architect · w4 · 6s
```

</details>

<details>
<summary><strong><code>architecture/02-domains/10-documentation/</code></strong> — 96 pages (2 domain skills × 8 bounded contexts)</summary>

Active skills: `architecture-decision-architect`, `specification-architect`

```text
architecture/02-domains/10-documentation/
├── clinical-care/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
├── consent-and-privacy/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
├── diagnostics-and-pharmacy/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
├── interoperability-and-platform-ops/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
├── organization-and-identity/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
├── patient-registry-mpi/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
├── revenue-cycle/  (12 pages)
│   ├── architecture-decision-architect/  (6 pages)
│   │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
│   │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
│   │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
│   └── specification-architect/  (6 pages)
│       ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
│       ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
│       ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
│       ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
│       ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
│       └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
└── scheduling-and-adt/  (12 pages)
    ├── architecture-decision-architect/  (6 pages)
    │   ├── 00-overview.md        [overview] owner:architecture-decision-architect · w4 · 6s
    │   ├── 11-adr-lifecycle.md   [decision] owner:architecture-decision-architect · w4 · 6s
    │   ├── 12-adr-authority.md   [decision] owner:architecture-decision-architect · w4 · 6s
    │   ├── 13-adr-supersede.md   [decision] owner:architecture-decision-architect · w4 · 6s
    │   ├── 20-adr-compliance.md  [audit_report] owner:architecture-decision-architect · w4 · 6s
    │   └── 99-fitness.md         [verification/slo_oracle] owner:architecture-decision-architect · w4 · 6s
    └── specification-architect/  (6 pages)
        ├── 00-overview.md        [overview] owner:specification-architect · w4 · 6s
        ├── 11-rfc2119-norm.md    [requirement] owner:specification-architect · w4 · 6s
        ├── 12-schema-binding.md  [api_contract/rest_openapi] owner:specification-architect · w4 · 7s
        ├── 13-conformance-id.md  [test_strategy] owner:specification-architect · w4 · 6s
        ├── 20-spec-semver.md     [standard_entry] owner:specification-architect · w4 · 6s
        └── 99-fitness.md         [verification/slo_oracle] owner:specification-architect · w4 · 6s
```

</details>

### `architecture/03-cross-cutting/` (55 pages)

```text
architecture/03-cross-cutting/
├── 01-mechanisms/  (27 pages)
│   ├── alerting-policy-spec.md                [mechanism/typed_service] owner:alerting-design · w0 · 7s
│   ├── async-worker-architecture-spec.md      [mechanism/typed_service] owner:async-design · w0 · 7s
│   ├── autoscaling-configuration-spec.md      [mechanism/typed_service] owner:autoscaling-design · w0 · 7s
│   ├── bulkhead-spec.md                       [mechanism/typed_service] owner:bulkhead-design · w0 · 7s
│   ├── burn-rate-alert-rules.md               [mechanism/typed_service] owner:sli-slo-design · w0 · 7s
│   ├── cache-key-design-document.md           [mechanism/typed_service] owner:caching-design · w0 · 7s
│   ├── caching-strategy-spec.md               [mechanism/typed_service] owner:caching-design · w0 · 7s
│   ├── concurrency-control-spec.md            [mechanism/typed_service] owner:concurrency-design · w0 · 7s
│   ├── database-indexing-spec.md              [mechanism/typed_service] owner:indexing-design · w0 · 7s
│   ├── db-backup-plan.md                      [mechanism/typed_service] owner:backup-design · w0 · 7s
│   ├── db-replication-spec.md                 [mechanism/typed_service] owner:replication-design · w0 · 7s
│   ├── distributed-tracing-spec.md            [mechanism/typed_service] owner:traces-design · w0 · 7s
│   ├── durable-execution-workflow-spec.md     [mechanism/typed_service] owner:durable-execution-workflow-design · w0 · 7s
│   ├── eviction-policy-spec.md                [mechanism/typed_service] owner:caching-design · w0 · 7s
│   ├── load-balancing-architecture-spec.md    [mechanism/typed_service] owner:load-balancing-design · w0 · 7s
│   ├── omnichannel-notification-spec.md       [mechanism/typed_service] owner:omnichannel-notification-design · w0 · 7s
│   ├── otel-telemetry-pipeline-spec.md        [mechanism/typed_service] owner:otel-telemetry-pipeline-governance · w0 · 7s
│   ├── prometheus-metrics-spec.md             [mechanism/typed_service] owner:metrics-design · w0 · 7s
│   ├── queue-performance-spec.md              [mechanism/typed_service] owner:queue-performance-design · w0 · 7s
│   ├── relay-process-design.md                [mechanism/typed_service] owner:outbox-design · w0 · 7s
│   ├── resilience-and-idempotency.md          [mechanism/typed_service] owner:system-architect-agent · w5 · 7s
│   ├── runtime-config-management-spec.md      [mechanism/typed_service] owner:runtime-config-management-design · w0 · 7s
│   ├── sampling-strategy-doc.md               [mechanism/typed_service] owner:traces-design · w0 · 7s
│   ├── stream-processing-topology-spec.md     [mechanism/typed_service] owner:stream-processing-topology · w0 · 7s
│   ├── structured-logging-spec.md             [mechanism/typed_service] owner:logging-design · w0 · 7s
│   ├── transactional-inbox-spec.md            [mechanism/typed_service] owner:inbox-design · w0 · 7s
│   └── transactional-outbox-spec.md           [mechanism/typed_service] owner:outbox-design · w0 · 7s
├── 02-security/  (15 pages)
│   ├── abac-policy-specification.md           [mechanism/typed_service] owner:abac-design · w0 · 7s
│   ├── api-security-middleware-spec.md        [mechanism/typed_service] owner:api-auth-design · w0 · 7s
│   ├── audit-logging-specification.md         [mechanism/typed_service] owner:audit-logging-design · w0 · 7s
│   ├── data-classification-and-retention.md   [data_classification] owner:system-architect-agent · w5 · 9s
│   ├── data-encryption-spec.md                [mechanism/typed_service] owner:data-encryption-design · w0 · 7s
│   ├── enterprise-sso-scim-rebac-spec.md      [mechanism/typed_service] owner:enterprise-sso-scim-rebac-design · w0 · 7s
│   ├── mtls-security-spec.md                  [mechanism/typed_service] owner:mtls-design · w0 · 7s
│   ├── nhi-workload-identity-spec.md          [mechanism/typed_service] owner:nhi-workload-identity-spiffe-design · w0 · 7s
│   ├── oidc-spec.md                           [mechanism/typed_service] owner:oidc-design · w0 · 7s
│   ├── owasp-asvs-5-controls.md               [artifact] owner:owasp-asvs-appsec-controls · w0 · 6s
│   ├── rbac-permission-matrix.md              [mechanism/typed_service] owner:rbac-design · w0 · 7s
│   ├── secrets-management-spec.md             [mechanism/typed_service] owner:secrets-management-design · w0 · 7s
│   ├── security-and-tenancy-model.md          [mechanism/typed_service] owner:system-architect-agent · w5 · 7s
│   ├── stride-threat-model-report.md          [mechanism/typed_service] owner:threat-modeling-task · w0 · 7s
│   └── threat-to-control-mapping-matrix.md    [mechanism/typed_service] owner:threat-modeling-task · w0 · 7s
├── 03-infrastructure/  (4 pages)
│   ├── cloud-landing-zone-spec.md             [mechanism/typed_service] owner:cloud-landing-zone-guardrails · w0 · 7s
│   ├── grafana-dashboard-json-spec.md         [artifact] owner:dashboard-design · w0 · 6s
│   ├── ingress-controller-spec.md             [mechanism/typed_service] owner:ingress-design · w0 · 7s
│   └── runtime-and-network-baseline.md        [infrastructure_topology/iac_modules] owner:system-architect-agent · w5 · 9s
├── 04-fitness-functions/  (1 page)
│   └── fitness-functions-catalog.md           [test_strategy] owner:system-architect-agent · w5 · 6s
├── 05-exceptions/  (6 pages)
│   ├── circuit-breaker-spec.md                [mechanism/typed_service] owner:circuit-breaker-design · w0 · 7s
│   ├── dlq-management-spec.md                 [mechanism/typed_service] owner:dlq-design · w0 · 7s
│   ├── exception-handling-and-error-codes.md  [mechanism/typed_service] owner:system-architect-agent · w5 · 7s
│   ├── fallback-strategy-spec.md              [mechanism/typed_service] owner:fallback-design · w0 · 7s
│   ├── retry-strategy-spec.md                 [mechanism/typed_service] owner:retry-design · w0 · 7s
│   └── timeout-matrix.md                      [mechanism/typed_service] owner:timeout-design · w0 · 7s
├── 00-cross-cutting-index.md                  [overview] owner:cross-cutting-catalog-index · w0 · 6s
└── 00-overview.md                             [overview] owner:system-architect-agent · w5 · 6s
```

### `architecture/04-delivery/` (52 pages)

```text
architecture/04-delivery/
├── 00-planning/  (4 pages)
│   ├── implementation-roadmap-and-wbs.md     [planning] owner:system-architect-agent · w5 · 6s
│   ├── roadmap.md                            [planning] owner:delivery-roadmap-planning · w0 · 6s
│   ├── schema-migration-plan.md              [planning] owner:data-migration-design · w0 · 6s
│   └── wbs.md                                [planning] owner:work-breakdown-decomposition · w0 · 6s
├── 01-quality/  (23 pages)
│   ├── bottleneck-analysis-report.md         [audit_report] owner:load-testing-strategy · w0 · 6s
│   ├── can-i-deploy-pipeline-integration.md  [verification/slo_oracle] owner:contract-testing-strategy · w0 · 6s
│   ├── chaos-experiment-plan.md              [test_strategy] owner:chaos-engineering-task · w0 · 6s
│   ├── chaos-game-day-plan.md                [test_strategy] owner:chaos-testing-strategy · w0 · 6s
│   ├── contract-test-plan.md                 [test_strategy] owner:contract-testing-strategy · w0 · 6s
│   ├── devsecops-test-strategy.md            [test_strategy] owner:security-testing-strategy · w0 · 6s
│   ├── e2e-test-plan.md                      [test_strategy] owner:e2e-testing-strategy · w0 · 6s
│   ├── integration-test-spec.md              [test_strategy] owner:integration-testing-strategy · w0 · 6s
│   ├── iso29119-release-test-plan.md         [test_strategy] owner:iso29119-test-lifecycle · w0 · 6s
│   ├── iso29119-test-completion-report.md    [test_strategy] owner:iso29119-test-lifecycle · w0 · 6s
│   ├── iso29119-test-policy.md               [test_strategy] owner:iso29119-test-lifecycle · w0 · 6s
│   ├── iso29119-test-status-report.md        [test_strategy] owner:iso29119-test-lifecycle · w0 · 6s
│   ├── iso29119-test-strategy.md             [test_strategy] owner:iso29119-test-lifecycle · w0 · 6s
│   ├── k6-test-script.md                     [artifact] owner:load-testing-strategy · w0 · 6s
│   ├── load-test-scenario-spec.md            [test_strategy] owner:load-testing-strategy · w0 · 6s
│   ├── pact-broker-setup-guide.md            [repository_documentation] owner:contract-testing-strategy · w0 · 6s
│   ├── stress-test-spec.md                   [test_strategy] owner:stress-testing-strategy · w0 · 6s
│   ├── synthetic-prod-verification.md        [verification/slo_oracle] owner:synthetic-prod-verification · w0 · 6s
│   ├── tdm-data-management-spec.md           [test_strategy] owner:tdm-tem-design · w0 · 6s
│   ├── tdm-tem-environment-spec.md           [test_strategy] owner:tdm-tem-design · w0 · 6s
│   ├── uat-acceptance-report.md              [audit_report] owner:uat-acceptance-signoff · w0 · 6s
│   ├── unit-test-standard-spec.md            [test_strategy] owner:unit-testing-strategy · w0 · 6s
│   └── verification-and-acceptance-gates.md  [test_strategy] owner:system-architect-agent · w5 · 6s
├── 02-operations/  (1 page)
│   └── operational-runbook-and-dr.md         [operations_runbook] owner:system-architect-agent · w5 · 9s
├── 02-release/  (7 pages)
│   ├── automated-rollback-spec.md            [mechanism/typed_service] owner:rollback-design · w0 · 7s
│   ├── change-rollout-enablement-plan.md     [planning] owner:change-rollout-enablement-plan · w0 · 6s
│   ├── deprecation-sunset-policy.md          [artifact] owner:deprecation-sunset-policy · w0 · 6s
│   ├── release-and-rollback-strategy.md      [mechanism/typed_service] owner:system-architect-agent · w5 · 7s
│   ├── release-go-nogo-checklist.md          [audit_report] owner:release-checklist-gate · w0 · 6s
│   ├── rolling-deployment-spec.md            [mechanism/typed_service] owner:rolling-deployment-design · w0 · 7s
│   └── system-decommissioning-plan.md        [mechanism/typed_service] owner:system-decommissioning-plan · w0 · 7s
├── 03-ops/  (15 pages)
│   ├── bcp-bia-continuity-plan.md            [mechanism/typed_service] owner:bcp-bia-drp-drill · w0 · 7s
│   ├── bcp-bia-drp-drill-plan.md             [mechanism/typed_service] owner:bcp-bia-drp-drill · w0 · 7s
│   ├── dr-playbook-document.md               [repository_documentation] owner:playbook-authoring · w0 · 6s
│   ├── incident-command-comms-plan.md        [mechanism/typed_service] owner:incident-command-status-comms · w0 · 7s
│   ├── migration-guide-document.md           [repository_documentation] owner:migration-guide-authoring · w0 · 6s
│   ├── oncall-escalation-tree.md             [audit_report] owner:prr-orr-readiness · w0 · 6s
│   ├── operational-runbook-document.md       [repository_documentation] owner:runbook-authoring · w0 · 6s
│   ├── otel-instrumentation-guide.md         [repository_documentation] owner:traces-design · w0 · 6s
│   ├── peak-event-readiness-plan.md          [mechanism/typed_service] owner:peak-event-load-shedding-plan · w0 · 7s
│   ├── postmortem-coe-template.md            [audit_report] owner:postmortem-coe-authoring · w0 · 6s
│   ├── prr-orr-readiness-gate.md             [audit_report] owner:prr-orr-readiness · w0 · 6s
│   ├── secops-detection-siem-soar.md         [mechanism/typed_service] owner:secops-detection-siem-soar · w0 · 7s
│   ├── security-incident-response-ir.md      [mechanism/typed_service] owner:security-incident-forensics-ir · w0 · 7s
│   ├── stateful-upgrade-lifecycle-ops.md     [mechanism/typed_service] owner:stateful-upgrade-lifecycle-ops · w0 · 7s
│   └── support-tiering-diagnostics.md        [mechanism/typed_service] owner:support-tiering-diagnostics-design · w0 · 7s
└── 04-audit/  (2 pages)
    ├── regulatory/  (1 page)
    │   └── jurisdiction-overlay-registry.md  [grc_compliance_dossier] owner:jurisdictional-regulatory-research · w0 · 6s
    └── traceability-and-gap-audit.md         [audit_report] owner:system-architect-agent · w5 · 6s
```
