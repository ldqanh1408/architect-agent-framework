# Dedicated Plugin Agents (`agents/*.md`) & Runtime Skill Catalog

## Dedicated Plugin Agents (`agents/*.md`)

| Agent ID | Name | Role | Stages |
| :--- | :--- | :--- | :--- |
| `architect-leader` | Orchestration Leader | `orchestrator` | Stage 0..4 |
| `requirement-clarifier-agent` | Stage 0 Requirement Clarifier | `clarifier` | Stage 0 |
| `harvester-analyst-agent` | Stage 1 Evidence Harvester | `harvester` | Stage 1 |
| `harvest-auditor-agent` | Stage 1 Independent Harvest Auditor | `harvest_auditor` | Stage 1 |
| `system-architect-agent` | Stage 2 & 3 System & Domain Architect | `architect` | Stage 2 & 3 |
| `spec-critic-agent` | Stage 4 Specification Critic & Rail B Reviewer | `critic` | Stage 4 |
| `consistency-auditor-agent` | Stage 4 Cross-Page Consistency Auditor | `consistency_auditor` | Stage 4 |

`.claude-plugin/plugin.json` is synchronized directly from `agents/*.md` via `scripts/generate_plugin_agents.py`.

## Bundled Runtime Skill (`exported_skills/architect-runtime`)

| Skill ID | Name | Kind | Purpose |
| :--- | :--- | :--- | :--- |
| `architect-runtime` | Architect Runtime | `runtime` | Leader loop protocol, structured interaction rules, and harness dispatch notes (`SKILL.md` + `references/*.md`). |

## Dynamic Skill Catalog & Derived Contracts (`exported_skills/{domains,tasks}/*`)

The runtime derives its frame catalog, document tree, page classes, and evidence vocabulary directly from the bundled skill packages in `exported_skills/` plus any user-configured skill roots (`architect-runtime config add skill-root <dir>`):

- **Domain Clusters (`exported_skills/domains/*`)**: Loaded dynamically by `FrameCatalog` from each skill's `skill-contract.yml`, `workspace-template.yml`, `SKILL.md`, and `references/`.
- **Task Families (`exported_skills/tasks/*`)**: Loaded dynamically alongside domain clusters, contributing workspace-spine slots, contract forms, templates, and verification checklists.
- **Shared Package Content (`exported_skills/_shared/*`)**: Supplies the base skill contract, output templates, form definitions, and shared review/prompt references used across all skill leaves.
- **Inspecting live metadata**: Use `architect_skill` (`action: "list"` or `action: "inspect"`) or CLI `architect-runtime skills list [--overrides]` to inspect active leaves, overrides, and rejected packages without relying on static counts.
