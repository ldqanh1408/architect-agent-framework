# Skill Root and Frame Authoring Guide

This guide explains how to create a user skill root, scaffold and validate domain, archetype, and task frame leaves, override bundled leaves, declare variants and frame interactions, and add or remove contracts under the lifecycle gate.

> **CLI entrypoints:** An installed package provides `architect-runtime` and `architect-cli` over the same CLI parser (`architect_framework/interfaces/cli/main.py`). From a source checkout without installed scripts, run `python scripts/architect_runtime.py <command>` with the same arguments.

---

## 1. Create and configure a user skill root

The runtime resolves skill roots in priority order from lowest to highest:

1. **Bundled root:** `exported_skills/` (`origin: bundled`, descriptor-only frames).
2. **User roots:** configured directories (`origin: env` or `origin: config`) in listed order.

A later root has higher priority and replaces an earlier root's leaf with the same key `(kind, <group>/<leaf>)`.

### Valid root rules

Every skill root must satisfy all of the following (`architect_framework/infrastructure/skills/skill_roots.py`):

- Path is absolute after expanding `~` and environment variables.
- Path exists, is a directory, and contains at least one of `domains/` or `tasks/`.
- Path contains no null bytes, no `..` traversal segments, no UNC network prefix (`\\` or `//`), and is not (and does not pass through) a symlink or Windows junction.

Roots are **read-only** to the runtime; nothing is written back to them. Root-level metadata files (`agent.md`, `release-manifest.yml`, `sbom.cdx.json`, `provenance.intoto.jsonl`, `README.md`) are ignored. An `orchestration/` folder inside a user root is skipped (`not used in 1.0.0`).

Invalid roots emit `ERR-SKILL-ROOT-INVALID` in `skills list` and are skipped; runs can still start as long as the bundled root is valid.

### Register a user root

Choose one of two configuration mechanisms:

- **User config (`~/.aaf/config.json` `skill_roots[]`):**

```bash
architect-runtime config add skill-root /absolute/path/to/my-skill-root
architect-runtime config remove skill-root /absolute/path/to/my-skill-root
```

`config add skill-root` validates the folder first and refuses invalid roots with `ERR-SKILL-ROOT-INVALID` without writing `~/.aaf/config.json`. Adding the same path twice is idempotent.

- **Environment override (`AAF_SKILL_ROOTS`):**

When `AAF_SKILL_ROOTS` is set and non-empty (OS path-separated: `:` on POSIX, `;` on Windows), it **replaces** the `~/.aaf/config.json` `skill_roots` list for that process:

```powershell
$env:AAF_SKILL_ROOTS = "D:\path\to\my-skill-root"
```

```bash
export AAF_SKILL_ROOTS="/path/to/my-skill-root"
```

> **Environment note:** `ARCHITECT_AFF_SKILLS_PATH` is unused by frame loading; `doctor` still checks it and emits a warning if set.

---

## 2. Scaffold leaves with `architect-runtime skills new`

Use `skills new` to create minimal valid descriptors in a user root without copying bundled files by hand:

```bash
architect-runtime skills new domain <NN_domain>/<leaf> --root <path>
architect-runtime skills new archetype <existing_NN_domain>/<leaf> --root <path>
architect-runtime skills new task <NN_family>/<leaf> --root <path>
```

### Identifier rules

- **Leaf (`skill`):** must match `^[a-z0-9][a-z0-9-]*$` (lowercase letters, digits, hyphens).
- **Group (`cluster_id` / `family_id`):** must match `^[a-z0-9][a-z0-9_-]*$` (lowercase letters, digits, underscores, hyphens; e.g., `12_payments` or `core`).
- **No shortcuts that escape:** spaces, backslashes, and `..` are rejected with `ERR-FRAME-INVALID`.
- **Single-token shorthand for `domain` and `task`:** passing `<leaf>` without `/` assigns the next `NN_<leaf>` group number above bundled and user groups; passing `<NN_slug>` sets both group and leaf from the slug.
- **Archetype requirement:** `skills new archetype` requires `<group>/<leaf>` where `<group>` already exists under `<root>/domains/` or `exported_skills/domains/`.

### Behaviour and safety

- **Never overwrites:** if the target leaf folder already exists and is non-empty, `skills new` exits `2` (`ERR-FRAME-INVALID`) without modifying it.
- **Immediate derivation check:** after writing the files, `skills new` runs `catalog_deriver.derive(...)` across the bundled root and the target root. If derivation rejects the leaf (for example, a domain wave conflict), all newly written files and empty folders are cleaned up and the command exits `2`.
- **Plain-text output:** `skills new` prints the created path, validation confirmation, and next step (`architect-runtime config add skill-root <root>` if unconfigured, or `architect-runtime skills list` if already configured).

