# Rail and Decision Model Configuration

Architect resolves architectural decision points through two rails:

- **Rail A:** an automated decision model (`jev` or an `openai-compatible` endpoint) using the confidence threshold defined for each decision point in `contracts/dp/`.
- **Rail B:** a reviewer job dispatched through the harness, or an explicit chat/CLI interaction (`ask-user`) when the decision remains open.

## Quick start

To use an OpenAI-compatible decision model, replace the example base URL and model ID with your provider's values. The client appends `/chat/completions`. Enter your API key at the hidden prompt.

```bash
architect-runtime config set decision-model openai-compatible --base-url https://models.example/v1 --model my-model
architect-runtime config set-key decision
architect-runtime config --setting rail.decision_model
architect-runtime config --setting limits.decision_timeout_s
```

To use the default TypeSafe JEV provider, select it and supply the decision API key.

```bash
architect-runtime config set decision-model jev
architect-runtime config set-key decision
```

These commands save user settings. Workspace settings and environment variables take precedence. In `auto` mode, the runtime uses Rail B if the selected provider has no key. Set the rail to `b` to skip model calls entirely.

## 1. Rail modes (`decision-rail`)

| Mode | Behaviour |
|---|---|
| `auto` *(default)* | Uses Rail A when an active API key is found for the selected decision model; otherwise uses Rail B directly without making network calls |
| `a` | Always asks Rail A first; if no key is configured (`key_missing`) or Rail A fails (`timeout`, `http_4xx`, `http_5xx`, `malformed`, `abstain`), records `rail_fallback_reason` and falls back to Rail B |
| `b` | Never calls Rail A, even if an API key is set |

## 2. Decision models (`decision-model`)

- **`jev` *(default)*:** TypeSafe System One endpoint (`https://api.typesafe.ai/v1/systemone`, default model `jev-latest`, max `120,000` characters per state payload, default `60.0` s timeout). Supports single-request multi-option `noul` scoring.
- **`openai-compatible`:** any OpenAI-compatible chat completions endpoint over `https://` (plain `http://` is permitted **only** on loopback hosts such as `localhost`, IPv4 loopback, or `[::1]`; non-loopback `http://` fails closed with `ERR-CONFIG-VALUE-INVALID` / `ERR-JEV-TRANSPORT-INSECURE`). Requires both `--base-url` and `--model`. Non-JEV models are labeled `your model <id>, not measured` in `architecture/RUN-REPORT.md`.

### Native System One / JEV-class decision models (no text generation)

Native decision models accept a `state` plus typed `noul`/`choice`/`score` questions and return probabilities in a single forward pass. Because `decision-model jev`'s egress allowlist permits `https://api.typesafe.ai/v1/systemone` and loopback (`http://127.0.0.1:<port>/...` / `localhost` / `[::1]`), local System One servers work natively. Model names and free tiers below are external ecosystem examples and may change by provider:

| Model / Provider | Endpoint / Protocol | Free / Open Access | How to use in AAF today |
|---|---|---|---|
| **NVIDIA Nemotron 3.5 Decision 8B** (`nvidia/nemotron-3.5-decision-8b`) | `/v1/systemone` & `/v1/decisions` | Free open weights (OpenMDW 1.1) + free preview at `build.nvidia.com` (`https://integrate.api.nvidia.com/v1/systemone`) | **Local today:** `ollama pull nemotron-3.5-decision:8b` (or local vLLM/SGLang/NIM), then set `AAF_JEV_ENDPOINT=http://127.0.0.1:11434/v1/systemone`, `AAF_JEV_MODEL=nemotron-3.5-decision:8b`, `AAF_DECISION_API_KEY=ollama` |
| **Cloudflare Clef / Clef-Flash / Clef 2** | `/v1/systemone` | Free open weights (Apache 2.0) + Workers AI 10,000 free Neurons/day | **Local today:** Ollama `>= 0.35.1` (`ollama pull clef-flash` / `clef`) with `AAF_JEV_ENDPOINT=http://127.0.0.1:11434/v1/systemone` |
| **Perplexity Decider v1.3 / Flash v1.3** · **Amazon Strands Decider 2B** · **Laya / Kev** | `/v1/systemone` (local) | Free open weights (Apache 2.0; Strands Decider 2B runs on CPU / Apple MLX) | **Local today:** self-host via Ollama `>= 0.35.1` / vLLM / SGLang / llama.cpp on loopback `/v1/systemone` |
| **TypeSafe System One (JEV)** *(default Rail A)* | `https://api.typesafe.ai/v1/systemone` | Hosted API (`jev-latest` / `jev-1.14.0` / `jev-1.16`, free output tokens) | **Built-in:** `architect-runtime config set decision-model jev` + `set-key decision` |
| **Alibaba Cloud Decision Model Preview** (Model Studio / Bailian) | `/compatible-mode/v1/systemone` | Free during preview (Beijing & Singapore regions) | JEV-compatible wire format; requires a local loopback proxy until remote System One endpoints are opt-in |
| **Google Gemini Decision 2** (`gemini-decision-2`) | Gemini Decisions API (`v1beta`) | Free prototyping tier in Google AI Studio | Separate `v1beta` Decisions schema (for out-of-the-box Gemini free tier today, use Gemini Flash via `openai-compatible` below) |

### Free & zero-cost OpenAI-compatible Rail A providers (out of the box)

You can run Rail B completely free with **no API key** (your active host harness handles reviewer turns). For automated Rail A decisions via `decision-model openai-compatible`, these active free/local tiers work out of the box:

