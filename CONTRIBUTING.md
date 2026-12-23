# Contributing to Architect Agent Framework

Thank you for contributing to Architect Agent Framework (`1.0.0`). This guide covers local setup, test tiers, PR rules, and short playbooks for each extension point.

Start by reading [docs/contributor/ARCHITECTURE.md](docs/contributor/ARCHITECTURE.md) for the four-layer map, the run loop (`start -> step -> dispatch -> job_complete -> finalize`), and where each runtime contract lives in code.

### Your first contribution

You do not need to know the runtime internals to help. Start with a documentation correction, a reproducible bug report using a small synthetic project, a translation, or a test for a known limitation. For larger changes, open an issue first and agree on scope. Browse [open issues](https://github.com/ldqanh1408/architect-agent-framework/issues), fork the repository, create a topic branch, make a focused change and open a pull request with the checks you ran. Do not include proprietary source, credentials or private workspace state.

See [CONTRIBUTORS.md](CONTRIBUTORS.md) for recognition and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for community expectations.

---

## 1. Developer setup

Create a Python `>= 3.12` virtual environment and install the locked runtime dependencies, then the editable package and development extras:

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements.lock.txt
python -m pip install -e ".[dev]"
```

Node.js (matching `integrations/dsh/package.json` `engines` / peer setup) is only required when modifying `integrations/dsh/`. No `Makefile` or pre-commit framework is used; one Python script (`scripts/dev_check.py`) works on both Linux and Windows.

---

## 2. Local verification and test tiers

Run the local CI mirror before opening a PR:

```bash
python scripts/dev_check.py
```

`scripts/dev_check.py` runs `compileall`, `ruff check`, `mypy`, all generator `--check` scripts, contract preflight checks, import boundary checks, invariant checks, hygiene checks, and `integrations/dsh/` build + tests (skipping the Node step with a clear message when Node is absent and `integrations/dsh/` is untouched).

### Test tiers a PR must pass

| Tier | Command | When required |
|---|---|---|
| **Quick CI checks** | `python scripts/dev_check.py` | Every PR |
| **T1 (unit & integration)** | `python -m pytest -q --ignore=tests/e2e` | Every runtime/contract PR |
| **T2 (hermetic E2E journeys)** | `python -m pytest -q tests/e2e` | Every PR touching stages, FSM, hooks, MCP, or CLI |
| **Full local CI mirror** | `python scripts/dev_check.py --full` | Recommended before ready-for-review |
| **DSH Cordis plugin** | `node integrations/dsh/scripts/build.mjs --check` and `node --test integrations/dsh/test/plugin.test.mjs` | Any PR touching `integrations/dsh/` |

**How to run one journey (T2):**

```bash
python -m pytest -q tests/e2e/test_gj1_fresh_project_to_finalized.py
```

**No API key or secret is needed for tests.** CI and local tests run on Rail B or offline cassette/stub transports with `AAF_DECISION_API_KEY=""`. A test that requires a live key is a bug.

---

## 3. Architectural rules for contributors

1. **Dependencies point inward (`scripts/check_import_contracts.py`):**
   `domain` imports only stdlib, `jsonschema`, and `domain`. `application` and `infrastructure` depend on `domain` only. `interfaces` wires everything in `architect_framework/interfaces/bootstrap.py`.
2. **Contracts stay registered in `contracts/index.yml` (and skill-derived contracts stay derived):**
   Framework-owned contracts live in `contracts/` and must be registered in `contracts/index.yml` with a schema and live consumer. `document-tree`, `page-classes`, and `evidence-vocabulary` are derived dynamically from `exported_skills/` (`skill-contract.yml`, `workspace-template.yml`, and `_shared/contracts/base-skill-contract.yml`) — never commit static duplicates under `contracts/`.
3. **Fail closed:**
   Never swallow exceptions (`except Exception: pass`) or return empty defaults for missing/corrupt inputs. Raise a typed `AafError` with a code from `contracts/error-catalog.yml`.
4. **No secret reads or leaks:**
   Never open secret-like files (`.env`, `*.pem`, `*.key`, `id_*`, `*credentials*`, `secrets.json`) outside `architect_framework/infrastructure/llm/key_store.py`. Use synthetic fake values in tests.
5. **Preserve line endings:**
   Use LF (`\n`) across Python, Markdown, JSON, and YAML files (pinned via `.gitattributes`).

---

## 4. Pull request rules & review workflow

- **Small and focused:** One topic per PR (`Bug fix`, `Feature / enhancement`, `Frame or skill descriptor change`, or `Docs / CI / tooling only`), matching `.github/PULL_REQUEST_TEMPLATE.md`.
- **Tests included:** Add or update unit/journey tests covering behaviour changes.
- **User-facing text checked:** Do not expose internal `.aaf/` paths, FSM state ids, DP ids, or raw JSON in `user_view`, `commands/*.md`, or user docs. Verify with:
  ```bash
  python -m pytest -q tests/test_user_view.py tests/test_command_prompts.py
  ```
- **No CLA required:** By submitting a pull request, you agree that your contributions are licensed under the project's MIT [LICENSE](LICENSE).
- **Maintainer & review:** `@ldqanh1408` (see `.github/CODEOWNERS`) is the repository maintainer and reviews pull requests.
- **Issue labels:** `bug`, `enhancement`, `harness:<id>`, `area:runtime`, `area:frames`, `area:docs`, `area:plugin`, `good first issue`, `needs repro`.

---

## 5. Contributing frames vs core runtime

If you are authoring custom domain, archetype, or task frames for your own projects or teams, **keep them in your own skill root**, not in this repository:

```bash
architect-runtime skills new <domain|archetype|task> <id> --root <path>
architect-runtime config add skill-root <path>
architect-runtime skills list
```

Open a PR here only when fixing a bug or descriptor defect in the bundled frames under `exported_skills/`. For any frame change PR, include the `architect-runtime skills list` output before and after in the PR template.

---

## 6. Extension playbooks

### Playbook 1: Add a page class or form
1. Declare the page class on the owning skill's `workspace-template.yml` / `skill-contract.yml` (and shared profile/form rules in `exported_skills/_shared/contracts/base-skill-contract.yml`, validated against `contracts/schemas/page-classes.schema.json`).
2. Add the matching template or form guidance file under `exported_skills/_shared/assets/` (for standard kebab names `output-template-<page-class>.md`, the runtime resolves it automatically).
3. Verify:
   ```bash
   python -m pytest -q tests/test_page_class_catalog.py tests/test_form_check.py
   ```

### Playbook 2: Add a bundled or local frame
1. Scaffold a valid frame with all runtime-read fields commented:
   ```bash
   architect-runtime skills new domain <id> --root <path>
   ```
2. Verify discovery and doctor checks:
   ```bash
   architect-runtime skills list
   architect-runtime doctor
   ```

### Playbook 3: Add a JEV decision point with cases & cassette
1. Add labelled gold, negative, and adversarial cases under `tests/eval/dp/<DP>/cases.jsonl`.
2. Record the offline cassette using your own `AAF_DECISION_API_KEY` via `python scripts/record_jev_answers.py` (never commit keys).
3. Verify offline cassette replay and option-order invariance:
   ```bash
   python -m pytest -q tests/test_jev_gate.py tests/test_jev_option_order.py
   ```

### Playbook 4: Add a harness descriptor
1. Add `contracts/harnesses/<id>.yml` conforming to `contracts/schemas/harness_descriptor.schema.json`.
2. Keep `host_verified: false`, `evidence_ref: null`, and `conformance: experimental` until a real stored trace exists.
3. Verify:
   ```bash
   python scripts/dev_check.py
   python -m pytest -q tests/test_harness_experimental.py
   ```

### Playbook 5: Add an error code
1. Add the `ERR-*` entry to `contracts/error-catalog.yml` (LF endings), and raise it explicitly from shipped Python code.
2. Update `docs/operator/RECOVERY.md` to match and verify:
   ```bash
   python -m pytest -q tests/test_error_catalogue_is_complete.py
   ```

### Playbook 6: Add a journey
1. Add `tests/e2e/test_<name>.py` extending `tests/e2e/host_driver.py` (`HostDriver`) and sample project fixtures in `tests/e2e/projects.py`.
2. Run your new journey directly with `python -m pytest -q tests/e2e/test_<name>.py`.
