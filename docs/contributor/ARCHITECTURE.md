# Architecture — Architect Agent Framework (v1.0.0)

This guide provides a one-page map of the public Architect Agent Framework runtime, module layers, execution loop, and extension points.

---

## 1. Package layers and dependency rule

Dependencies point strictly inward and are enforced by `python scripts/check_import_contracts.py`:

| Layer / Surface | Path | Responsibilities | May import |
|---|---|---|---|
| **Domain** | `architect_framework/domain/` | Pure models (`models/`), port protocols (`ports/`), task specifications (`specifications/`), typed errors (`errors.py`), condition evaluation (`conditions.py`), credential/identity utils (`utils/`) | `domain/`, stdlib, `jsonschema` |
| **Application** | `architect_framework/application/` | Run lifecycle (`orchestrator.py`, `run_service.py`, `run_identity.py`), FSM (`fsm/`), Stages 0–4 (`stages/`), security/commit kernel (`kernel/`), decision rails (`decision_ladder.py`, `decision_rail.py`), interactions (`interaction_service.py`), `documents/`, `change/`, `read_models/` (`user_view.py`, `run_report.py`, `state_projections.py`), `workspace_layout.py` | `domain/` (adapters via `application/ports.py` and `domain/ports/`) |
| **Infrastructure** | `architect_framework/infrastructure/` | Concrete adapters: `contracts/repository.py`, `harnesses/registry.py`, `llm/` (`jev_transport.py`, `unified_jev_gateway.py`, `decision_transport.py`, `key_store.py`), `security/secret_scanner.py`, `skills/` (`skill_roots.py`, `root_discovery.py`, `frame_merge.py`, `catalog_deriver.py`, `frame_catalog.py`, `frame_scaffold.py`, `asset_resolver.py`), `code_index/codegraph_adapter.py` | `domain/` |
| **Interfaces** | `architect_framework/interfaces/` | Single composition root (`bootstrap.py`), CLI (`cli/main.py`, `cli/onboarding.py`), MCP server (`mcp/server.py`, `tool_registry.py`, `tools_run.py`, `tools_jobs.py`, `tools_observe.py`), hooks (`hooks.py`, `hook_protocol.py`, `hook_scope.py`), `runtime_config.py`, `workspace_resolution.py` | `application/`, `infrastructure/`, `domain/` |
| **DSH Cordis Plugin** | `integrations/dsh/` | Native ES-module JavaScript plugin (`src/index.js` → `lib/index.js`) for DeepSeek Harness, invoking `architect-runtime hook ... --harness dsh` | Host Cordis peers (`package.json`) |

Key invariants enforced in `scripts/dev_check.py` and CI:

- Zero host SDK dependencies (`anthropic`, `openai`, `claude_agent_sdk`, `openai_agents`) inside `architect_framework/`.
- All `.aaf/` runtime paths resolve through `architect_framework/application/workspace_layout.py` (`contracts/workspace-layout.yml`).
- All runtime contracts are indexed in `contracts/index.yml` and verified by `ContractRepository.preflight_check()`.

---

## 2. The run loop (`start -> step -> dispatch -> job_complete -> finalize`)

The CLI (`architect_framework/interfaces/cli/main.py`) and the 11-tool stdio MCP server (`architect_framework/interfaces/mcp/server.py`) share the same application services:

1. **`start`** (`architect_run_start` / `architect-runtime start` -> `RunService.start`): acquires the workspace run lock (`kernel/state_seal.py`), reconciles/recovers journal state (`kernel/atomic_commit.py`, `fsm/run_fsm.py`), binds workspace identity and pins `catalog_digest` (`application/catalog_pin.py`, `run_identity.py`), and initializes Stage 0 (source inventory, facts, contexts).
2. **`step`** (`architect_run_step` / `architect-runtime step` -> `UltraThinLeader.step` + `StageExecutionService`): advances `RunFSM` along `contracts/pipeline-fsm.yml`, runs deterministic stage checks (Stages 0–4), invokes `decision_ladder.py` (rule -> Rail A JEV/OpenAI-compatible -> Rail B reviewer -> human choice), and returns an `ActionEnvelope` (`DISPATCH`, `ASK_USER`, `FINALIZE`, `WAIT`, or `BLOCKED` with `user_view`). Open requests are settled via `architect_ask_user` / `ask-user`.
3. **`dispatch`** (`application/dispatch.py`, `dispatch_strategy.py`, `stages/stage3_pointer_prompt.py`): prepares host-shaped batch or per-job `host_call` envelopes (`one_call` for DSH `workflow`, `per_job` for hosts such as Claude Code `Task`) with compact pointer prompts and single-use job leases (`kernel/lease_manager.py`, `kernel/lease_store.py`).
4. **`job_complete`** (`architect_job_complete` -> `interfaces/mcp/tools_jobs_order.py` & `tools_jobs_checks.py`): executes fail-closed verification (subagent/role check, lease signature/expiry, `PathGuard` containment, write-scope enforcement, secret scan, page structure/anchoring checks) and commits pages atomically (`kernel/atomic_commit.py`, `documents/revisions.py`), reinforced by host pre-tool hooks / Cordis guards and post-wave audit.
5. **`finalize`** (`architect_run_finalize` / `architect-runtime finalize` -> `stages/stage4_verify.py`, `stage4_receipt.py`): recomputes Stage 4 DAG/citation/consistency checks (`stage4_dag.py`, `stage4_citations.py`), writes `architecture/RUN-REPORT.md` (`read_models/run_report.py`), signs an Ed25519 completion receipt (`aaf-completion-receipt/v2`), and supports offline re-verification via `architect-runtime verify`.

