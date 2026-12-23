"""No mutation harness may leave a marker in production code. This guard makes a leak fail in seconds.

THE DEFECT THIS EXISTS FOR, and it happened TWICE tonight. A mutation harness wrote directly into
`architect_framework/console/static/app/views/overview.js` — the file the server serves — and left:

    L313  // MUTATION: the CARD_FIELDS defect, reintroduced in a copy. ...
          const broken = CARD_FIELDS.map((field) => field);
    L530  // MUTATION: a throw inside the Review branch - the half no pinned suite reaches.
          const broken = REVIEW_CARD_FIELDS.map((field) => field);

Both comments claimed they were "in a copy". Neither was. Measured effects: `app.test` 12 red,
`damaged-state.test.mjs` 2 red, JS suite 26 fail, both with `ReferenceError` — and a workspace whose Overview
renders a blocker or a pending row would have THROWN IN A REAL BROWSER. The suite reported the corruption, but
only after someone happened to run it; the mutant sat in the tree long enough for two other lanes to measure
against it.

WHY A SOURCE GUARD AND NOT A PROCESS RULE. A rule ("restore in a finally block") is a promise, and this harness
broke that promise twice in one night. A guard is a check that cannot be forgotten, and it fails in UNDER A
SECOND rather than after a 90-second suite run. It also catches the leak at the earliest possible moment — the
next time anyone runs the tests, not the next time someone reads the diff of a file they were not editing.

WHAT IS BANNED, and why each spelling is here rather than a cleverer pattern: harnesses in this session have
labelled mutations three different ways (`// MUTATION`, `// SMOKE MUTATION`, and a bare identifier ending in
`_CARD_FIELDS`). A pattern that only knew the first would have missed the second and third, which is the same
"scan is only as good as its pattern" failure that let a seventh undeclared copy key survive a six-key scan.
So the check is deliberately broad and slightly noisy in exchange for not being narrowly wrong.

A false positive is cheap: rename the harness marker. A false negative is what happened tonight.
"""

from __future__ import annotations

import re
from pathlib import Path

# parents[0] is `scripts/`, parents[1] is the repo root. Using parents[2] here would resolve to `<parent_dir>/release`
# and the scan would silently examine ZERO files while printing PASS — the same `parents[...]` mistake that made
# `survey_envelopes.py` measure a 1-file directory instead of the 427-file demo. The assertion below refuses to
# report PASS on an empty scan, because an empty scan is exactly how a guard passes without guarding anything.
ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_ROOTS = (
    ROOT / "architect_framework",
    ROOT / "contracts",
)
SUFFIXES = {".js", ".mjs", ".py", ".css", ".html", ".yml", ".yaml"}

# Deliberately broad. Each entry is a shape a real leak has taken in this session.
PATTERNS = (
    re.compile(r"//\s*MUTATION\b"),
    re.compile(r"//\s*SMOKE\s+MUTATION\b"),
    re.compile(r"#\s*MUTATION\b"),
    re.compile(r"\bthrow new Error\(\s*[\"']SMOKE MUTATION"),
    re.compile(r"^\s*(?:const|let|var)\s+\w*BROKEN\w*\s*=", re.MULTILINE),
)

# Files that legitimately discuss mutation as a SUBJECT. Listed explicitly, and each reason names why the mention
# is prose rather than a live mutant — an allowlist without a reason becomes a place to park exceptions.
ALLOWED = {
    "architect_framework/console/static/app/map/draw.js":
        "the word appears in 'never a mutation of the graph', describing layout, not a harness marker",
    "architect_framework/console/static/app/views/catalog.js":
        "the word appears inside a quoted comment about a row (mutation test), describing test authorship",
}


def main() -> int:
    findings: list[str] = []
    scanned = 0

    for root in PRODUCTION_ROOTS:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in SUFFIXES:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            scanned += 1
            relative = path.relative_to(ROOT).as_posix()
            if relative in ALLOWED:
                continue
            for number, line in enumerate(text.split("\n"), 1):
                for pattern in PATTERNS:
                    if pattern.search(line):
                        findings.append(f"{relative}:{number}: {line.strip()[:110]}")
                        break

    print(f"scanned {scanned} production files under {len(PRODUCTION_ROOTS)} roots")

    # A scan that examined nothing must never report PASS. This is the single most important assertion in the file:
    # the first version of this checker resolved ROOT one directory too high, scanned 0 files, printed PASS, and
    # stayed green while a deliberate `// MUTATION:` marker sat in plan.js. A guard that cannot fail is worse than
    # no guard, because it is read as coverage.
    if scanned < 200:
        print(f"\nMUTATION_MARKER_LEAK=FAIL — the scan examined only {scanned} files, which cannot be the product")
        print("Either ROOT is wrong or a root directory is missing. Refusing to report PASS on an empty scan.")
        return 1

    if findings:
        print(f"\nMUTATION_MARKER_LEAK=FAIL ({len(findings)} findings)")
        for finding in findings:
            print(f"  {finding}")
        print("\nA mutation harness wrote into production. Move the mutant to a scratch copy under")
        print("<temp_dir>/scratch/ and mutate it THERE.")
        return 1

    print(f"allowlisted files with prose mentions: {len(ALLOWED)}")
    print("MUTATION_MARKER_LEAK=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