| Provider | Kind | Base URL (`--base-url`) | Notes |
|---|---|---|---|
| **Ollama / LM Studio / llama.cpp (local)** | `openai-compatible` | `http://127.0.0.1:11434/v1` / `http://127.0.0.1:1234/v1` | 100% local & private; loopback `http://` allowed (use any placeholder key such as `ollama`) |
| **NVIDIA NIM (free developer tier)** | `openai-compatible` | `https://integrate.api.nvidia.com/v1` | Free prototyping API key at `build.nvidia.com` |
| **Google AI Studio (Gemini free tier)** | `openai-compatible` | `https://generativelanguage.googleapis.com/v1beta/openai` | No credit card; free Gemini Flash / Flash-Lite / Gemma 4 |
| **Groq (free tier)** | `openai-compatible` | `https://api.groq.com/openai/v1` | No credit card; ~1,000 free req/day on open models |
| **OpenRouter (`:free` models)** | `openai-compatible` | `https://openrouter.ai/api/v1` | No credit card; `:free` routed models (e.g. `nvidia/nemotron-3.5-lightning:free`) |
| **Cloudflare Workers AI** | `openai-compatible` | `https://api.cloudflare.com/client/v4/accounts/<ACCOUNT_ID>/ai/v1` | No credit card; 10,000 free Neurons/day |
| **SambaNova Cloud / SiliconFlow** | `openai-compatible` | `https://api.sambanova.ai/v1`, `https://api.siliconflow.cn/v1` | Free developer tiers (SiliconFlow accessible in China/Asia) |

## 3. Configuration precedence

Every setting resolves in strict priority order (highest wins), reported by `architect-runtime config`:

1. **Environment variables** (`environment`)
2. **Workspace config / secrets** (`.aaf/config.json`, `.aaf/secrets.json`)
3. **User config / secrets** (`~/.aaf/config.json`, `~/.aaf/secrets.json`)
4. **Contract defaults** (`contract`)
5. **Declared defaults** (`declared_default`)

Note: `.env` files in a workspace are **never** loaded by the runtime.

## 4. CLI commands (`architect-runtime config`)

Inspect effective settings, origins, and consumers (API keys print only `SET` or `UNSET`, never values):

```bash
architect-runtime config
architect-runtime config --setting rail.mode
architect-runtime config --setting rail.effective
architect-runtime config --setting rail.decision_model
```

Set the document language (`document-language`), or set the rail mode (omit `--here` for user-level `~/.aaf/config.json`, or pass `--here` with global `--workspace` for workspace-level `.aaf/config.json`):

```bash
architect-runtime config set decision-rail auto
architect-runtime --workspace <dir> config set decision-rail b --here
architect-runtime config set document-language en
```

Store or remove the decision API key securely (no CLI argument accepts a key value — enter via hidden prompt or pipe via `--stdin`; files are written atomically with owner-only permissions; `decision` is the single default key name and may be omitted):

```bash
architect-runtime config set-key --stdin
architect-runtime config set-key decision --stdin
architect-runtime --workspace <dir> config set-key decision --here --stdin
architect-runtime config remove-key decision
architect-runtime --workspace <dir> config remove-key decision --here
```

## 5. Environment variable reference

| Variable | Applies to | Notes |
|---|---|---|
| `AAF_DECISION_RAIL` | `rail.mode` | `auto`, `a`, or `b` |
| `AAF_DECISION_MODEL` | `rail.decision_model` | `jev` or `openai-compatible` |
| `AAF_DECISION_BASE_URL` | `rail.decision_base_url` | `https://` URL (or loopback `http://`) for `openai-compatible` |
| `AAF_DECISION_MODEL_ID` | `rail.decision_model_id` | Model id sent to `openai-compatible` |
| `AAF_DECISION_API_KEY` | `rail.decision_key` | Single API key used by the active decision model (`jev` or `openai-compatible`) |
| `AAF_JEV_ENDPOINT` | `rail.jev_endpoint` | Override default JEV endpoint |
| `AAF_JEV_MODEL` | `rail.jev_model` | Override default JEV model (`jev-latest`) |
| `AAF_DECISION_TIMEOUT` | `limits.decision_timeout_s` | Positive, finite seconds for either provider. Default is 60 seconds. |
| `AAF_JEV_TIMEOUT` | `limits.jev_timeout_s` | JEV timeout fallback when `AAF_DECISION_TIMEOUT` is missing or invalid. Invalid values fall back to 60 seconds. |
| `AAF_MAX_PARALLEL` | `dispatch.max_parallel` | Optional positive integer cap for concurrent worker jobs per dispatch batch (parallel harnesses default to host-managed / unbounded `null`). |
| `AAF_PYTHON` | plugin hook manifests | Python executable invoked by Claude Code / Codex hook commands (defaults to `python3`). |
| `AAF_HOOK_BUDGET_S` | `interfaces/hook_protocol.py` | Timeout budget (in seconds) for pre-tool hook decisions. |
| `DSH_HOME` | `interfaces/harness_install.py` | Override DeepSeek Harness home directory (defaults to `~/.dsh`). |

## 6. Additional runtime settings (`skill-root` and `codegraph_bin`)

- Add or remove user skill root directories:

  ```bash
  architect-runtime config add skill-root <folder>
  architect-runtime config remove skill-root <folder>
  architect-runtime skills list
  ```

- Override multiple skill roots via `AAF_SKILL_ROOTS` (replaces `skill_roots` from `~/.aaf/config.json`).
- Point CodeGraph to an explicit binary via `AAF_CODEGRAPH_BIN`, or `"codegraph_bin"` in workspace `.aaf/config.json` / user `~/.aaf/config.json`.
