# User Guide — Working from Chat

Architect documents your software project in `architecture/` using only your own source files, diagrams, schemas, configs, and markdown briefs. Everything happens inside your coding assistant chat — your workspace stays plain Markdown files on disk.

For machine-level setup instructions aimed at agents or operators, see [ONBOARDING.md](../ONBOARDING.md) and [docs/operator/INSTALL.md](operator/INSTALL.md).

## 1. Install once per machine, then `/architect-onboard` in any folder

You configure your coding assistant **once per machine**, never per repository:

- **Claude Code:** install the plugin (or launch with `claude --plugin-dir <plugin-folder>`). Nothing is written outside Claude Code's plugin storage.
- **DeepSeek Harness (DSH):** ask the assistant to set you up (it reads [ONBOARDING.md](../ONBOARDING.md)), or preview and apply the one-time machine registration from a terminal:

  ```bash
  architect-runtime install --harness dsh --dry-run
  architect-runtime install --harness dsh
  ```

  Restart your DSH session once after the first install.

Once installed on your machine, open **any** project folder in your assistant and run:

```text
/architect-onboard
```

`/architect-onboard` verifies that the tools are seeing the right project folder, counts your source files by kind, lists any files that will be skipped (for example, secret-like filenames or `.gitignore` rules) and why, notes any existing pages already in `architecture/` (which are preserved as your own edits), and offers to ignore the runtime state folder in `.gitignore` if your project uses git. It writes nothing unless you agree.

## 2. Starting a run and checking status

- `/architect` — shows where the current project stands without changing files.
- `/architect-clarify` — turns rough notes or incomplete briefs into structured requirements before designing.
- `/architect-design` — starts or continues documenting your project, proposing the document plan, writing pages, checking citations and consistency, and producing the final report.

At each step, the assistant relays plain-language status updates in chat (`headline`, `progress`, and what happens next) rather than raw JSON.

## 3. What you will be asked

The runtime settles everything it can directly from your sources and asks you only what your files do not say:

- **Clarification questions:** questions about project goals, domain boundaries, or open assumptions (for example, system contexts or data ownership). Reply in your own words or accept a suggested default.
- **Structured choices:** when a choice has concrete options — such as which domain skills fit your codebase, optional document scopes, or whether to allow an extra rework round — the assistant presents the options in chat for you to pick from.
- **Plan approval:** before writing architecture pages, the assistant pauses and shows you the proposed plan.

## 4. How to approve the plan

When the plan is ready, the assistant prints the plan summary directly in chat:

- total pages and sections;
- page counts broken down by top-level folder (`00-plan/`, `00-system-views/`, `01-global-strategy/`, `02-domains/`, `03-cross-cutting/`, `04-delivery/`);
- any version or environment variants, deferred pages with reasons, and open unknowns;
- any decisions taken automatically for you, along with who decided (rule, automated judge, or reviewer) and why.

You choose one of the three options presented in chat:

- **approve** — locks the plan against its digest and begins authoring pages;
- **reject** — returns to planning so the tree can be revised (provide a short reason explaining what to change);
- **defer** — leaves the request open without writing pages so you can return later.

Typing plain `"yes"`, `"ok"`, or `"approved"` as free text is never treated as approval — always choose the **approve** option presented in chat.

## 5. What `architecture/RUN-REPORT.md` says

When a run reaches finalization, the runtime writes `architecture/RUN-REPORT.md` (whether the verification verdict is `VERIFIED` or `NOT VERIFIED`). Every later finalization updates it. It is the single summary page to read after a run and contains ten sections:

1. **Result** — `VERIFIED` or `NOT VERIFIED` with the reason, run number, date, duration, host, depth, document language, and decision model used.
2. **What changed since the last run** — pages and sources added, changed, unchanged, or removed (or "First run in this folder").
3. **Read these first** — up to five starting pages across the top-level folders.
4. **Pages written** — every page grouped by folder, linked relative to `architecture/`, marked *new*, *changed*, or *unchanged*.
5. **Decisions** — two tables: *Taken for you* (with reason and shaped pages) and *You chose* (your chat answers).
6. **Assumptions and open questions** — items still open or assumed, the pages they affect, and how to settle them.
7. **Sources** — counts of source files read by kind, files skipped with reasons, and `.gitignore` totals by folder.
8. **Findings** — issues fixed automatically during review and any issues still open with page links and line numbers.
9. **Checks that ran** — counts for diagram and table parsing, citations checked/fixed, reworked sections, overflow splits, near-duplicate pages, link repairs, claim checks, drift pairs, page forms, and helper jobs.
10. **What to do next** — up to three concrete follow-up steps (for example, settling open assumptions with `/architect-clarify` or running `/architect-change` later).

Do not edit `architecture/RUN-REPORT.md` by hand; `/architect-verify` checks its digest along with all generated pages.

## 6. Changing a source and re-running

Your architecture pages stay linked to the exact source files they cite. Whenever you edit source code, configs, schemas, or briefs later:

1. Run `/architect-change` in chat. The runtime detects which sources changed, calculates which pages are impacted, and reopens only those pages for rework.
2. Review and finalize again. A fresh `architecture/RUN-REPORT.md` is written and the previous completion receipt is kept as superseded history.
3. Run `/architect-verify` anytime in chat (or `/architect-verify --code <dir>` to audit a codebase directory against the architecture docs, or `architect-runtime verify .` in a terminal) to confirm offline that every page, citation, and run report matches the verified state.

If a run ever reports that its saved progress is damaged, simply say **repair** in chat (or run `architect-runtime repair` in a terminal) — your pages in `architecture/` and your source files are never touched.

## 7. About the private workspace state folder

Inside your project folder, the runtime maintains a hidden private store at `.aaf/` (similar to `.git/`) for saved run progress, source snapshots, interaction logs, leases, and completion receipts. Never open, read, or edit files inside `.aaf/` by hand. If saved progress ever becomes unreadable or damaged, say *repair* in chat (or run `architect-runtime repair` in a terminal) to quarantine corrupt state files and rebuild what can be derived without touching your pages. Deleting `.aaf/` forgets saved run history and lets you start fresh while keeping all your source files and every page in `architecture/` untouched.
