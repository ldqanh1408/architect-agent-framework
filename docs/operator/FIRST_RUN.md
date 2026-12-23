# First run

This is one run from start to the end, on a small sample project. You need the install from [INSTALL.md](INSTALL.md). Both `architect-runtime` and `architect-cli` invoke the exact same CLI parser and accept identical arguments.

## The sample project

Make a folder with one file:

```bash
mkdir -p sample-orders/docs
```

On PowerShell: `New-Item -ItemType Directory -Force sample-orders/docs`.

Put a file `sample-orders/docs/orders.md` in it. Write a few lines about an orders service: it takes orders, checks stock, and sends a receipt.

## 1. Prepare the folder

After completing your one-time host install (see [INSTALL.md](INSTALL.md) and [HARNESS_ONBOARDING.md](HARNESS_ONBOARDING.md)), check the folder without modifying anything:

```
architect-cli --workspace sample-orders onboard --harness generic
```

Use `claude` or `dsh` instead of `generic` if you work in that host, or run `/architect-onboard` directly in chat.

## 2. Start the run

In your host type:

```
/architect-design "Document the orders service"
```

Or, from a terminal:

```
architect-cli --workspace sample-orders start --goal "Document the orders service"
```

## 3. Respond to the questions

The product may ask these questions as the run progresses. The exact prompts depend on your sources and configuration. Inspect open requests with `architect-cli --workspace sample-orders observe`.

1. **Skills / domains** (selection choice). It lists the skills that fit your sources. Pick one of the listed option ids. The first one you choose is the main one.
2. **Contexts** (clarification question). It lists the parts of the system it found, such as `orders`. Answer in your own words, or say `none` if there are none.
3. **Tree approval** (approval request). It shows the plan summary — page totals, per-folder counts, variants, deferred pages, open unknowns, and any automated decisions taken for you. Check that every page matches your files.

Answer an open request from the terminal using the `request_id` printed by `observe` or `step`:

```
architect-cli --workspace sample-orders ask-user --request-id <request-id> --text "orders"
```

Or for a selection / approval option:

```
architect-cli --workspace sample-orders ask-user --request-id <request-id> --option approve
```

## 4. About tree approval

Approval is a structured question in your chat. When the run reaches the plan, it asks you to choose `approve`, `reject` (with a text reason), or `defer`, bound to the plan's digest. Choose one of those options directly in chat.

Your choice of `approve` is recorded against the digest of the plan you were shown. If the plan changes afterwards the request goes stale and you are asked again. A plain "yes" typed as text, or `{"approved": true}`, is refused and approves nothing. See [HOST_LIMITS.md](HOST_LIMITS.md) for platform limits, and `/architect-approve` for the full procedure.

## 5. Watch the run

```
architect-cli --workspace sample-orders observe
```

`observe` prints the state and `user_view`.

## 6. The end

When the stages are done, the leader finalizes the run (`architect-cli --workspace sample-orders finalize`). Finalization writes `RUN-REPORT.md` inside the `architecture` folder and signs the completion receipt in `.aaf/completion-receipt.json`. Verify the finished run offline with:

```
architect-cli verify sample-orders
```

Only a run where the Stage 4 gate passes and the receipt verifies as `VERIFIED` counts as done. `COMPLETION-STATUS.md` is only a note.

## 7. A source changed later

If a source file changes after the run is finalized, look for drift and rework only what it touches:

```
architect-cli --workspace sample-orders change detect
architect-cli --workspace sample-orders change impact
architect-cli --workspace sample-orders change reopen
```

The runtime uses the impact analysis to select pages for rework. Finalize again to sign a new receipt. The previous receipt stays on disk marked `SUPERSEDED`.

## 8. Share a snapshot

```
architect-cli --workspace sample-orders snapshot export --out sample-orders-snapshot
architect-cli snapshot verify sample-orders-snapshot
```

The snapshot is a static folder marked `NOT_LIVE`. It is not a receipt and not a gate. Credentials in pages are redacted.

If something stops the run, go to [RECOVERY.md](RECOVERY.md). For harness-specific setup, see [HARNESS_ONBOARDING.md](HARNESS_ONBOARDING.md); for decision rail settings, see [RAIL_CONFIGURATION.md](RAIL_CONFIGURATION.md); for workspace files and retention, see [DATA_RETENTION.md](DATA_RETENTION.md).