---

## 3. Leaf kinds, folder layout, and minimum files

| Kind | Folder inside root | Required files | Forbidden files | Runtime role |
|---|---|---|---|---|
| **Domain** | `domains/<NN_domain>/<leaf>/` | `skill-contract.yml`, `workspace-template.yml` | — | Candidate in DP-01; contributes slots under `architecture/02-domains/<NN_domain>/{submodule}/<leaf>/`. |
| **Archetype** | `domains/<existing_NN_domain>/<new_leaf>/` | `skill-contract.yml`, `workspace-template.yml` | — | Adds an alternative archetype leaf inside an existing bundled or user domain cluster. |
| **Task** | `tasks/<NN_family>/<leaf>/` | `skill-contract.yml` | `workspace-template.yml` (`ERR-FRAME-INVALID`) | Candidate in DP-TASK when `compatible_domain_clusters` matches; pages come from `required_outputs`. |
| **Global / Router** | `orchestration/<leaf>/` (skipped) | — | — | Global tree slots are declared via `document_tree_slots` on owning skills in `exported_skills/` and executed by `agents/*.md`; `orchestration/` in a user root is skipped. |

> **One leaf name per kind per root:** inside a single root, two leaves of the same `kind` (`domain` or `task`) cannot share the same `<leaf>` folder name even in different groups. Both are rejected with `ERR-FRAME-INVALID`.

### `skill-contract.yml` schema and fields

Validated against `contracts/schemas/skill-contract-frame.schema.json` and `architect_framework/infrastructure/skills/frame_catalog_io.py` (`additionalProperties: false`):

- **Schema & contract version:** bundled and local Contract `2.2` leaves require `schema_version: '2026.11'` and `contract_version: '2.2'` (45 required fields in `skill-contract-frame.schema.json`; use `architect-runtime skills new` to generate a complete valid scaffold instead of authoring all fields by hand). The schema also accepts `2026.12` SkillBridge onboarding payloads (9 required fields).
- **Identity coupling (folder is authority):**
  - `skill` MUST equal the leaf folder name (`<leaf>`).
  - `kind` MUST be `domain` (under `domains/`) or `task` (under `tasks/`).
  - `cluster_id` (domain) MUST equal `<NN_domain>`.
  - `family_id` (task) MUST equal `<NN_family>`.
