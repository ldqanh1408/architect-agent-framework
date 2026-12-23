# Frequently asked questions

## What is AAF for?

AAF creates and verifies architecture documentation from project sources using a coding-agent host. It is useful for onboarding, architecture reviews, handover and documentation maintenance. It does not replace engineering judgment or guarantee the documented application is correct.

## Do I need a paid model or a JEV key?

No. AAF has no usage fee. Rail B runs offline by default using your host's reviewer agent with zero API keys. Rail A is optional and works with native System One decision models (TypeSafe JEV, or locally hosted open-weight models like NVIDIA Nemotron 3.5 Decision 8B and Cloudflare Clef-Flash via Ollama `/v1/systemone`) as well as free or local OpenAI-compatible endpoints (Ollama, LM Studio, NVIDIA NIM free developer tier, Google AI Studio Gemini free tier, Groq, OpenRouter `:free`, Cloudflare Workers AI, SambaNova, SiliconFlow) via a single key (`AAF_DECISION_API_KEY`). See [rail configuration](RAIL_CONFIGURATION.md) and [privacy](../../PRIVACY.md).

## Which host should I start with?

Claude Code and DeepSeek Harness are the primary integration candidates. Neither is live-host-certified yet; other descriptors are experimental. Read the [support matrix](SUPPORT_MATRIX.md) and [host limits](HOST_LIMITS.md) before use.

## Does it change my code?

Architecture output is written under `architecture/`, with local runtime state under `.aaf/`. The runtime enforces its own write boundaries, but host shell inspection is advisory, not an operating-system sandbox. See [data retention](DATA_RETENTION.md).

## How can I try it without exposing company code?

Use the [HealthGrid Portfolio SRS example](../../examples/healthgrid_portfolio/) in a separate test workspace. Follow [installation](INSTALL.md) and [first run](FIRST_RUN.md). Do not share private source or credentials in issues.

## How can I tell whether the run actually finished?

Read the run report and verify the completion receipt using the offline verification command described in [first run](FIRST_RUN.md). A status note alone is not evidence of a completed run.

## Where do I report a problem?

Run `architect-runtime doctor`, inspect and redact output, then follow [support](../../SUPPORT.md). Security vulnerabilities must be reported privately via [SECURITY.md](../../SECURITY.md).
