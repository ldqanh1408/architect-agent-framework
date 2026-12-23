# HealthGrid portfolio example

Explore how Architect Agent Framework (AAF) plans architecture documentation for HealthGrid, a multi-hospital clinical operations and health information exchange platform.

[![Preview of the HealthGrid document-tree walkthrough](healthgrid-video-preview.jpg)](healthgrid_aaf_launch_16x9.mp4)

**[Watch the HealthGrid launch video](healthgrid_aaf_launch_16x9.mp4)** — 5 min 33 sec · 1920×1080 (16:9) · H.264/AAC · ~27.7 MB

## What you can inspect

| File | Contents |
| --- | --- |
| [HealthGrid_SRS.md](HealthGrid_SRS.md) | The requirements specification used as input (969 lines, 16 sections). |
| [STAGE2-TREE-PREVIEW.md](STAGE2-TREE-PREVIEW.md) | Human-readable snapshot of the approved document tree. |
| [stage2-tree-plan.json](stage2-tree-plan.json) | Machine-readable plan snapshot (`aaf-tree-preview/v1`). |
| [healthgrid_aaf_launch_16x9.mp4](healthgrid_aaf_launch_16x9.mp4) | 16:9 launch walkthrough video (5 min 33 sec, 1080p). |
| [healthgrid-video-preview.jpg](healthgrid-video-preview.jpg) | Video preview thumbnail (960×540). |

The recorded plan (`digest`: `6e07566f...59c8`, harness `antigravity`, profile `portfolio`) contains **3,036 planned nodes**, **19,249 sections**, and **759 recorded batches** (computed globally as `3,036 / 4`; per-wave ceiling across the 7 waves is 761). It records **54 selected domain skills**, **165 selected task skills**, **8 bounded contexts**, and **113 skipped candidates**. The run stopped after tree approval with **zero Stage 3 pages written**. The snapshot is a planning example; the proposed pages are not included.

## Try the workflow

1. Install AAF using the [installation guide](../../docs/operator/INSTALL.md) and configure a supported MCP host using the [harness guide](../../docs/operator/HARNESS_ONBOARDING.md).
2. Copy `HealthGrid_SRS.md` into a new, empty project directory.
3. Open that directory in your host and start the architecture workflow (for example `/architect-design "Document HealthGrid" --profile portfolio`). Follow the prompts to confirm bounded contexts and document language, review the source evidence, and approve the tree.
4. Stop after approval to compare your plan with the snapshot, or continue into authoring and verification.

For an Antigravity MCP session, the runtime command is:

```bash
architect-runtime --workspace /path/to/healthgrid mcp --harness antigravity
```

See [First Run](../../docs/operator/FIRST_RUN.md) for the lifecycle and [Decision Model Configuration](../../docs/operator/RAIL_CONFIGURATION.md) for model settings. Model choice, runtime version, and configuration can affect the resulting plan. A configured decision model may incur provider charges.

## Scope

The snapshot describes planned documents across 6 numbered bands (`00-plan/`, `00-system-views/`, `01-global-strategy/`, `02-domains/`, `03-cross-cutting/`, `04-delivery/`) plus root `source-map.yml` and `tasks/`. Some candidates (`113`) were skipped because the required instance lists were unavailable or the tasks were not selected. Review the preview and source requirements before treating any planned artifact as a completed deliverable.

The SRS wording was lightly edited after the recorded run (969 lines currently vs 970 lines noted in `STAGE2-TREE-PREVIEW.md`). The plan snapshot and launch video were not regenerated.
