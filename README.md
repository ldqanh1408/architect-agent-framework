<p align="center">
  <img src="assets/brand/banner.svg" alt="Architect Agent Framework" width="100%">
</p>

# Architect Agent Framework v1.0.0

**Evidence-grounded software architecture documentation — planned, approved, authored, and verified directly from your sources.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) [![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](pyproject.toml) [![Maintained by Kyanor Team](https://img.shields.io/badge/maintained%20by-Kyanor%20Team-0f172a.svg)](NOTICE)

[Tiếng Việt](README.vi.md) · [简体中文](README.zh-CN.md) · [Product Website](https://ldqanh1408.github.io/architect-agent-framework-landing/) · [Quickstart](docs/operator/FIRST_RUN.md) · [Install](docs/operator/INSTALL.md) · [Decision Models](docs/operator/RAIL_CONFIGURATION.md) · [Contribute](CONTRIBUTING.md) · [Support](SUPPORT.md) · [FAQ](docs/operator/FAQ.md)

Architect Agent Framework (AAF) turns real repositories, schemas, diagrams, and requirements specifications into a structured, verifiable Markdown architecture workspace (`architecture/`). Instead of generating ungrounded one-off prose, AAF coordinates source discovery, evidence-backed planning, structured human approval, host-managed parallel authoring, and offline cryptographic verification through your existing AI coding harness.

### Why use AAF?

- **Grounded in real sources:** parses code, schemas, diagrams, configs, and Markdown specs with exact file/line citations and fail-closed evidence gates.
- **Review before writing:** previews the full 6-band document tree (`00-plan/`, `00-system-views/`, `01-global-strategy/`, `02-domains/`, `03-cross-cutting/`, `04-delivery/` under `architecture/`) and requires structured `approve` confirmation bound to the plan digest before writing a single page.
- **Zero static taxonomy duplication:** derives the document tree, page classes, and evidence vocabulary dynamically at runtime from `exported_skills/`.
- **Offline verification & drift control:** ships `architect-runtime verify` for offline Ed25519 receipt and anchor verification, plus `/architect-change` to detect source drift and reopen only impacted pages.

### End-to-End Pipeline

```mermaid
flowchart LR
    S0["Stage 0<br/>Probe & Clarify"]
    S1["Stage 1<br/>Harvest & Audit"]
    S2["Stage 2<br/>Plan & Approve"]
    S3["Stage 3<br/>Parallel Authoring"]
    S4["Stage 4<br/>Verify & Receipt"]
    C["/architect-change<br/>Drift Reopen"]

    S0 -->|"DP-01 Domains<br/>Contexts · Lang"| S1
    S1 -->|"C1..C6 Coverage<br/>Forensic Audit"| S2
    S2 -->|"DP-TASK · 6-Band Tree<br/>approve_tree Gate"| S3
    S3 -->|"Host-Managed Waves<br/>Single-Use Leases"| S4
    S4 -.->|"Source Modified"| C
    C -.->|"Impact Slice Only"| S3
```

| Stage | What Happens | Fail-Closed Gate | Concrete Output |
|---|---|---|---|
| **Stage 0 · Probe & Clarify** | Scans sources into structured facts; ranks domain skills across clusters (`DP-01`) | Confirms bounded contexts & document language (`/architect-clarify`) | `.aaf/project-passport.json`, `source-facts.json` |
| **Stage 1 · Harvest & Audit** | Parses code, schemas, diagrams & SRS into canonical ledger; measures C1–C6 coverage | Independent `harvest-auditor-agent` verifies verbatim quotes on disk | `canonical-architecture-ledger.json`, `coverage-ledger.json` |
| **Stage 2 · Plan & Approve** | Solves 6-band tree, activates compatible task skills (`DP-TASK`), allocates clauses & forms | Structured `approve_tree` bound to cryptographic plan digest (`/architect-approve`) | `tree-preview.json`, `plan-allocation.json` |
| **Stage 3 · Parallel Authoring** | Host dispatches parallel wave batches to specialist agents with single-use leases | Write-scope & PathGuard enforcement; zero unleased disk edits | `architecture/00-plan/` → `architecture/04-delivery/` Markdown pages |
| **Stage 4 · Verify & Receipt** | Independent critique, DAG/cycle & citation entailment (`DP-CITE`) verification | Offline-verifiable Ed25519 signature over every artifact & anchor | `architecture/RUN-REPORT.md`, signed completion receipt |

**What you get:** reviewable Markdown pages under `architecture/`, an auditable `architecture/RUN-REPORT.md`, and a signed completion receipt verifiable offline (`architect-runtime verify`). AAF ships as a Python CLI (`architect-runtime` / `architect-cli`), an 11-tool stdio MCP server, and host hooks — no account and no telemetry.

**Release status:** `1.0.0` pre-release. All 12 harness descriptors ship as `supported_unverified` (call shapes checked by contract tests; `host_verified: false` until real-host T3 traces are stored). Claude Code (`claude`) and DeepSeek Harness (`dsh`) are the primary integration candidates. See [Support Matrix](docs/operator/SUPPORT_MATRIX.md) and [Host Limits](docs/operator/HOST_LIMITS.md).

**Community & docs:** [Docs Index](docs/README.md) · [User Guide](docs/USER_GUIDE.md) · [Onboarding](ONBOARDING.md) · [Authoring Frames](docs/reference/AUTHORING.md) · [Compatibility](docs/reference/COMPATIBILITY.md) · [Security](SECURITY.md) · [Privacy](PRIVACY.md) · [Issues](https://github.com/ldqanh1408/architect-agent-framework/issues/new/choose) · [Discussions](https://github.com/ldqanh1408/architect-agent-framework/discussions)

---

## 1. Quickstart

Use Python 3.12 or newer and a coding-agent host. From a checkout, create and activate a virtual environment, then install the runtime.

```bash
git clone https://github.com/ldqanh1408/architect-agent-framework.git
cd architect-agent-framework
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock.txt
python -m pip install --no-deps -e .
```

On PowerShell, activate with `.\.venv\Scripts\Activate.ps1`.

Set `AAF_CHECKOUT` to the absolute checkout path. For Claude Code, open your project and launch Claude with `claude --plugin-dir "$AAF_CHECKOUT"` from the activated environment (on Windows, ensure `python3` resolves to your virtual environment rather than the Microsoft Store alias). For DeepSeek Harness, preview and install its machine-level registration:

```bash
architect-runtime install --harness dsh --dry-run
architect-runtime install --harness dsh
```

Restart DSH after installation. Keep the checkout and environment at their installed paths. For source code repositories (rather than document-only projects), install [CodeGraph v1.6.5](docs/operator/INSTALL.md#source-code-harvesting) and point `AAF_CODEGRAPH_BIN` to it. Other hosts need their own MCP registration or plugin setup — see [Harness Onboarding](docs/operator/HARNESS_ONBOARDING.md) and [Install](docs/operator/INSTALL.md).

In a configured host, open your project and run `/architect-onboard`, then `/architect-design "Document the system architecture"`. Follow the structured prompts to clarify and approve the plan. Use `/architect-verify` after completion (or `/architect-verify --code <dir>` to audit a codebase) and `/architect-change` when sources change.

---

## 2. HealthGrid example

[![Preview of the HealthGrid document-tree walkthrough](examples/healthgrid_portfolio/healthgrid-video-preview.jpg)](examples/healthgrid_portfolio/healthgrid_aaf_launch_16x9.mp4)

**[Watch the HealthGrid launch video](examples/healthgrid_portfolio/healthgrid_aaf_launch_16x9.mp4)** (5 min 33 sec, 1920×1080, 16:9, ~27.7 MB)

Explore the [HealthGrid portfolio](examples/healthgrid_portfolio/README.md), including the [requirements](examples/healthgrid_portfolio/HealthGrid_SRS.md), [planned tree](examples/healthgrid_portfolio/STAGE2-TREE-PREVIEW.md), and [machine-readable plan](examples/healthgrid_portfolio/stage2-tree-plan.json). The snapshot stops after Stage 2 approval with **3,036 planned pages**, **19,249 sections**, **759 recorded batches**, **54 domain skills**, **165 task skills**, **8 bounded contexts**, and **113 skipped candidates** (**0 Stage 3 pages written**).

---

## 3. Decision rails

AAF uses two decision rails: **Rail B** (host reviewer subagent or structured user choice — zero API keys, zero network calls from AAF) and **Rail A** (optional automated decision model: `jev` or `openai-compatible`). In `auto` mode (the default), the runtime selects Rail B when no decision key is available. Set `architect-runtime config set decision-rail b` to use Rail B explicitly. See [configuration](docs/operator/RAIL_CONFIGURATION.md) for precedence, free/local providers, and key setup.

---

## 4. Slash Commands, Specialist Agents & Harness Support

### 7 Slash Commands (`commands/`)

| Command | Purpose |
|---|---|
| `/architect` | Show workspace status, list skill roots/frames, or route a request (read-only) |
| `/architect-onboard` | Inspect the folder, count sources, list skipped files, and optionally update `.gitignore` |
| `/architect-clarify` | Turn rough notes or briefs into structured requirements before design |
| `/architect-design` | Run the architecture pipeline (`[goal] [--profile seed\|minimal\|standard\|maximal\|portfolio]`) |
| `/architect-approve` | Resume a pending Stage 2 plan approval and submit a structured choice |
| `/architect-verify` | Verify gates and Ed25519 completion receipt offline, or pass `--code <dir>` to audit code against docs |
| `/architect-change` | Detect source drift, calculate impact, and reopen only impacted pages |

### 7 Specialist Agents (`agents/`)

`architect-leader` (orchestration only, never writes architecture pages), `requirement-clarifier-agent` (Stage 0), `harvester-analyst-agent` and `harvest-auditor-agent` (Stage 1 extraction and independent audit), `system-architect-agent` (Stages 2–3 planning and authoring), `spec-critic-agent` and `consistency-auditor-agent` (Stage 4 critique, Rail B review, and cross-page consistency).

### 12 Harness Descriptors (`contracts/harnesses/`)

`contracts/harnesses/` declares 12 harness descriptors, all at **`supported_unverified`** (`host_verified: false` until stored T3 traces exist). All 10 parallel harnesses leave concurrency host-managed (`max_parallel: null`; set `AAF_MAX_PARALLEL` only if you want an explicit cap), while direct harnesses (`generic`, `opencode`) run sequentially (`max_parallel: 1`). See [Support Matrix](docs/operator/SUPPORT_MATRIX.md), [Host Limits](docs/operator/HOST_LIMITS.md), and [Harness Onboarding](docs/operator/HARNESS_ONBOARDING.md).

| Harness | ID | Status | Dispatch Strategy | Integration / Config |
|---|---|---|---|---|
| **DeepSeek Harness** | `dsh` | `supported_unverified` | `script_parallel` (`workflow`, host-managed) | Cordis plugin under `integrations/dsh/` (`architect-runtime install --harness dsh`) |
| **Claude Code** | `claude` | `supported_unverified` | `native_parallel` (`Task`, host-managed) | `.claude-plugin/plugin.json`, `.mcp.json`, `hooks/hooks.json` |
| **Google Antigravity** | `antigravity` | `supported_unverified` | `native_parallel` (`invoke_subagent`, host-managed) | [Register MCP with `agy`](docs/operator/HARNESS_ONBOARDING.md#google-antigravity) |
| **OpenAI Codex CLI** | `codex` | `supported_unverified` | `native_parallel` (`spawn_agent`, host-managed) | `.codex-plugin/plugin.json`, `codex.mcp.json` |
| **Cursor** | `cursor` | `supported_unverified` | `native_parallel` (`Task`, host-managed) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **Oh My Pi CLI** | `omp` | `supported_unverified` | `native_parallel` (`task`, host-managed) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **Nous Research Hermes** | `hermes` | `supported_unverified` | `native_parallel` (`delegate_task`, host-managed) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **Kilo Code CLI** | `kilocode` | `supported_unverified` | `native_parallel` (`new_task`, host-managed) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **OpenClaw** | `openclaw` | `supported_unverified` | `native_parallel` (`sessions_spawn`, host-managed) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **Pi Coding Agent** | `pi` | `supported_unverified` | `native_parallel` (`subagent`, host-managed) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **OpenCode** | `opencode` | `supported_unverified` | `direct` (max 1) | [Manual MCP setup](docs/operator/HARNESS_ONBOARDING.md) |
| **Generic Host** | `generic` | `supported_unverified` | `direct` (max 1) | Terminal / CI fallback via `architect_job_complete` |

### MCP configuration

For manual host setup, use the installed runtime on the host's PATH or an absolute interpreter and launcher path. For example, adapt this configuration to the host's MCP format and replace the paths and harness ID.

```json
{
  "mcpServers": {
    "architect-runtime": {
      "command": "architect-runtime",
      "args": ["mcp", "--harness", "<id>"]
    }
  }
}
```

The server resolves the workspace from the host session or current directory when no workspace is specified. See [Harness Onboarding](docs/operator/HARNESS_ONBOARDING.md) for setup and limits.

---

## 5. What Leaves Your Machine

On Rail A, Architect sends only redacted decision requests (the question, option ids and labels, and quoted evidence) to your configured decision endpoint; on Rail B, nothing leaves the machine through Architect. Worker and reviewer text goes wherever your harness sends it.

---

## 6. Cost & Honest Limits

- **Cost:** AAF itself has zero usage fee and requires no API key; on Rail B, authoring and review run inside your existing coding-agent harness or local model.
- **No host is `host_verified: true` yet:** live T3 host runs on Claude Code, DSH, and macOS remain unverified until recorded by the maintainer.
- **Harness-specific guard gaps:** `@` file mentions enter host context without a tool call, and shell-command write inspection is advisory rather than an OS sandbox (`PathGuard`, leases, and Stage 4 verification remain authoritative — see [HOST_LIMITS.md](docs/operator/HOST_LIMITS.md)).
- **Out of scope:** no web UI or HTTP listener, no central cross-project index or multi-repo dashboard (you can run AAF in as many separate project folders as you like, each isolated in its own `.aaf/`), and no telemetry.

---

## 7. Uninstall

- **Claude Code:** `/plugin uninstall architect-agent-framework`
- **DeepSeek Harness (`dsh`):** `architect-runtime install --harness dsh --uninstall`
- **Standalone `~/.architect` / wheel:** remove `~/.architect` and `pip uninstall architect-agent-framework` (your project's `architecture/` pages are never deleted by uninstalling).

---

## 8. Cross-Platform Notes

CI covers Linux with Python 3.12 and 3.13 and Windows with Python 3.12. macOS is unverified. Use forward slashes in workspace-relative paths and manifests.

```bash
# Autonomous JSON folder inspection (read-only)
architect-runtime onboard --json
```

---

<!-- aaf:language-support:start -->
## Language & Framework Reading Coverage in 1.0.0

> Auto-generated from source (`contracts/dp/DP-01.yml`, `CODE_INDEX_LANGUAGE_BY_SUFFIX`, `stage1_parsers`, `FRAMEWORK_MODELS`, `requirements.lock.txt`) via `python scripts/render_language_support.py --write`. Do not edit manually between the markers; verify drift with `python scripts/render_language_support.py --check`.

### 1. Five Reading Levels in 1.0.0

- **`framework`**: Source language registered in Stage 1/`CodeIndexPort` with at least one model in `FRAMEWORK_MODELS` that emits typed architectural evidence.
- **`structure`**: Source language registered in Stage 1/`CodeIndexPort` for symbols, members, containment, and imports, without framework-specific models yet.
- **`format`**: Non-programming declarative, schema, document, or infrastructure format read directly by a dedicated parser or `ast-grep-py`.
- **`manifest`**: Project/dependency manifest read only by Stage 0 for dependency extraction; does not emit Stage 1 structural units.
- **`below_cut`**: Language declared in `DP-01` (`role: source`) without a Stage 1 registry suffix in 1.0.0; files stay `unparsed` and related conclusions remain "undetermined".

### 2. Programming Languages (Derived from `DP-01`, Stage 1 Registry & `FRAMEWORK_MODELS`)

| Language | Extensions | Reading Level | Tools & Versions | Modeled Frameworks |
|---|---|---|---|---|
| **C#** | `.cs` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `aspnet`, `aspnetcore`, `dotnet`, `ef6`, `efcore` |
| **Go** | `.go` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `chi`, `echo`, `fiber`, `gin`, `gorm`, `nethttp` |
| **Java** | `.java` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `jdk`, `jpa`, `spring`, `spring_amqp`, `spring_data`, `spring_kafka`, `spring_security` |
| **JavaScript** | `.cjs`, `.js`, `.jsx`, `.mjs` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `angularjs`, `astro`, `axios`, `express`, `fetch`, `jquery`, `mongoose`, `nestjs`, `nextjs`, `node`, `pinia`, `react_router`, `sequelize`, `svelte`, `sveltekit`, `typeorm`, `vue_router`, `zustand` |
| **Kotlin** | `.kt` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `jdk`, `jpa`, `spring`, `spring_amqp`, `spring_data`, `spring_kafka`, `spring_security` |
| **PHP** | `.php` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `eloquent`, `laravel`, `php`, `wordpress` |
| **Python** | `.py` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `airflow`, `argparse`, `django`, `fastapi`, `flask`, `flask_sqlalchemy`, `httpx`, `requests`, `sqlalchemy`, `sqlmodel`, `urllib` |
| **Ruby** | `.rake`, `.rb` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `activerecord`, `rails`, `ruby` |
| **Rust** | `.rs` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `axum`, `diesel`, `reqwest` |
| **Swift** | `.swift` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `swift` |
| **TypeScript** | `.cts`, `.mts`, `.ts`, `.tsx` | `framework` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | `angular`, `angularjs`, `astro`, `axios`, `express`, `fetch`, `jquery`, `mongoose`, `nestjs`, `nextjs`, `node`, `pinia`, `react_router`, `sequelize`, `svelte`, `sveltekit`, `typeorm`, `vue_router`, `zustand` |
| **C** | `.c`, `.h` | `structure` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | — |
| **C++** | `.cc`, `.cpp`, `.cxx`, `.hh`, `.hpp`, `.hxx` | `structure` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | — |
| **Lua** | `.lua` | `structure` | `codegraph 1.6.5`, `ast-grep-py 0.51.3` | — |
| **Dart** | `.dart` | `below_cut` | — (`unparsed`) | — |
| **Elixir** | `.ex`, `.exs` | `below_cut` | — (`unparsed`) | — |
| **Nix** | `.nix` | `below_cut` | — (`unparsed`) | — |
| **R** | `.r` | `below_cut` | — (`unparsed`) | — |
| **Scala** | `.sc`, `.scala` | `below_cut` | — (`unparsed`) | — |

### 3. Formats (`format`), Manifests (`manifest`) & Scripts/Templates

#### Non-Programming Formats

| Format | Files / Extensions | Reading Level | Tooling & Notes |
|---|---|---|---|
| **SQL DDL** | `.sql`, `.ddl` | `format` | `sqlglot 30.35.0` (tables, columns, `CHECK IN`, `ENUM`, `FK`, `VIEW`, `$$`) |
| **OpenAPI / Swagger 2 / JSON Schema / Avro** | `.yaml`, `.yml`, `.json`, `.avsc` | `format` | `PyYAML 6.0.3` & stdlib `json` |
| **Protocol Buffers** | `.proto` | `format` | `proto-schema-parser 2.1.0` (service/RPC, message, enum; `proto`/`protobuf` fences) |
| **GraphQL SDL & Operations** | `.graphql`, `.graphqls`, `.gql` | `format` | `graphql-core 3.3.2` (root fields, type/interface/input, enum, client operations) |
| **AsyncAPI (2.x / 3.x)** | `.yaml`, `.yml`, `.json` | `format` | `PyYAML 6.0.3` (channels/operations `published_event`/`consumed_event`) |
| **Dockerfile** | `Dockerfile`, `*.dockerfile` | `format` | `dockerfile-parse 2.0.1` (`build_stage`, `exposed_port` with `undecided_reason`; never emits `deployable_unit`) |
| **Prisma Schema** | `.prisma` | `unparsed` | Not parsed in 1.0.0 (`unparsed`; no pure-Python offline parser) |
| **Markdown & Documents** | `.md`, `.markdown`, `.rst`, `.txt` | `format` | `markdown-it-py 4.3.0` + `mdit-py-plugins 0.7.0` (headings, front matter, code fences with source coordinates) |
| **Mermaid** | `.mmd`, `.mermaid` | `format` | Hand-written reader (`stage1_parsers_diagram.py`, line-by-line recovery) |
| **PlantUML / C4-PlantUML** | `.puml`, `.plantuml`, `.iuml` | `format` | Hand-written reader (`stage1_parsers_plantuml.py`, line-by-line recovery) |
| **Kubernetes & Docker Compose** | `.yaml`, `.yml`, `compose.y*ml`, `docker-compose.y*ml` | `format` | `PyYAML 6.0.3` (core K8s workloads & Compose `services` -> `deployable_unit`; CRDs/other `undecided`) |
| **HCL / Terraform** | `.tf`, `.hcl`, `.tfvars` | `format` | `ast-grep-py 0.51.3` + Terraform `resource`/`data` models on `.tf` |
| **HTML & SFC Markup** | `.html`, `.htm`, `.vue`, `.svelte`, `.astro` | `format` | `codegraph 1.6.5` reads `<script>` (`.astro`, `.svelte`, `.vue`) + `ast-grep-py 0.51.3` (`html` grammar); `.razor`/`.cshtml` are not parsed (`unparsed`) |

#### `manifest` Files (Stage 0 Dependency Extraction Only)

| File / Pattern | Stage 0 Parser | Notes |
|---|---|---|
| `Cargo.toml` | `cargo` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `Gemfile` | `gemfile` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `build.gradle` | `gradle` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `build.gradle.kts` | `gradle_kts` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `composer.json` | `composer` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `go.mod` | `go_mod` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `libs.versions.toml` | `gradle_catalog` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `package.json` | `package_json` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `packages.config` | `packages_config` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `pom.xml` | `pom` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `pyproject.toml` | `pyproject` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `requirements.txt` | `requirements` | Stage 0 dependency extraction only; emits no Stage 1 structural units |
| `*.csproj` | `csproj` | Stage 0 dependency extraction only; emits no Stage 1 structural units |

- **Scripts & Templates (`role: script` / `role: template`):** counted as sources without structural extraction — `script`: `.bash`, `.bat`, `.cmd`, `.ps1`, `.psd1`, `.psm1`, `.sh`, `.zsh`; `template`: `.ejs`, `.erb`, `.handlebars`, `.hbs`, `.j2`, `.jinja`, `.jinja2`, `.mustache`, `.twig` (`hx-*` attributes in HTML/templates may still be extracted by the `htmx` model via `HtmlModelParser`).

### 4. Modeled Frameworks (`FRAMEWORK_MODELS`)

Official framework references are mapped via `doc_key` in `tests/framework_model_docs.py` (no hardcoded URLs in runtime code).

| Framework (`model_id` prefix) | Model Group | Languages / Syntax | Evidence Categories (from `emit`) | Models |
|---|---|---|---|---|
| `activerecord` | `db_ruby` | `ruby` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `airflow` | `data_python` | `python` | derived_dataset, source_feed (`derived_dataset`, `source_feed`) | 1 |
| `angular` | `client`, `views` | `tsx`, `typescript` | client, view (`backend_call`, `outbound_call`, `user_facing_view`) | 2 |
| `angularjs` | `client`, `views` | `javascript`, `tsx`, `typescript` | client, view (`backend_call`, `outbound_call`, `user_facing_view`) | 2 |
| `argparse` | `cli_python` | `python` | tool_surface (`tool_surface`) | 1 |
| `aspnet` | `web_dotnet` | `csharp` | endpoint (`inbound_port`) | 2 |
| `aspnetcore` | `auth`, `web_dotnet` | `csharp` | endpoint, auth (`access_control`, `authorization_rule`, `inbound_port`) | 7 |
| `astro` | `views`, `web_js` | `html`, `javascript`, `tsx`, `typescript` | endpoint, view (`inbound_port`, `user_facing_view`) | 2 |
| `axios` | `client` | `javascript`, `tsx`, `typescript` | client (`backend_call`, `outbound_call`) | 1 |
| `axum` | `web_rust` | `rust` | endpoint (`inbound_port`) | 1 |
| `chi` | `web_go` | `go` | endpoint (`inbound_port`) | 1 |
| `diesel` | `db_rust` | `rust` | table/entity (`domain_entity`, `persistence_requirement`) | 2 |
| `django` | `db_python`, `web_python` | `python` | endpoint, table/entity (`domain_entity`, `inbound_port`, `persistence_requirement`) | 4 |
| `dotnet` | `client` | `csharp` | client (`outbound_call`) | 1 |
| `echo` | `web_go` | `go` | endpoint (`inbound_port`) | 1 |
| `ef6` | `db_dotnet` | `csharp` | table/entity (`persistence_requirement`) | 1 |
| `efcore` | `db_dotnet` | `csharp` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `eloquent` | `db_php` | `php` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `express` | `web_js` | `javascript`, `tsx`, `typescript` | endpoint (`inbound_port`) | 2 |
| `fastapi` | `auth`, `web_python` | `python` | endpoint, auth (`access_control`, `authorization_rule`, `inbound_port`) | 3 |
| `fetch` | `client` | `javascript`, `tsx`, `typescript` | client (`backend_call`, `outbound_call`) | 1 |
| `fiber` | `web_go` | `go` | endpoint (`inbound_port`) | 1 |
| `flask` | `web_python` | `python` | endpoint (`inbound_port`) | 3 |
| `flask_sqlalchemy` | `db_python` | `python` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `gin` | `web_go` | `go` | endpoint (`inbound_port`) | 1 |
| `gorm` | `db_go` | `go` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `htmx` | `views` | `html` | client (`backend_call`, `outbound_call`) | 1 |
| `httpx` | `client` | `python` | client (`outbound_call`) | 1 |
| `jdk` | `client` | `java`, `kotlin` | client (`outbound_call`) | 2 |
| `jpa` | `db_jvm` | `java`, `kotlin` | table/entity (`domain_entity`, `persistence_requirement`) | 6 |
| `jquery` | `client` | `javascript`, `tsx`, `typescript` | client (`backend_call`, `outbound_call`) | 1 |
| `laravel` | `auth`, `client`, `db_php`, `web_php` | `php` | endpoint, table/entity, client, auth (`access_control`, `authorization_rule`, `domain_entity`, `inbound_port`, `outbound_call`, `persistence_requirement`, `schema_migration`) | 11 |
| `mongoose` | `db_js` | `javascript`, `tsx`, `typescript` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `nestjs` | `auth`, `messaging`, `web_js` | `javascript`, `tsx`, `typescript` | endpoint, message, auth (`access_control`, `authorization_rule`, `consumed_event`, `inbound_port`, `published_event`) | 4 |
| `nethttp` | `client`, `web_go` | `go` | endpoint, client (`inbound_port`, `outbound_call`) | 3 |
| `nextjs` | `views`, `web_js` | `javascript`, `tsx`, `typescript` | endpoint, view (`inbound_port`, `user_facing_view`) | 4 |
| `node` | `client`, `web_js` | `javascript`, `tsx`, `typescript` | endpoint, client (`inbound_port`, `outbound_call`) | 2 |
| `php` | `client` | `php` | client (`outbound_call`) | 1 |
| `pinia` | `views` | `javascript`, `tsx`, `typescript` | view (`client_state`) | 1 |
| `rails` | `db_ruby`, `web_ruby` | `ruby` | endpoint, table/entity (`domain_entity`, `inbound_port`, `persistence_requirement`) | 8 |
| `react_router` | `views` | `javascript`, `tsx`, `typescript` | view (`user_facing_view`) | 3 |
| `requests` | `client` | `python` | client (`outbound_call`) | 1 |
| `reqwest` | `client` | `rust` | client (`outbound_call`) | 1 |
| `ruby` | `client` | `ruby` | client (`outbound_call`) | 1 |
| `sequelize` | `db_js` | `javascript`, `tsx`, `typescript` | table/entity (`domain_entity`, `persistence_requirement`) | 4 |
| `spring` | `client`, `web_jvm` | `java`, `kotlin` | endpoint, client (`inbound_port`, `outbound_call`) | 12 |
| `spring_amqp` | `messaging` | `java`, `kotlin` | message (`consumed_event`, `published_event`) | 6 |
| `spring_data` | `db_jvm` | `java`, `kotlin` | table/entity (`persistence_requirement`) | 2 |
| `spring_kafka` | `messaging` | `java`, `kotlin` | message (`consumed_event`, `published_event`) | 4 |
| `spring_security` | `auth` | `java`, `kotlin` | auth (`access_control`, `authorization_rule`) | 2 |
| `sqlalchemy` | `db_python` | `python` | table/entity (`domain_entity`, `persistence_requirement`) | 2 |
| `sqlmodel` | `db_python` | `python` | table/entity (`domain_entity`, `persistence_requirement`) | 2 |
| `svelte` | `views` | `javascript`, `tsx`, `typescript` | view (`client_state`) | 1 |
| `sveltekit` | `views`, `web_js` | `html`, `javascript`, `tsx`, `typescript` | endpoint, view (`inbound_port`, `user_facing_view`) | 2 |
| `swift` | `client` | `swift` | client (`outbound_call`) | 1 |
| `terraform` | `infra` | `hcl` | infra (`external_dependency`, `managed_resource`) | 2 |
| `typeorm` | `db_js` | `javascript`, `tsx`, `typescript` | table/entity (`domain_entity`, `persistence_requirement`) | 3 |
| `urllib` | `client` | `python` | client (`outbound_call`) | 1 |
| `vue_router` | `views` | `javascript`, `tsx`, `typescript` | view (`user_facing_view`) | 1 |
| `wordpress` | `client`, `web_php` | `php` | endpoint, client (`inbound_port`, `outbound_call`) | 7 |
| `zustand` | `state_js` | `javascript`, `tsx`, `typescript` | view (`client_state`) | 1 |

### 5. Below-Cut Languages & Frameworks (1.0.0 Scope Rules)

- **Language cut:** `>= 5%` in Stack Overflow 2026 with architectural structure (excludes Assembly, CSS; Bash/Shell and PowerShell are classified as `role: script`).
- **Web framework cut:** `F1` = `>= 5%` in SO 2026 for an in-scope language; `F2` = where no framework reaches `5%`, include `>= 10%` from the ecosystem survey (Go: JetBrains State of Go 2026 — Gin 48%, `net/http` 46%, chi 15%, Echo 13%, Fiber 13%), or the top SO 2026 entry where no dedicated survey exists (Rust: Axum 3.6%).
- **ORM / Client / Messaging / Auth cut:** follows official documentation of in-scope frameworks (Go ORM uses GORM; clients cover stdlib + official SDKs + Python `requests`).

#### Below-Cut Languages (Derived from `DP-01`)

- **Dart** (`.dart`): 4.9% in Stack Overflow 2026 (< 5%) — files stay `unparsed`, and related conclusions remain "undetermined".
- **Elixir** (`.ex`, `.exs`): 2.6% in Stack Overflow 2026 (< 5%) — files stay `unparsed`, and related conclusions remain "undetermined".
- **Nix** (`.nix`): 4.4% in Stack Overflow 2026 (< 5%) — files stay `unparsed`, and related conclusions remain "undetermined".
- **R** (`.r`): 4.5% in Stack Overflow 2026 (< 5%) — files stay `unparsed`, and related conclusions remain "undetermined".
- **Scala** (`.sc`, `.scala`): 2.2% in Stack Overflow 2026 (< 5%) — files stay `unparsed`, and related conclusions remain "undetermined".

#### Below-Cut Frameworks (`BELOW_CUT_FRAMEWORKS` — Not Modeled in 1.0.0)

| Framework | Survey Share | Cut Rule |
|---|---|---|
| **Nuxt** | 4.4% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Deno** | 4.0% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Symfony** | 4.0% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Fastify** | 3.5% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Hono** | 2.8% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Koa** | 0.9% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Remix** | < 5% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Drupal** | < 5% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Actix Web** | < 3.6% (SO 2026) | Rule F2 (Rust selects the top SO 2026 entry: Axum at 3.6%) |
| **Rocket** | < 3.6% (SO 2026) | Rule F2 (Rust selects the top SO 2026 entry: Axum at 3.6%) |
| **Quarkus** | 0.3% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **Phoenix** | Elixir 2.6% (SO 2026) | Host language is below the 5% SO 2026 cut |
| **Django REST Framework** | not split as a separate >= 5% entry (SO 2026) | Rule F1 (core Django is modeled at 11.3%) |
| **Ktor** | < 5% (SO 2026) | Rule F1 (< 5% in SO 2026) |
| **SolidJS** | < 5% (SO 2026) | Rule F1 (< 5% in SO 2026) |

### 6. Known Limitations (`LIMITATIONS`)

| Limitation | Scope | Pinned Regression Test (pytest node ID) |
|---|---|---|
| `codegraph` 1.6.5 is an external prerequisite (`AAF_CODEGRAPH_BIN`, `codegraph_bin`, or `PATH`); if the binary is missing or has a different version, harvested code files stay `unparsed`. | CodeGraph | `tests/test_codegraph_adapter.py::FailClosedTests::test_a_missing_binary_leaves_harvested_code_files_unparsed` |
| `ast-grep-py` publishes wheels for Windows x64/x86, Linux glibc x64/arm64, and macOS x64/arm64; Alpine (musl) and Windows ARM64 are not supported yet (missing package fails closed as `unparsed`). | ast-grep-py | `tests/test_stage1_astgrep.py::FailClosedTests::test_without_ast_grep_hcl_is_unparsed_and_doctor_says_so` |
| Blazor (`.razor`) and Razor Pages (`.cshtml`) are not parsed in 1.0.0 due to lack of a full Razor grammar separating `@page`/`@inject`/`@code`; files stay `unparsed`. | Razor / Blazor | `tests/test_codegraph_adapter.py::RegistryTests::test_the_fourteen_languages_and_three_hosts_have_the_code_index_parser` |
| Only literal names and paths (or same-file immutable string constants) are resolved; routes or URLs assembled from variables or dynamic expressions stay `undecided`. | Route literals | `tests/test_stage1_framework_models.py::FrameworkModelHarnessTests::test_case04_non_literal_argument_is_undecided_with_a_reason` |
| Route prefixes attached from another file (mount, include, global prefix) are not stitched across files; only same-file prefixes are joined. | Route prefixes | `tests/test_stage1_framework_models.py::FrameworkModelHarnessTests::test_case07_same_file_prefixes_join_with_exactly_one_slash` |
| `.h` header files are always parsed as C syntax (never heuristically guessed as C++ from content). | C headers | `tests/test_stage1_astgrep.py::ErrorGuardTests::test_php_with_inline_html_and_c_headers_with_cpp_are_not_false_errors` |
| A syntax error in a GraphQL document yields one `parse_error` for the file because `graphql-core` stops on the first error (no partial recovery); JS/TS `gql` tagged templates are not parsed yet. | GraphQL | `tests/test_stage1_parsers_corpus.py::ParserCorpusTests::test_malformed_corpus_files_yield_parse_error_without_crash` |
| External `$ref` pointers in OpenAPI/JSON Schema are not dereferenced and stay `undecided`. | OpenAPI / JSON Schema | `tests/test_stage1_parsers_corpus.py::ParserCorpusTests::test_every_corpus_file_matches_expected_units_and_anchors` |
| Only core Kubernetes workloads (`apps/v1` Deployment/StatefulSet/DaemonSet/ReplicaSet, `batch/v1` Job/CronJob, `v1` Pod) emit `deployable_unit`; CRDs and other kinds carry an `undecided` reason. | Kubernetes | `tests/test_stage1_parsers_corpus.py::ParserCorpusTests::test_every_corpus_file_matches_expected_units_and_anchors` |
| `go.mod`: `replace` and `exclude` directives are ignored; lines marked `// indirect` are not treated as direct dependencies. | Go manifests | `tests/test_stage0_facts_and_selection.py::ManifestReaderTests::test_go_mod_direct_requirements_only` |
| The "dependency must be imported" filter applies to Python, JS/TS, and Go (other ecosystems count declared manifest dependencies). | Import filter | `tests/test_source_imports.py::ImportSyntaxTests::test_the_filter_languages_are_read_by_the_code_index` |
| Git `core.ignorecase` and global machine ignores (`core.excludesFile`) are not emulated; only workspace `.gitignore` files and `.git/info/exclude` are read. | Git ignore scope | `tests/test_infra_libraries.py::test_nested_gitignore_info_exclude_and_character_class_without_git` |
| Prisma schemas (`.prisma`) are not parsed in 1.0.0 because no pure-Python offline library exists (no hand-written parser, no runtime download); files stay `unparsed` and related demands stay "undetermined". | Prisma | `tests/test_stage1_framework_demands.py::PersistenceModelTests::test_out_of_scope_persistence_is_not_modelled` |
| Helm templates (`{{ }}`) are not valid YAML and are not parsed in 1.0.0 (reported as `parse_error`), alongside Kustomize, Pulumi, CloudFormation, CDK, and Serverless Framework. | IaC templates | `tests/test_stage1_parsers.py::SchemaTests::test_unrelated_json_is_undecided_and_broken_yaml_is_reported` |

### 7. Kept Hand-Written Readers (`KEPT_READERS`)

| Format | Module (`symbol`) | Rationale |
|---|---|---|
| `go.mod` | `architect_framework/application/stages/stage0_facts.py` (`_go_mod`) | No standard offline Python library for `go.mod`; simple line-oriented grammar following the Go module spec. |
| `build.gradle` (Groovy) | `architect_framework/application/stages/stage0_facts.py` (`_gradle`) | `ast-grep-py` does not ship a Groovy grammar (`build.gradle.kts` is parsed via Kotlin AST through `ast-grep-py`). |
| Mermaid (`.mmd`, `.mermaid`) | `architect_framework/application/stages/stage1_parsers_diagram.py` (`DiagramParser`) | No suitable pure-Python offline parser without pulling heavy JS/native runtimes; supports line-by-line recovery. |
| PlantUML / C4-PlantUML (`.puml`, `.plantuml`, `.iuml`) | `architect_framework/application/stages/stage1_parsers_plantuml.py` (`parse_plantuml`) | No pure-Python offline parser without Java/Graphviz dependencies; supports line recovery and C4-PlantUML macros. |
<!-- aaf:language-support:end -->

---

## Safe Upgrades & Data Preservation

- **User documents are never overwritten:** `architecture/**`, specs, and project sources are preserved by read-only onboarding and installation checks. Runs write approved architecture pages.
- **Incompatible state:** back up `.aaf/` before taking recovery action. See [Recovery](docs/operator/RECOVERY.md).
- **Building & installing a local wheel:** `dist/` is git-ignored build output. Build and install locally with:

  ```bash
  python scripts/package_wheel.py
  python -m pip install dist/architect_agent_framework-1.0.0-py3-none-any.whl
  ```

---

## CodeGraph v1.6.5 (Required for Source Code Harvesting in Stage 1)

Stage 1 uses [CodeGraph](https://github.com/colbymchenry/codegraph) **v1.6.5** to index source symbols and imports. Document-only workspaces can proceed without it. AAF does not install the CLI automatically.

With Node.js and npm installed, follow the [CodeGraph setup instructions](docs/operator/INSTALL.md#source-code-harvesting) for POSIX or PowerShell. Set `AAF_CODEGRAPH_BIN` to the executable, or configure `codegraph_bin` in `.aaf/config.json` or `~/.aaf/config.json`. The version command must print `1.6.5`.

---

## Four-Layer Hexagonal Architecture

- `architect_framework/domain/`: pure models, `AafError`, and port protocols.
- `architect_framework/application/`: security kernel (`state_seal`, `atomic_commit`, `lease_manager`, `path_guard`), 11-state Run FSM, and Stages 0–4.
- `architect_framework/infrastructure/`: `ContractRepository`, `HarnessRegistry`, dynamic `catalog_deriver` (deriving `document-tree`, `page-classes`, and `evidence-vocabulary` live from `exported_skills/`), `UnifiedJevGateway`, `TypesafeTransport` / `OpenAICompatibleTransport`, `SecretScanner`, and `SkillBridge`.
- `architect_framework/interfaces/`: composition root (`bootstrap.py`), CLI (`architect-runtime` / `architect-cli`), 11-tool stdio MCP server (`architect_framework/interfaces/mcp/server.py`), and host hooks.

---

## Local Verification & Test Suites

```bash
# Static lint, typecheck, generators, contract preflight, import boundaries, and DSH plugin tests
python scripts/dev_check.py

# Full reproducible build check and offline T1 + T2 test suites
python scripts/dev_check.py --full

# Offline receipt & gate verification on any completed workspace
architect-runtime verify .
```

---

## Runtime & Frame Boundaries

- `exported_skills/` is the single source of truth for skill frames, shared assets (`exported_skills/_shared/`), and the dynamically derived `document-tree`, `page-classes`, and `evidence-vocabulary` catalogs — all verified via `catalog_digest` against schemas in `contracts/schemas/`.
- Extend with your own frames cleanly via `architect-runtime skills new <domain|archetype|task> <id> --root <path>` and `architect-runtime config add skill-root <folder>`.
- Tree approvals bind cryptographically to the exact `plan_digest` via structured `architect_ask_user` / `ask-user` choices (`approve`, `reject`, or `defer`); free text such as `"yes"` is never accepted.

---

## License & Credits

MIT License — Copyright (c) 2026 **Kyanor Team**. See [LICENSE](LICENSE), [NOTICE](NOTICE), and [CONTRIBUTORS.md](CONTRIBUTORS.md).