---

## 3. Repository map

| Path | Role |
|---|---|
| `architect_framework/` | Core Python package (`domain/`, `application/`, `infrastructure/`, `interfaces/`) |
| `contracts/` | YAML & JSON Schema definitions for pipeline FSM, workspace layout, runtime defaults, error catalog, harnesses, and validation schemas (`exported_skills/` supplies the Contract `2.2` frames from which document tree, page classes, and evidence vocabulary are derived live) |
| `exported_skills/` | Open Core Agent Skills Contract `2.2` descriptor leaves (`domains/`, `tasks/`), leader runtime skill (`architect-runtime/`), and shared references/assets (`_shared/`) |
| `agents/`, `commands/`, `hooks/`, `.claude-plugin/`, `.codex-plugin/`, `.dsh/` | Host plugin manifests, command prompts, leader/worker agent definitions, and generated DSH mirrors |
| `integrations/dsh/` | DeepSeek Harness Cordis plugin source and Node test suite |
| `examples/` | `examples/healthgrid_portfolio/` (multi-domain enterprise portfolio SRS with live Stage 2 tree artifacts) |
| `scripts/` | Build, audit, packaging, generator sync/check, and `dev_check.py` CI mirror scripts |
| `docs/` | Operator, authoring, compatibility, and contributor documentation |
| `tests/` | Unit, contract, packaging, and hermetic E2E test suites |

---

## 4. How to extend AAF

### Add or customize a frame (Domain or Task)
See [Frame & Skill Root Authoring Guide](../reference/AUTHORING.md):
1. Scaffold a frame in your own user skill root without modifying core code:
   `architect-runtime skills new <domain|archetype|task> <id> --root <path>`
2. Register the skill root with `architect-runtime config add skill-root <path>` (or `AAF_SKILL_ROOTS`).
3. Verify discovery, schema derivation, and workspace health with `architect-runtime skills list` and `architect-runtime doctor`.

### Add a harness descriptor
1. Add `contracts/harnesses/<id>.yml` conforming to `contracts/schemas/harness_descriptor.schema.json` (`schema_version: aaf-harness-descriptor/v18.1`).
2. Keep `host_verified: false`, `evidence_ref: null`, and `conformance: experimental` until stored real-host T3 evidence exists.
3. Verify with `python -m pytest -q tests/test_harness_experimental.py`.

### Add an error code
1. Add the `ERR-*` entry to `contracts/error-catalog.yml` (LF line endings) with `severity`, `retryable`, `category`, `safe_diagnostics`, `next_action`, and optional `recovery`, and update [docs/operator/RECOVERY.md](../operator/RECOVERY.md) if operator guidance changes.
2. Raise the typed code explicitly from `architect_framework/` or a shipped validator script.
3. Verify completeness with `python -m pytest -q tests/test_error_catalogue_is_complete.py`.

### Add a unit or E2E journey test
1. Add tests under `tests/` or `tests/e2e/` using `tests/e2e/host_driver.py` (`HostDriver`) and sample project fixtures under `tests/e2e/projects.py` + `tests/fixtures/projects/`.
2. Assert `user_view`, state transitions, write-guard denial, or completion receipt invariants cleanly offline.

---

## 5. Local pre-PR verification

Run the local CI mirror before opening a PR:
- `python scripts/dev_check.py` — fast compilation, `ruff`, `mypy`, generated hook/agent/host checks, import/zero-heuristic/leak checks, notice verification, contract preflight, and `integrations/dsh` build + Node tests.
- `python scripts/dev_check.py --full` — adds reproducible wheel/bundle checks and full `pytest` T1 and T2 suites.