- **Path safety:** entries in `owns`, `forbidden_writes`, and `required_outputs[].path` must be relative (no leading `/` or `\`, no `:`, no `..`).
- **Selection & scoping fields:**
  - `triggers`, `anti_triggers` / `negative_triggers`, `inputs` / `required_inputs`, `selection.conditions`: used for candidate scoring (DP-01 / DP-TASK).
  - `compatible_task_families` (domain): preferred task families for DP-TASK.
  - `compatible_domain_clusters` (task): empty list `[]` matches every domain; non-empty list must intersect active domains.
  - `required_outputs`: list of `{path, page_class}` objects. For tasks, every output path should sit under a band prefix of the skill-assembled document tree (such as `architecture/03-cross-cutting/...`); tasks whose outputs fall outside all tree bands are marked `used_in_1_0_0: false` ("not used in 1.0.0") and are not offered at selection.
  - `context_loading`: `{always_load[], load_when{}, never_load_as_authority[]}` (see Section 5).
  - `validators`: carried as worker checklist text only; **never executed** by the runtime.

Key fields of a domain `skill-contract.yml` (excerpt — run `architect-runtime skills new domain <NN_domain>/<leaf> --root <path>` to emit all 45 required Contract `2.2` fields):

```yaml
schema_version: '2026.11'
contract_version: '2.2'
skill: payments-core
kind: domain
cluster_id: 12_payments
role: Payment flows, ledgers, and settlement
owns:
  - "architecture/02-domains/12_payments/**"
required_outputs:
  - path: "architecture/02-domains/12_payments/{submodule}/payments-core/overview.md"
    page_class: overview
triggers:
  - payment
  - settlement
anti_triggers: []
inputs:
  - workspace
compatible_task_families: []
```

Key fields of a task `skill-contract.yml` (excerpt — run `architect-runtime skills new task <NN_family>/<leaf> --root <path>` to emit all 45 required Contract `2.2` fields):

```yaml
schema_version: '2026.11'
contract_version: '2.2'
skill: pci-scope-review
kind: task
family_id: 09_compliance
role: Mark which components handle cardholder data
owns:
  - "architecture/03-cross-cutting/**/pci-scope.md"
required_outputs:
  - path: "architecture/03-cross-cutting/05-compliance/pci-scope.md"
    page_class: audit_report
compatible_domain_clusters:
  - 12_payments
triggers:
  - card
  - PCI
  - PAN
anti_triggers: []
inputs:
  - workspace
```

> **Universal inputs:** The deriver automatically merges `workspace`, `output_root`, `source_paths`, `active_phase`, and `scope` into every leaf's `inputs.json`. List only additional inputs your frame needs in `inputs`. Duplicate keys inside a YAML mapping fail parsing (`_UniqueKeyLoader` in `architect_framework/infrastructure/contracts/repository.py` and `architect_framework/infrastructure/skills/frame_catalog_io.py`).

### `workspace-template.yml` schema and fields (domain leaves only)

Validated against `contracts/schemas/workspace-template-frame.schema.json` and `architect_framework/infrastructure/skills/frame_catalog_io.py` (`additionalProperties: false`):

- **Required properties (12):** `schema_version`, `skill`, `cluster`, `kind`, `profile_pack`, `domain_role`, `owns_root`, `slots` (non-empty list), `output_module_resolution`, `output_modules` (4–6 for `umbrella`, 2–5 for `specialist`), `forbidden_slots`, and `checklist_gates`. Do not use a top-level `workspace:` mapping (`ERR-FRAME-INVALID`).
- **`schema_version`:** must be `'2026.11'`.
- **Identity coupling:**
  - `skill` MUST equal `<leaf>`.
  - `kind` MUST be `domain`.
  - `cluster` MUST equal `<NN_domain>`.
  - `owns_root` MUST equal `architecture/02-domains/<NN_domain>/{submodule}/<leaf>/`.
- **Optional `wave`:** overrides the default domain wave (`w4` from `exported_skills/_shared/contracts/base-skill-contract.yml`). All domain leaves in the same `<NN_domain>` cluster that declare `wave` must agree, or the cluster is rejected with `ERR-FRAME-INVALID` (`domain wave conflict`).
- **Slot keys (`slots[]` and `output_modules[]`):**
  - Required on `slots[]`: `path` (relative under `owns_root`), `obligation` (`required`, `conditional`, `optional`, or `mandatory`).
  - Required on `output_modules[]`: `path`, `page_class`, `diataxis_quadrant`, `template`, `id_prefix`, `obligation` (`required`, `conditional`, or `optional`).
  - Page class / template: slots whose `kind` is not in `(structural, graph, folder, test)` should set `page_class` and/or `template`. `page_class` must exist in the skill-derived `page-classes` catalog, the skill-derived `document-tree`, or `_shared/assets/output-template-*.md`.
  - Optional slot keys: `slot_id`, `kind` (`page`, `content`, `structural`, `graph`, `folder`, `test`), `when`, `title`, `form`, `repeat`, `id_prefix`, `diataxis_quadrant`, `authority_role`, `required_headings`, `default_section2_heading`, `wave`, `phase`, `checklist`, `variant_key`, `variant_default`.
- **`checklist_gates`:** strings or `{gate, check, when?, severity?}` objects carried as checklist metadata only; **never executed** by the runtime.

Minimal valid domain `workspace-template.yml` (`schema_version: '2026.11'`):

```yaml
schema_version: '2026.11'
skill: payments-core
cluster: 12-payments
kind: domain
profile_pack: core
domain_role: specialist
owns_root: architecture/02-domains/12-payments/{submodule}/payments-core/
output_module_resolution:
  archetype: payments-core
  basis: named-archetype
  basis_note: Payment domain overview and ledger modules.
slots:
  - path: overview.md
    kind: page
    obligation: required
    when: always
    page_class: overview
    checklist:
      - payment flows and settlement states declared
  - path: ledger.md
    kind: page
    obligation: conditional
    when: "evidence.has('owned_state')"
    page_class: data_entity
    checklist:
      - ledger entries and invariants declared
output_modules:
  - path: overview.md
    page_class: overview
    diataxis_quadrant: explanation
    template: output-template-overview.md
    id_prefix: PAY
    obligation: required
  - path: ledger.md
    page_class: data_entity
    diataxis_quadrant: reference
    template: output-template-data-entity.md
    id_prefix: PAY-LED
    obligation: conditional
forbidden_slots: []
checklist_gates:
  - payment flows and settlement states declared
```

### `when` condition grammar

Slot `when` expressions and interaction `when` expressions are parsed by `architect_framework/domain/conditions.py` (never `eval`ed):

- Atoms:
  - `always`
  - `module_count <op> <int>` where `<op>` is `>=`, `>`, `<=`, `<`, `==`, or `!=`
  - `evidence.has('<kind>')` (single or double quotes)
  - `workspace.level == '<level>'` or `workspace.level != '<level>'`
  - `workspace.level in ['<level>', ...]` or `workspace.level not in ['<level>', ...]`
- Boolean operators: `not`, `and`, `or`, parentheses `(...)`.
- Levels: `seed`, `minimal`, `standard`, `maximal`, `portfolio`.
- Every `<kind>` passed to `evidence.has(...)` MUST exist in `architect_framework.application.evidence_vocabulary.EVIDENCE_KINDS` (unknown tokens reject the leaf with `ERR-FRAME-INVALID`).

---

## 4. Override a bundled leaf

To replace a bundled leaf (for example `domains/01-business/business-architect/` or a task leaf), create a leaf at the **exact same relative path** inside your user root:

```text
<user-root>/domains/01-business/business-architect/
  skill-contract.yml
  workspace-template.yml
```

You can also scaffold an override directly:

```bash
architect-runtime skills new archetype 01-business/business-architect --root /path/to/my-skill-root
```

Rules for overrides:

- **Whole-leaf replacement:** the highest-priority valid root supplies the leaf's descriptors, `SKILL.md`, `references/`, and leaf-local templates. `manifest.json` records `origin_root` and `overridden_origin`.
- **Rejected override does not replace:** if a higher-priority leaf fails schema or semantic validation, it goes into `manifest.json rejected[]` and does **not** replace the lower-priority bundled leaf.
- **Run-time pinning and drift:** a run pins `catalog_digest` at run start. Adding, editing, or removing a root or leaf mid-run leaves the active run's plan unchanged; `doctor` warns of drift, and the next fresh run uses the updated catalog.
- **Reverting an override:** remove the leaf directory or remove the user root (`architect-runtime config remove skill-root <path>` or unset `AAF_SKILL_ROOTS`).

---

## 5. Package content, templates, and integrity (optional)

Minimum descriptors (`skill-contract.yml`, plus `workspace-template.yml` for domains) are sufficient. When you include full skill packages inside a leaf, the runtime handles them as follows:

- **Context injection (`SKILL.md`, `references/*.md`, `context_loading.always_load`):**
  - `always_load` entries resolve relative to the leaf folder first, then `<root>/_shared/`. Missing entries are recorded in `missing_context[]` without failing the run.
  - All other `references/**/*.md` files under the leaf are indexed in `references_index[]` with their first Markdown heading and byte size (`load_when` prose is not evaluated).
  - Referenced files are copied into the workspace under `.aaf/derived/<catalog_digest>/packages/` so workers never read outside the workspace.
- **Never indexed, never executed:** `evaluations/**`, `agents/**`, `scripts/**`, `README.md`, and `package.yml` are excluded by `SkillContextBroker` (`is_forbidden_package_path`). Package text is untrusted input; job write scopes and approvals stay enforced by the runtime.
- **3-tier template resolution (`AssetResolver`):**
  1. Leaf's own directory (`<leaf>/<template>`)
  2. User root's `_shared/assets/` (or `assets/`)
  3. Bundled `exported_skills/_shared/assets/`

  If a non-structural slot specifies `page_class` without `template`, the deriver resolves `output-template-<page-class>.md` (converting `_` to `-`) using the same 3-tier order. The resolved template's H2 (`##`) headings become that page's required sections (`ERR-PAGE-STRUCTURE` if omitted).
- **Package integrity (`package.yml`):** if `package.yml` is present in a leaf, its SHA-256 file digests are checked at derivation (`verified`, `modified`, or `absent`). Editing a user-root reference file sets `package_status: modified` and emits a warning in `doctor` without blocking runs.

---

## 6. Declare variants and frame interactions

### Document variants (`workspace-template.yml`)

Use `{variant}` in a slot's `path` alongside `variant_key` and `variant_default` (`stage0_variants.py`):

```yaml
slots:
  - path: api/{variant}/spec.md
    kind: page
    obligation: M
    when: always
    page_class: api_contract
    variant_key: version
    variant_default: v1
```

- **Built-in extractors:**
  - `version`: extracts `/v<N>/` route prefixes in source files, major `version:` from OpenAPI/AsyncAPI specs, and `v<N>` folder names.
  - `environment`: extracts `*.(dev|staging|prod).*` filenames and `environments/<name>/` directories.
  - Any other `variant_key` uses only `variant_default`.
- **Fallback assumption:** if no evidence anchors are found, Stage 2 expands `[variant_default]` and marks the resulting node with `assumption: true`.
- **Collision rule:** if two slots expand to the same path, planning fails closed with `ERR-VARIANT-CONFLICT`.

### Frame-declared interactions (`skill-contract.yml`)

A leaf can declare user questions under `interactions:` in `skill-contract.yml` (`skill-contract-frame.schema.json`, `interaction_service.py`):

```yaml
interactions:
  - id: game-engine-target
    type: CLARIFICATION
    when: "always"
    prompt_intent: Which target game engine is required?
  - id: auth-style
    type: SELECTION
    when: "evidence.has('authentication_rule')"
    prompt_intent: Which primary authentication style applies?
    options:
      - option_id: jwt
        label: Stateless JWT
        detail: Bearer tokens validated at the API gateway
      - option_id: session
        label: Server-side sessions
```

- **Allowed `type` values:** `CLARIFICATION`, `SELECTION`, `INFORMATION`.
- **`APPROVAL` is forbidden:** declaring `type: APPROVAL` fails schema validation, leaf derivation, and `InteractionService.raise_frame_interactions` (`ERR-FRAME-INVALID`).
- **Required fields:** `id` (`^[a-z0-9][a-z0-9_-]*$`), `type`, `when` (valid `conditions.py` expression), `prompt_intent`. `SELECTION` options require `option_id` and `label` (`detail` optional).
- **Lifecycle:** interactions are raised only when the declaring leaf is selected **and** `when` evaluates to true. Recorded answers become source facts with `provenance: person` available to that leaf's jobs.

---

## 7. Check your frames with `skills list` and `doctor`

### List roots, leaves, and overrides

```bash
architect-runtime skills list
architect-runtime skills list --overrides
```

`skills list` emits a single JSON document containing:

- `status`: `SUCCESS` when the bundled root is valid (else `ERROR`).
- `roots`: ordered list of `{root, origin, valid, reason?}`.
- `errors`: `ERR-SKILL-ROOT-INVALID` entries for any invalid user root.
- `leaf_count` and `leaves`: sorted effective leaves `{kind, id, origin_root, origin, overridden[]}`. Passing `--overrides` filters `leaves` to rows where `overridden` is non-empty.

### Run full diagnostics (`doctor`)

```bash
architect-runtime --workspace /path/to/workspace doctor
```

`doctor` validates indexed contracts, checks bundled frame integrity, scans distribution secret hygiene, reports effective runtime configuration, checks harness install status, and derives the catalog across all active roots:

- `catalog`: when the workspace has a pinned run, reports whether installed skill frames have drifted from that run's pinned `catalog_digest`.
- `package_status`: per-leaf status (`verified`, `modified`, `absent`) and `modified_files` for any leaf whose `package.yml` checksums differ.
- `lines` and `user_view`: plain-language pass/fail summary (exit `0` when `HEALTHY`, `1` when `UNHEALTHY`).

> **Note:** `skills list` checks root validity and `skill-contract.yml` presence without running full JSON-Schema/semantic derivation on every leaf. Run `skills new` (which invokes `catalog_deriver.derive`) or inspect `FrameCatalog(workspace, plugin_root).derived()["manifest"]["rejected"]` to verify zero rejected leaves before starting a run.

---

## 8. Validating contracts and frames locally

All shipped frame, harness, workspace, and error-catalog contracts live under `contracts/` and are indexed in `contracts/index.yml`. Key schemas include:

- `contracts/schemas/skill-contract-frame.schema.json` — Contract `2.2` schema for `skill-contract.yml`
- `contracts/schemas/workspace-template-frame.schema.json` — Contract `2.2` schema for `workspace-template.yml`
- `contracts/schemas/policy.schema.json` — runtime policy schema bindings
- `contracts/error-catalog.yml` — canonical `ERR-*` codes surfaced by the runtime and documented in [docs/operator/RECOVERY.md](../operator/RECOVERY.md)

After editing a custom skill root or runtime contract, run local validation:

```bash
architect-runtime skills list
architect-runtime --workspace /path/to/workspace doctor
python scripts/dev_check.py
python -m pytest -q tests/test_frame_catalog.py tests/test_error_catalogue_is_complete.py
```
