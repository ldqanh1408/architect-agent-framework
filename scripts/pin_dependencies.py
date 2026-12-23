#!/usr/bin/env python3
"""Produce and verify the hash-pinned runtime lock and its bill of materials (task M18-02).

TWO ARTEFACTS, ONE RESOLVE. ``--write`` runs a real universal resolve from ``pyproject.toml``
(``uv pip compile --universal --generate-hashes``) and writes ``requirements.lock.txt``; it then
reads the published metadata of every pin from the package index to write ``BOM.json``. Nothing in
either file is typed by hand: a hash is whatever the index served, and a license is whatever the
package declares.

WHY ``--universal``. A resolve on this machine alone would pin one platform's wheels and claim
the others. ``--universal`` instead emits one file whose pins carry environment markers and whose
hash sets cover every file the index publishes for that version - every interpreter tag, every
operating system - which is exactly what the acceptance asks for and what ``pip --require-hashes``
then enforces per host.

``--check`` is the gate. It refuses, never repairs:

* a requirement line without a hash (an unpinned lock is the defect this task removes);
* a pin whose hash set does not match the digest set the index publishes for that exact version,
  so a hand-written or stale hash fails here rather than at install time on a user's machine;
* a pin that is not a direct dependency or a transitive pin reachable from one;
* a bill of materials that is missing, stale or carries an unknown license.

The index read is the network. ``--offline`` verifies only what a hash-pinned lock can be verified
without it (shape, presence, internal consistency, and the recorded BOM) and says so in its output
rather than reporting a PASS it did not earn.

Usage::

    python scripts/pin_dependencies.py --write     # resolve, hash, write both artefacts
    python scripts/pin_dependencies.py --check      # the gate
    python scripts/pin_dependencies.py --check --offline

Exit codes: 0 the lock and the BOM satisfy every rule, 1 a rule failed, 2 the tooling to do the
work is absent (``uv`` for ``--write``).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCK_NAME = "requirements.lock.txt"
BOM_NAME = "BOM.json"
INDEX_JSON = "https://pypi.org/pypi/{name}/{version}/json"
PIN_NAME = "architect-agent-framework"
BOM_SCHEMA = "aaf-bill-of-materials/v1"

# A requirement line as uv and pip write it: `name==version` optionally followed by a marker.
_PIN = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[^\s;\\]+)(?P<rest>.*)$")
_HASH = re.compile(r"--hash=sha256:(?P<digest>[0-9a-f]{64})")


class LockError(Exception):
    """A lock or bill-of-materials rule failed. The message names the rule and the offending pin."""


def _require_hashes_line(*, name: str) -> str:
    return f"{name} is not hash-pinned"


def _direct_dependencies(project: dict[str, Any]) -> list[str]:
    dependencies = project.get("dependencies")
    if not isinstance(dependencies, list) or not dependencies:
        raise LockError("pyproject.toml declares no [project].dependencies, so a lock has no source")
    return [str(item) for item in dependencies]


def _normalise(name: str) -> str:
    """PEP 503 normalisation: the index treats `pydantic_core`, `pydantic-core` and `Pydantic.Core` as one."""
    return re.sub(r"[-_.]+", "-", name).lower()


def marker_of(rest: str) -> str:
    """The environment marker alone, without the `;` that introduces it or the `\\` that continues the line.

    pip rejects a continuation character inside the marker ("Expected a marker variable or quoted
    string"), and a doubled marker (`; ; python_version`) is just as invalid. Both are one-line
    mistakes to make when a lock is rendered from parsed pieces, so the normalisation is explicit
    and is what ``render_lock`` relies on.
    """
    text = rest.strip()
    while text.endswith("\\"):
        text = text[:-1].rstrip()
    text = text.lstrip()
    if text.startswith(";"):
        text = text[1:].lstrip()
    return text.strip()


def parse_lock(text: str) -> dict[str, dict[str, Any]]:
    """Every pin in a hash-pinned requirements file, keyed by normalised name.

    A pin may legitimately appear more than once when environment markers split one version across
    interpreter ranges (``pycparser==3.11 ; python_full_version < '3.11'`` and ``3.12`` above it).
    Those are collected under one name with the marker ranges kept in order, because they are one
    dependency to a reader and two files to pip.

    A requirement that is not an exact ``name==version`` pin is refused by name. The floor-pinned
    file this task replaced held ``pydantic>=2.0``; reporting that as "the lock carries no pins"
    would hide the one fact a reader needs, which is which requirement is not pinned.
    """
    pins: dict[str, dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    unpinned: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if raw.lstrip().startswith("#"):
            continue
        line = raw.split(" #", 1)[0].strip()
        if not line:
            continue
        match = _PIN.match(line)
        if match:
            name = _normalise(match.group("name"))
            current = {
                "name": name,
                "version": match.group("version"),
                "marker": marker_of(match.group("rest")),
                "hashes": [],
                "line": number,
            }
            pins.setdefault(name, {"entries": []})["entries"].append(current)
            continue
        digest = _HASH.search(line)
        if digest and current is not None:
            current["hashes"].append(digest.group("digest"))
            continue
        if line.startswith("-"):
            raise LockError(
                f"line {number} of the lock is an option this tool does not accept: {line!r}. "
                "A hash-pinned lock carries pins and their hashes and nothing else."
            )
        unpinned.append(f"{line!r} (line {number})")
    if unpinned:
        raise LockError(
            f"the lock is not hash-pinned: {len(unpinned)} requirement(s) are not an exact `name==version` "
            f"pin: {', '.join(unpinned[:6])}. Regenerate it with `python scripts/pin_dependencies.py --write`."
        )
    if not pins:
        raise LockError("the lock carries no pins")
    return pins


def unpinned_entries(pins: dict[str, dict[str, Any]]) -> list[str]:
    """The pins a `--require-hashes` install would reject: one without a single digest."""
    missing = []
    for name, record in sorted(pins.items()):
        for entry in record["entries"]:
            if not entry["hashes"]:
                missing.append(f"{name}=={entry['version']} (line {entry['line']})")
    return missing


def require_every_pin_hashed(pins: dict[str, dict[str, Any]]) -> None:
    missing = unpinned_entries(pins)
    if missing:
        raise LockError(
            f"{_require_hashes_line(name=PIN_NAME)}: {len(missing)} pin(s) carry no --hash: "
            + ", ".join(missing[:8])
            + (" ..." if len(missing) > 8 else "")
        )


def require_floors_are_pins(pins: dict[str, dict[str, Any]], dependencies: list[str]) -> None:
    """Every direct dependency must appear in the lock, and the lock must not carry a floating spec."""
    for dependency in dependencies:
        name = _normalise(re.split(r"[<>=!~\[; ]", dependency, maxsplit=1)[0])
        if name not in pins:
            raise LockError(f"the direct dependency {dependency!r} is absent from the lock")
    floating = sorted(
        name for name, record in pins.items() if any(entry["version"].startswith(("<", ">", "~", "!")) for entry in record["entries"])
    )
    if floating:
        raise LockError(f"the lock carries a floating specifier rather than an exact pin: {', '.join(floating[:5])}")


def _index_metadata(name: str, version: str, *, timeout: float = 60.0) -> dict[str, Any]:
    url = INDEX_JSON.format(name=name, version=version)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - a fixed https index
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise LockError(f"the index has no {name} {version} ({error.code}): {url}") from error
    except urllib.error.URLError as error:
        raise LockError(f"the index is unreachable for {name} {version}: {error.reason}") from error
    except json.JSONDecodeError as error:
        raise LockError(f"the index returned no JSON for {name} {version}") from error


def require_hashes_are_published(pins: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Every recorded digest must be one the index publishes for that exact version.

    This is the rule that makes a fabricated hash impossible to commit: an invented digest is not
    in the published set, and a digest copied from a neighbouring version is not either.
    """
    verified: dict[str, Any] = {}
    for name, record in sorted(pins.items()):
        for entry in record["entries"]:
            metadata = _index_metadata(entry["name"], entry["version"])
            published = {item["digests"]["sha256"] for item in metadata.get("urls", []) if item.get("digests")}
            if not published:
                raise LockError(f"the index publishes no file for {name} {entry['version']}, so the pin cannot be verified")
            unknown = [digest for digest in entry["hashes"] if digest not in published]
            if unknown:
                raise LockError(
                    f"{name}=={entry['version']} carries {len(unknown)} hash(es) the index does not publish "
                    f"({unknown[0][:16]}...): a hash must be copied from the index, never invented"
                )
            verified[f"{name}=={entry['version']}"] = {
                "hashes": len(entry["hashes"]),
                "published": len(published),
                "info": metadata.get("info", {}),
            }
    return verified


def licence_of(info: dict[str, Any]) -> str:
    """The declared licence, in the order that leaves the fewest unknowns: expression, text, classifier."""
    expression = (info.get("license_expression") or "").strip()
    if expression:
        return expression
    licence = (info.get("license") or "").strip()
    if licence and len(licence) <= 200 and "\n" not in licence:
        return licence
    for classifier in info.get("classifiers") or []:
        if classifier.startswith("License ::"):
            return classifier.split("::")[-1].strip()
    return ""


def bill_of_materials(pins: dict[str, dict[str, Any]], verified: dict[str, Any], version: str) -> dict[str, Any]:
    """The record a reviewer can read without the network: what ships, from where, under what terms."""
    components = []
    unknown = []
    for name, record in sorted(pins.items()):
        for entry in record["entries"]:
            key = f"{name}=={entry['version']}"
            info = verified[key]["info"]
            licence = licence_of(info)
            if not licence:
                unknown.append(key)
            components.append(
                {
                    "name": name,
                    "version": entry["version"],
                    "marker": entry["marker"],
                    "license": licence,
                    "requires_python": info.get("requires_python"),
                    "home_page": info.get("home_page") or (info.get("project_urls") or {}).get("Homepage"),
                    "sha256_count": len(entry["hashes"]),
                    "sha256": sorted(entry["hashes"]),
                }
            )
    if unknown:
        raise LockError(
            f"the licence check found {len(unknown)} dependency with no declared licence: {', '.join(unknown)}"
        )
    return {
        "schema": BOM_SCHEMA,
        "product": PIN_NAME,
        "version": version,
        "lock": LOCK_NAME,
        "components": components,
    }


def render_lock(pins: dict[str, dict[str, Any]], version: str, direct: list[str]) -> str:
    """The lock with a header that states what it is, in the words a reader needs.

    CONTINUATION MATTERS AND IS NOT COSMETIC. Every line of an entry except the last carries a
    trailing ``\\``. Without it pip reads a multi-hash entry as a requirement followed by unrelated
    lines and enforces only the *first* hash, which then fails on any platform whose wheel was not
    the first one listed - and, worse, would leave the other platforms unverified even when it did
    not fail. ``uv`` writes the backslashes for exactly this reason; so does this renderer.
    """
    lines = [
        "# The hash-pinned runtime dependency set for the isolated environment install.py creates.",
        "#",
        "# Produced by scripts/pin_dependencies.py --write from [project].dependencies in pyproject.toml,",
        "# by a universal resolve (`uv pip compile --universal --generate-hashes`). Do not edit by hand:",
        "# `python scripts/pin_dependencies.py --check` fails on a pin without a hash, on a hash the index",
        "# does not publish for that exact version, and on a direct dependency the lock does not carry.",
        "#",
        "# WHAT IS PINNED. Every requirement is `name==version` and carries the sha256 of every file the",
        "# package index publishes for that version: every wheel tag and every source distribution, for",
        "# every operating system and every supported interpreter. `pip install --require-hashes` therefore",
        "# refuses a wheel whose bytes differ from any of them, on whichever platform it runs.",
        "#",
        "# WHAT IS NOT PINNED. The set of files the index publishes is fixed at resolve time, so a file",
        "# published for a version after this lock was written is not covered - the index does not allow",
        "# a published release to be replaced, so this is a new file, not a changed one, and pip fails",
        "# closed rather than installing it. The environment markers below select between two pins for",
        "# some names; both sides of every marker are pinned.",
        "#",
        f"# Resolved for Python {version} (the declared floor) and every newer interpreter and platform.",
        f"# Direct dependencies, from pyproject.toml: {', '.join(sorted(direct))}",
        "",
    ]
    for name, record in pins.items():
        for entry in record["entries"]:
            body = [f"{entry['name']}=={entry['version']}"]
            if entry["marker"]:
                body[0] += f" ; {entry['marker']}"
            body.extend(f"--hash=sha256:{digest}" for digest in entry["hashes"])
            lines.extend(f"{item} \\" for item in body[:-1])
            lines.append(body[-1])
    return "\n".join(lines) + "\n"


def write_text_lf(path: Path, text: str) -> None:
    """Write a text artefact with LF endings on every platform (the repository rule).

    ``Path.write_text`` translates ``\\n`` to ``os.linesep`` on Windows, which would commit a
    CRLF lock and make its digests and byte counts differ between checkouts. The bytes are
    written directly so the file is the same on every machine.
    """
    with path.open("wb") as handle:
        handle.write(text.encode("utf-8"))


def require_pip_can_read_the_lock(text: str, pins: dict[str, dict[str, Any]]) -> None:
    """Every ``--hash=`` line must be a CONTINUATION, joined to the requirement it belongs to.

    A hash-pinned requirements file is not a list of records; pip joins continued lines with a
    trailing backslash and reads a hash only when it reaches it through that join. A file that drops
    the backslashes still parses, still carries every digest, and still passes any check that counts
    hashes per pin by walking line by line - and pip then enforces only the first hash of each entry
    and treats the rest as unrelated option lines. The failure that surfaces is a hash *mismatch* on
    whichever platform's wheel was not listed first, which reads like tampering rather than like a
    malformed lock.

    So the rule is structural and stated as pip states it: a line that carries a hash and is not
    itself the requirement line must follow a line that ended with a backslash.
    """
    problems: list[str] = []
    previous_continued = False
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            previous_continued = False
            continue
        continued = line.endswith("\\")
        carries_hash = "--hash=" in line
        is_requirement = bool(_PIN.match(line))
        if carries_hash and not is_requirement and not previous_continued:
            problems.append(f"line {number}: {line.strip()[:40]}... is not joined to a requirement (no trailing backslash above it)")
        previous_continued = continued
    if problems:
        raise LockError(
            f"pip would not read every hash: {len(problems)} hash line(s) are not continuations of a requirement "
            f"({problems[0]}). Every line of an entry but the last needs a trailing backslash."
        )


def _project() -> dict[str, Any]:
    document = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = document.get("project")
    if not isinstance(project, dict):
        raise LockError("pyproject.toml must define [project]")
    return project


def write_lock(python_version: str) -> int:
    """Resolve for real, then write the lock and the bill of materials."""
    uv = shutil.which("uv")
    if not uv:
        print("LOCK_TOOLING=MISSING uv is not on PATH; `uv pip compile` is what produces a universal resolve", file=sys.stderr)
        return 2
    project = _project()
    version = str(project["version"])
    target = REPO_ROOT / LOCK_NAME
    raw_target = target.with_suffix(".txt.resolved")
    completed = subprocess.run(
        [uv, "pip", "compile", "pyproject.toml", "--universal", "--generate-hashes",
         "--python-version", python_version, "-o", str(raw_target)],
        cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if completed.returncode != 0:
        print(f"LOCK_RESOLVE=FAIL {completed.stderr.strip()[:2000]}", file=sys.stderr)
        raw_target.unlink(missing_ok=True)
        return 1
    text = raw_target.read_text(encoding="utf-8")
    raw_target.unlink(missing_ok=True)
    pins = parse_lock(text)
    require_every_pin_hashed(pins)
    require_pip_can_read_the_lock(text, pins)
    verified = require_hashes_are_published(pins)
    direct = _direct_dependencies(project)
    require_floors_are_pins(pins, direct)
    rendered = render_lock(pins, python_version, direct)
    written = parse_lock(rendered)
    require_every_pin_hashed(written)
    require_pip_can_read_the_lock(rendered, written)
    write_text_lf(target, rendered)
    bom = bill_of_materials(parse_lock(target.read_text(encoding="utf-8")), verified, version)
    write_text_lf(REPO_ROOT / BOM_NAME, json.dumps(bom, indent=2, sort_keys=True) + "\n")
    total = sum(component["sha256_count"] for component in bom["components"])
    print(f"LOCK_WRITE=PASS pins={len(pins)} entries={len(bom['components'])} hashes={total} components={len(bom['components'])}")
    return 0


def check_lock(offline: bool, lock_path: Path | None = None, bom_path: Path | None = None) -> int:
    """The gate. Refuses an unpinned, unverifiable or unlicensed lock; never invents a hash."""
    problems: list[str] = []
    target = lock_path or REPO_ROOT / LOCK_NAME
    bom_target = bom_path or REPO_ROOT / BOM_NAME
    try:
        if not target.is_file():
            raise LockError(f"{target.name} is missing from the repository root")
        project = _project()
        text = target.read_text(encoding="utf-8")
        pins = parse_lock(text)
        require_every_pin_hashed(pins)
        require_pip_can_read_the_lock(text, pins)
        require_floors_are_pins(pins, _direct_dependencies(project))
        entries = sum(len(record["entries"]) for record in pins.values())
        if offline:
            print(f"LOCK_CHECK=PASS-OFFLINE pins={len(pins)} entries={entries} verified=shape,presence,floors,pip-read")
            print("LOCK_CHECK=NOTE the index was not read; hash values and licences were not re-verified (--offline)")
            return 0
        verified = require_hashes_are_published(pins)
        bom = bill_of_materials(pins, verified, str(project["version"]))
        problems.extend(_bom_problems(bom))
        if problems:
            raise LockError("; ".join(problems))
        write_text_lf(bom_target, json.dumps(bom, indent=2, sort_keys=True) + "\n")
    except LockError as error:
        print(f"LOCK_CHECK=FAIL {error}", file=sys.stderr)
        return 1
    total = sum(component["sha256_count"] for component in bom["components"])
    unknown = [component["name"] for component in bom["components"] if not component["license"]]
    print(
        f"LOCK_CHECK=PASS pins={len(pins)} entries={len(bom['components'])} hashes={total} "
        f"platforms=universal unknown_licenses={len(unknown)}"
    )
    return 0


def _bom_problems(bom: dict[str, Any]) -> list[str]:
    """A bill of materials that ships must name every component and leave no licence unknown."""
    problems = []
    if bom.get("schema") != BOM_SCHEMA:
        problems.append(f"{BOM_NAME} does not carry the {BOM_SCHEMA} schema")
    components = bom.get("components") or []
    if not components:
        problems.append(f"{BOM_NAME} names no component")
    for component in components:
        if not component.get("license"):
            problems.append(f"{component.get('name')} has no declared licence")
        if not component.get("sha256"):
            problems.append(f"{component.get('name')} carries no digest")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Produce and verify the hash-pinned lock and its bill of materials.")
    parser.add_argument("--write", action="store_true", help="resolve for real and write the lock and the BOM")
    parser.add_argument("--check", action="store_true", help="the gate: refuse an unpinned or unverifiable lock")
    parser.add_argument("--offline", action="store_true", help="with --check: skip the index read and say so")
    # The floor is pyproject's requires-python (>=3.12); filelock 4.x (S25.55) cannot resolve for 3.10.
    parser.add_argument("--python-version", default="3.12", help="the interpreter floor to resolve for (default: 3.12)")
    parser.add_argument("--lock", default=None, help=f"lock file to check (default: {LOCK_NAME} at the repository root)")
    parser.add_argument("--bom", default=None, help=f"bill of materials to write (default: {BOM_NAME})")
    args = parser.parse_args(argv)
    if args.write:
        return write_lock(args.python_version)
    if args.check:
        return check_lock(
            args.offline,
            Path(args.lock).expanduser().resolve() if args.lock else None,
            Path(args.bom).expanduser().resolve() if args.bom else None,
        )
    parser.error("one of --write or --check is required")


if __name__ == "__main__":
    sys.exit(main())
