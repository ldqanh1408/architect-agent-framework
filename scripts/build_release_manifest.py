#!/usr/bin/env python3
"""Bundle the release artefacts with the revision, CycloneDX SBOM, and provenance (M18-04, P13-04).

Produces and verifies:
* ``RELEASE-MANIFEST.json`` bound to artifact sha256 hashes, lockfile, SBOM, provenance, and HEAD/tag;
* ``<product>-<version>.sbom.json`` (CycloneDX 1.5) listing every runtime dependency dynamically
  from ``pyproject.toml`` + ``requirements.lock.txt`` (+ ``BOM.json`` metadata) plus artifact hashes;
* ``<product>-<version>.provenance.json`` (in-toto v1 / SLSA v1) bound to artifact/SBOM hashes and git revision.

Usage::

    python scripts/build_release_manifest.py
    python scripts/build_release_manifest.py --dist-dir dist --out dist --tag v1.0.0
    python scripts/build_release_manifest.py --verify --dist-dir dist
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tomllib
import uuid
import zipfile
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import pin_dependencies as _pin_deps  # noqa: E402

REPO_ROOT = SCRIPTS_DIR.parent
DIST = REPO_ROOT / "dist"
MANIFEST_NAME = "RELEASE-MANIFEST.json"
BOM_NAME = "BOM.json"
LOCK_NAME = "requirements.lock.txt"
PYPROJECT_NAME = "pyproject.toml"
SCHEMA = "aaf-release-manifest/v1"
SBOM_FORMAT = "CycloneDX"
SBOM_SPEC_VERSION = "1.5"
SBOM_SUFFIX = ".sbom.json"
PROVENANCE_SUFFIX = ".provenance.json"
IN_TOTO_TYPE = "https://in-toto.io/Statement/v1"
SLSA_PREDICATE_TYPE = "https://slsa.dev/provenance/v1"
BUILD_TYPE = "https://architect-agent-framework.local/release-build/v1"


class ManifestError(Exception):
    """A rule that makes the manifest, SBOM, or provenance meaningful failed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestError(message)


def _run(*args: str, repo_root: Path = REPO_ROOT) -> str:
    done = subprocess.run(
        ["git", *args], cwd=str(repo_root), capture_output=True, text=True, encoding="utf-8", check=False
    )
    _require(done.returncode == 0, f"`git {' '.join(args)}` failed: {done.stderr.strip()[:400]}")
    return done.stdout.strip()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_lf(path: Path, payload: dict[str, Any]) -> None:
    """Write deterministic sorted JSON with LF line endings and no timestamps."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _read_json_dict(path: Path, label: str) -> dict[str, Any]:
    _require(path.is_file(), f"{label} is missing: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ManifestError(f"{label} is unreadable ({path.name}): {error}") from error
    _require(isinstance(data, dict), f"{label} must be a JSON object: {path.name}")
    assert isinstance(data, dict)
    return data


def _artifacts(dist_dir: Path = DIST) -> list[Path]:
    """The bundle and the wheel, found by suffix rather than by a repeated name."""
    if not dist_dir.is_dir():
        raise FileNotFoundError(f"dist directory does not exist: {dist_dir}")
    found = sorted(item for item in dist_dir.glob("*") if item.is_file() and item.suffix in {".zip", ".whl"})
    if not found:
        raise FileNotFoundError(f"no artifact in {dist_dir}; build the bundle and the wheel first")
    return found


def verify_sidecar(artifact: Path) -> str:
    """The sidecar digest must be the digest of these bytes: a truncated download fails here."""
    sidecar = artifact.with_suffix(artifact.suffix + ".sha256")
    _require(sidecar.is_file(), f"{artifact.name} has no {sidecar.name} beside it")
    parts = sidecar.read_text(encoding="utf-8").split()
    _require(bool(parts), f"{sidecar.name} is empty")
    recorded, actual = parts[0], sha256_of(artifact)
    _require(recorded == actual, f"{artifact.name}: its sidecar says {recorded[:16]}... and its bytes hash to {actual[:16]}...")
    return actual


def bundle_manifest_facts(bundle: Path) -> dict[str, Any]:
    with zipfile.ZipFile(bundle) as archive:
        document = json.loads(archive.read("BUNDLE-MANIFEST.json").decode("utf-8"))
    return {"version": str(document.get("version", "")), "files": len(document.get("files") or {})}


def require_one_version(version: str, facts: dict[str, Any], artifacts: list[Path]) -> None:
    """The places a version can hide must agree, or the artifacts are not one build."""
    _require(facts["version"] == version, f"the bundle's manifest says {facts['version']!r} and VERSION says {version!r}")
    for artifact in artifacts:
        _require(version in artifact.name, f"{artifact.name} does not carry the version {version}, so it is not from this revision")


def revision_facts(tag: str | None, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """The revision, and an explicit record of which integrity checks the tree allowed."""
    head = _run("rev-parse", "HEAD", repo_root=repo_root)
    dirty = _run("status", "--porcelain", repo_root=repo_root)
    facts: dict[str, Any] = {
        "revision": head, "revision_short": head[:12], "tag": None, "clean_tree": not dirty, "checks_not_performed": [],
    }
    if dirty:
        facts["checks_not_performed"].append(
            "the tree is not clean, so these artifacts are not of a committed revision: " + "; ".join(dirty.splitlines()[:3])
        )
    if tag:
        pointed = _run("rev-list", "-n", "1", tag, repo_root=repo_root)
        _require(pointed == head, f"tag {tag} points at {pointed[:12]} and HEAD is {head[:12]}")
        facts["tag"] = tag
    else:
        facts["checks_not_performed"].append("no --tag was given, so 'a tagged revision' is not established")
    return facts


def _project_metadata(repo_root: Path) -> tuple[dict[str, Any], str]:
    pyproject_path = repo_root / PYPROJECT_NAME
    _require(pyproject_path.is_file(), f"{PYPROJECT_NAME} is missing from {repo_root}")
    try:
        document = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ManifestError(f"{PYPROJECT_NAME} is unreadable: {error}") from error
    project = document.get("project")
    _require(isinstance(project, dict), f"{PYPROJECT_NAME} must define [project]")
    assert isinstance(project, dict)
    name, version = str(project.get("name") or "").strip(), str(project.get("version") or "").strip()
    _require(bool(name and version), f"{PYPROJECT_NAME} [project] must define name and version")
    return project, sha256_of(pyproject_path)


def _bom_metadata(repo_root: Path) -> dict[tuple[str, str], dict[str, Any]]:
    bom_path = repo_root / BOM_NAME
    if not bom_path.is_file():
        return {}
    document = _read_json_dict(bom_path, BOM_NAME)
    return {
        (_pin_deps._normalise(str(i.get("name") or "")), str(i.get("version") or "")): i
        for i in (document.get("components") or [])
        if isinstance(i, dict) and i.get("name") and i.get("version")
    }


def runtime_dependencies(repo_root: Path = REPO_ROOT) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """Parse runtime dependencies dynamically from pyproject.toml and requirements.lock.txt."""
    project, pyproject_sha256 = _project_metadata(repo_root)
    lock_path = repo_root / LOCK_NAME
    _require(lock_path.is_file(), f"{LOCK_NAME} is missing from {repo_root}")
    lock_text = lock_path.read_text(encoding="utf-8")
    try:
        direct_specs = _pin_deps._direct_dependencies(project)
        pins = _pin_deps.parse_lock(lock_text)
        _pin_deps.require_every_pin_hashed(pins)
        _pin_deps.require_pip_can_read_the_lock(lock_text, pins)
        _pin_deps.require_floors_are_pins(pins, direct_specs)
    except _pin_deps.LockError as error:
        raise ManifestError(str(error)) from error
    direct_names = {_pin_deps._normalise(re.split(r"[<>=!~\[; ]", s, maxsplit=1)[0]) for s in direct_specs}
    bom_map = _bom_metadata(repo_root)
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for name, record in sorted(pins.items()):
        for entry in record["entries"]:
            key = (name, str(entry["version"]))
            bom_item = bom_map.get(key, {})
            slot = grouped.setdefault(key, {
                "name": name, "version": key[1], "direct": name in direct_names, "hashes": set(), "markers": [],
                "license": str(bom_item.get("license") or ""), "home_page": str(bom_item.get("home_page") or ""),
                "requires_python": str(bom_item.get("requires_python") or ""),
            })
            slot["hashes"].update(entry["hashes"])
            if entry["marker"] and entry["marker"] not in slot["markers"]:
                slot["markers"].append(entry["marker"])
    deps = [{**v, "sha256": sorted(v["hashes"]), "markers": sorted(v["markers"])} for _, v in sorted(grouped.items())]
    lic = project.get("license")
    proj_lic = str(lic.get("text") or "") if isinstance(lic, dict) else (str(lic) if isinstance(lic, str) else "")
    info = {"name": str(project["name"]), "version": str(project["version"]), "license": proj_lic.strip(), "pyproject_sha256": pyproject_sha256}
    return info, deps, sha256_of(lock_path)


def build_sbom(
    project_info: dict[str, Any], deps: list[dict[str, Any]], artifacts: list[dict[str, Any]],
    revision: dict[str, Any], lock_sha256: str,
) -> dict[str, Any]:
    """Build deterministic CycloneDX 1.5 SBOM from resolved dependencies and artifacts."""
    product, version = project_info["name"], project_info["version"]
    root_ref = f"pkg:pypi/{product}@{version}"
    art_sig = ",".join(f"{i['name']}:{i['sha256']}" for i in sorted(artifacts, key=lambda x: x["name"]))
    serial = uuid.uuid5(uuid.NAMESPACE_URL, f"aaf-sbom:{product}:{version}:{revision['revision']}:{art_sig}")
    root_props = [
        {"name": "aaf:clean_tree", "value": str(bool(revision["clean_tree"])).lower()},
        {"name": "aaf:git_revision", "value": revision["revision"]},
        {"name": "aaf:lock_sha256", "value": lock_sha256},
        {"name": "aaf:runtime_dependency_count", "value": str(len(deps))},
    ]
    if revision.get("tag"):
        root_props.append({"name": "aaf:git_tag", "value": str(revision["tag"])})
    root_comp: dict[str, Any] = {
        "type": "application", "bom-ref": root_ref, "name": product, "version": version,
        "purl": root_ref, "properties": root_props,
    }
    if project_info.get("license"):
        root_comp["licenses"] = [{"license": {"id": project_info["license"]}}]
    components: list[dict[str, Any]] = []
    dep_refs: list[str] = []
    for item in sorted(artifacts, key=lambda x: x["name"]):
        art_ref = f"artifact:{item['name']}"
        dep_refs.append(art_ref)
        components.append({
            "type": "file", "bom-ref": art_ref, "name": item["name"], "version": version,
            "hashes": [{"alg": "SHA-256", "content": item["sha256"]}],
            "properties": [{"name": "aaf:bytes", "value": str(item["bytes"])}, {"name": "aaf:kind", "value": "release-artifact"}],
        })
    for dep in deps:
        purl = f"pkg:pypi/{dep['name']}@{dep['version']}"
        dep_refs.append(purl)
        props = [{"name": "aaf:dependency_kind", "value": "direct" if dep["direct"] else "transitive"}]
        if dep.get("requires_python"):
            props.append({"name": "aaf:requires_python", "value": dep["requires_python"]})
        if dep.get("markers"):
            props.append({"name": "aaf:markers", "value": "; ".join(dep["markers"])})
        comp: dict[str, Any] = {
            "type": "library", "bom-ref": purl, "name": dep["name"], "version": dep["version"],
            "purl": purl, "scope": "required", "properties": props,
            "hashes": [{"alg": "SHA-256", "content": h} for h in dep["sha256"]],
        }
        if dep.get("license"):
            comp["licenses"] = [{"license": {"name": dep["license"]}}]
        if dep.get("home_page"):
            comp["externalReferences"] = [{"type": "website", "url": dep["home_page"]}]
        components.append(comp)
    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.5.schema.json",
        "bomFormat": SBOM_FORMAT, "specVersion": SBOM_SPEC_VERSION,
        "serialNumber": f"urn:uuid:{serial}", "version": 1,
        "metadata": {"component": root_comp, "tools": {"components": [{"type": "application", "name": "scripts/build_release_manifest.py", "version": version}]}},
        "components": components,
        "dependencies": [{"ref": root_ref, "dependsOn": sorted(dep_refs)}],
    }


def build_provenance(
    project_info: dict[str, Any], artifacts: list[dict[str, Any]], sbom_name: str, sbom_sha256: str,
    revision: dict[str, Any], lock_sha256: str, pyproject_sha256: str,
) -> dict[str, Any]:
    """Build deterministic in-toto v1 / SLSA v1 provenance bound to hashes and git revision."""
    product, version = project_info["name"], project_info["version"]
    subjects = [{"name": i["name"], "digest": {"sha256": i["sha256"]}} for i in artifacts]
    subjects.append({"name": sbom_name, "digest": {"sha256": sbom_sha256}})
    subjects.sort(key=lambda item: item["name"])
    inv_id = hashlib.sha256(f"{product}:{version}:{revision['revision']}:{sbom_sha256}".encode("utf-8")).hexdigest()
    return {
        "_type": IN_TOTO_TYPE, "subject": subjects, "predicateType": SLSA_PREDICATE_TYPE,
        "predicate": {
            "buildDefinition": {
                "buildType": BUILD_TYPE,
                "externalParameters": {
                    "product": product, "version": version, "tag": revision.get("tag"),
                    "cleanTree": bool(revision.get("clean_tree")),
                    "checksNotPerformed": list(revision.get("checks_not_performed") or []),
                    "pyproject": {"name": PYPROJECT_NAME, "sha256": pyproject_sha256},
                    "lockfile": {"name": LOCK_NAME, "sha256": lock_sha256},
                },
                "internalParameters": {
                    "sbom": {"name": sbom_name, "sha256": sbom_sha256, "bomFormat": SBOM_FORMAT, "specVersion": SBOM_SPEC_VERSION},
                    "manifest": {"name": MANIFEST_NAME, "schema": SCHEMA},
                },
                "resolvedDependencies": [
                    {"uri": f"git+file://{product}@{revision['revision']}", "digest": {"gitCommit": revision["revision"]}},
                    {"name": LOCK_NAME, "digest": {"sha256": lock_sha256}},
                    {"name": sbom_name, "digest": {"sha256": sbom_sha256}},
                ],
            },
            "runDetails": {
                "builder": {"id": "scripts/build_release_manifest.py", "version": {"product": version, "gitCommit": revision["revision"]}},
                "metadata": {"invocationId": inv_id},
            },
        },
    }


def _collect_release_inputs(
    dist_dir: Path, tag: str | None, repo_root: Path
) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], str, dict[str, Any], dict[str, Any]]:
    artifacts = _artifacts(dist_dir)
    version_path = repo_root / "VERSION"
    _require(version_path.is_file(), f"VERSION is missing from {repo_root}")
    version = version_path.read_text(encoding="utf-8").strip()
    project_info, deps, lock_sha256 = runtime_dependencies(repo_root)
    _require(project_info["version"] == version, f"{PYPROJECT_NAME} version {project_info['version']!r} disagrees with VERSION {version!r}")
    bundle = next((item for item in artifacts if item.suffix == ".zip"), None)
    wheel = next((item for item in artifacts if item.suffix == ".whl"), None)
    _require(bundle is not None, f"no bundle (.zip) in {dist_dir}")
    _require(wheel is not None, f"no wheel (.whl) in {dist_dir}")
    assert bundle is not None  # narrowed for mypy
    facts = bundle_manifest_facts(bundle)
    require_one_version(version, facts, artifacts)
    recorded = [{"name": a.name, "bytes": a.stat().st_size, "sha256": verify_sidecar(a)} for a in artifacts]
    return version, project_info, deps, recorded, lock_sha256, facts, revision_facts(tag, repo_root=repo_root)


def build(
    out_dir: Path | None = None, tag: str | None = None, *, dist_dir: Path | None = None, repo_root: Path = REPO_ROOT,
) -> int:
    target_dist = (dist_dir or (repo_root / "dist")).resolve()
    target_out = (out_dir or target_dist).resolve()
    try:
        version, project_info, deps, recorded, lock_sha256, facts, revision = _collect_release_inputs(target_dist, tag, repo_root)
    except (ManifestError, FileNotFoundError, zipfile.BadZipFile, KeyError, json.JSONDecodeError) as error:
        print(f"RELEASE_MANIFEST=FAIL {error}", file=sys.stderr)
        return 1

    product = project_info["name"]
    sbom_name, prov_name = f"{product}-{version}{SBOM_SUFFIX}", f"{product}-{version}{PROVENANCE_SUFFIX}"
    sbom_path, prov_path = target_out / sbom_name, target_out / prov_name
    write_json_lf(sbom_path, build_sbom(project_info, deps, recorded, revision, lock_sha256))
    sbom_sha256 = sha256_of(sbom_path)
    write_json_lf(prov_path, build_provenance(project_info, recorded, sbom_name, sbom_sha256, revision, lock_sha256, project_info["pyproject_sha256"]))
    prov_sha256 = sha256_of(prov_path)

    manifest = {
        "schema": SCHEMA, "product": product, "version": version, "artifacts": recorded, **revision,
        "bundle_manifest": facts, "dependency_lock": _lock_facts(repo_root),
        "sbom": {"name": sbom_name, "sha256": sbom_sha256, "format": SBOM_FORMAT, "spec_version": SBOM_SPEC_VERSION, "runtime_dependencies": len(deps)},
        "provenance": {"name": prov_name, "sha256": prov_sha256, "type": IN_TOTO_TYPE, "predicate_type": SLSA_PREDICATE_TYPE},
    }
    write_json_lf(target_out / MANIFEST_NAME, manifest)
    state = "PASS" if not manifest["checks_not_performed"] else "PASS-INCOMPLETE"
    print(f"RELEASE_MANIFEST={state} version={version} artifacts={len(recorded)} deps={len(deps)} revision={manifest['revision_short']} tag={manifest['tag']} out={target_out / MANIFEST_NAME}")
    for note in manifest["checks_not_performed"]:
        print(f"RELEASE_MANIFEST=NOT_PERFORMED {note}")
    return 0


def _verify_sbom(
    sbom_path: Path, project_info: dict[str, Any], deps: list[dict[str, Any]],
    recorded: list[dict[str, Any]], revision: dict[str, Any], lock_sha256: str,
) -> tuple[str, str | None]:
    sbom = _read_json_dict(sbom_path, "SBOM")
    product, version = project_info["name"], project_info["version"]
    _require(sbom.get("bomFormat") == SBOM_FORMAT and sbom.get("specVersion") == SBOM_SPEC_VERSION, f"SBOM must be {SBOM_FORMAT} {SBOM_SPEC_VERSION}")
    root_comp = (sbom.get("metadata") or {}).get("component") or {}
    expected_ref = f"pkg:pypi/{product}@{version}"
    _require(root_comp.get("name") == product and root_comp.get("version") == version and root_comp.get("bom-ref") == expected_ref, f"SBOM metadata.component mismatch: expected {expected_ref}")
    props = {str(p.get("name")): str(p.get("value")) for p in root_comp.get("properties") or [] if isinstance(p, dict)}
    _require(props.get("aaf:git_revision") == revision["revision"] and props.get("aaf:lock_sha256") == lock_sha256, "SBOM git_revision or lock_sha256 mismatch")
    if revision.get("tag"):
        _require(props.get("aaf:git_tag") == revision["tag"], f"SBOM git_tag {props.get('aaf:git_tag')!r} != {revision['tag']!r}")

    components = sbom.get("components")
    _require(isinstance(components, list), "SBOM components must be a list")
    assert isinstance(components, list)
    file_comps = {str(c.get("name") or ""): c for c in components if isinstance(c, dict) and c.get("type") == "file"}
    expected_files = {item["name"]: item["sha256"] for item in recorded}
    _require(set(file_comps) == set(expected_files), f"SBOM artifact set mismatch: {sorted(file_comps)} != {sorted(expected_files)}")
    for fname, fsha in expected_files.items():
        hashes = {h.get("alg"): h.get("content") for h in file_comps[fname].get("hashes") or [] if isinstance(h, dict)}
        _require(hashes.get("SHA-256") == fsha and file_comps[fname].get("version") == version, f"SBOM artifact hash/version mismatch for {fname}")

    lib_comps = {(str(c.get("name") or ""), str(c.get("version") or "")): c for c in components if isinstance(c, dict) and c.get("type") == "library"}
    expected_libs = {(d["name"], d["version"]): d for d in deps}
    missing, extra = sorted(set(expected_libs) - set(lib_comps)), sorted(set(lib_comps) - set(expected_libs))
    _require(not missing and not extra, f"SBOM runtime dependencies mismatch: missing={missing[:5]}, extra={extra[:5]}")
    for key, dep in expected_libs.items():
        comp = lib_comps[key]
        _require(comp.get("purl") == f"pkg:pypi/{key[0]}@{key[1]}", f"SBOM purl mismatch for {key[0]}=={key[1]}")
        got_hashes = {h.get("content") for h in comp.get("hashes") or [] if isinstance(h, dict) and h.get("alg") == "SHA-256"}
        _require(got_hashes == set(dep["sha256"]) and bool(got_hashes), f"SBOM dependency hashes mismatch for {key[0]}=={key[1]}")

    dep_graph = {d.get("ref"): set(d.get("dependsOn") or []) for d in sbom.get("dependencies") or [] if isinstance(d, dict)}
    expected_refs = {f"artifact:{name}" for name in expected_files} | {f"pkg:pypi/{n}@{v}" for n, v in expected_libs}
    _require(expected_refs <= dep_graph.get(expected_ref, set()), "SBOM dependencies graph does not cover every artifact and runtime dependency")
    return sha256_of(sbom_path), props.get("aaf:git_tag")


def _verify_provenance(
    prov_path: Path, project_info: dict[str, Any], recorded: list[dict[str, Any]],
    sbom_name: str, sbom_sha256: str, sbom_tag: str | None, revision: dict[str, Any], lock_sha256: str, repo_root: Path,
) -> str:
    prov = _read_json_dict(prov_path, "provenance")
    _require(prov.get("_type") == IN_TOTO_TYPE and prov.get("predicateType") == SLSA_PREDICATE_TYPE, "provenance statement type or predicateType mismatch")
    subjects = {s.get("name"): (s.get("digest") or {}).get("sha256") for s in prov.get("subject") or [] if isinstance(s, dict)}
    expected_subjects = {item["name"]: item["sha256"] for item in recorded}
    expected_subjects[sbom_name] = sbom_sha256
    _require(subjects == expected_subjects, "provenance subject digests do not match artifacts and SBOM on disk")

    pred = prov.get("predicate") or {}
    build_def = pred.get("buildDefinition") or {}
    _require(build_def.get("buildType") == BUILD_TYPE, "provenance buildType mismatch")
    ext = build_def.get("externalParameters") or {}
    _require(ext.get("product") == project_info["name"] and ext.get("version") == project_info["version"], "provenance externalParameters product/version mismatch")
    _require((ext.get("lockfile") or {}).get("sha256") == lock_sha256 and (ext.get("pyproject") or {}).get("sha256") == project_info["pyproject_sha256"], "provenance lockfile or pyproject sha256 mismatch")
    recorded_tag = ext.get("tag")
    _require(recorded_tag == sbom_tag, f"provenance tag {recorded_tag!r} != SBOM tag {sbom_tag!r}")
    if revision.get("tag"):
        _require(recorded_tag == revision["tag"], f"provenance tag {recorded_tag!r} != {revision['tag']!r}")
    if recorded_tag:
        _require(_run("rev-list", "-n", "1", str(recorded_tag), repo_root=repo_root) == revision["revision"], f"provenance tag {recorded_tag} does not point at HEAD {revision['revision_short']}")

    internal_sbom = (build_def.get("internalParameters") or {}).get("sbom") or {}
    _require(internal_sbom.get("name") == sbom_name and internal_sbom.get("sha256") == sbom_sha256, "provenance internalParameters.sbom mismatch")
    resolved = build_def.get("resolvedDependencies") or []
    commits = [r.get("digest", {}).get("gitCommit") for r in resolved if isinstance(r, dict) and "gitCommit" in (r.get("digest") or {})]
    sha_refs = {(r.get("name"), (r.get("digest") or {}).get("sha256")) for r in resolved if isinstance(r, dict) and r.get("name")}
    _require(commits == [revision["revision"]], f"provenance gitCommit {commits!r} != HEAD {revision['revision']!r}")
    _require((LOCK_NAME, lock_sha256) in sha_refs and (sbom_name, sbom_sha256) in sha_refs, "provenance resolvedDependencies missing lockfile or SBOM digest")
    builder_ver = ((pred.get("runDetails") or {}).get("builder") or {}).get("version") or {}
    _require(builder_ver.get("gitCommit") == revision["revision"] and builder_ver.get("product") == project_info["version"], "provenance runDetails.builder.version mismatch")
    return sha256_of(prov_path)


def verify(
    dist_dir: Path | None = None, out_dir: Path | None = None, tag: str | None = None, *, repo_root: Path = REPO_ROOT,
) -> int:
    """Verify artifacts, CycloneDX SBOM, provenance statement, and release manifest (fail closed)."""
    target_dist = (dist_dir or (repo_root / "dist")).resolve()
    target_out = (out_dir or target_dist).resolve()
    try:
        version, project_info, deps, recorded, lock_sha256, _facts, revision = _collect_release_inputs(target_dist, tag, repo_root)
        product = project_info["name"]
        sbom_name, prov_name = f"{product}-{version}{SBOM_SUFFIX}", f"{product}-{version}{PROVENANCE_SUFFIX}"
        sbom_path, prov_path = target_out / sbom_name, target_out / prov_name
        _require(sorted(target_out.glob(f"*{SBOM_SUFFIX}")) == [sbom_path], f"expected exactly {sbom_name} in {target_out}")
        _require(sorted(target_out.glob(f"*{PROVENANCE_SUFFIX}")) == [prov_path], f"expected exactly {prov_name} in {target_out}")
        sbom_sha256, sbom_tag = _verify_sbom(sbom_path, project_info, deps, recorded, revision, lock_sha256)
        prov_sha256 = _verify_provenance(prov_path, project_info, recorded, sbom_name, sbom_sha256, sbom_tag, revision, lock_sha256, repo_root)
        manifest = _read_json_dict(target_out / MANIFEST_NAME, MANIFEST_NAME)
        _require(manifest.get("schema") == SCHEMA and manifest.get("product") == product and manifest.get("version") == version, "RELEASE-MANIFEST.json schema, product, or version mismatch")
        _require(manifest.get("revision") == revision["revision"] and manifest.get("tag") == sbom_tag, "RELEASE-MANIFEST.json revision or tag mismatch")
        _require(manifest.get("artifacts") == recorded, "RELEASE-MANIFEST.json artifacts do not match disk")
        _require((manifest.get("sbom") or {}).get("sha256") == sbom_sha256 and (manifest.get("provenance") or {}).get("sha256") == prov_sha256, "RELEASE-MANIFEST.json sbom or provenance digest mismatch")
        _require((manifest.get("dependency_lock") or {}).get("sha256") == lock_sha256, "RELEASE-MANIFEST.json dependency_lock sha256 mismatch")
    except (ManifestError, FileNotFoundError, zipfile.BadZipFile, KeyError, json.JSONDecodeError) as error:
        print(f"RELEASE_VERIFY=FAIL {error}", file=sys.stderr)
        return 1

    print(f"RELEASE_VERIFY=PASS product={product} version={version} artifacts={len(recorded)} deps={len(deps)} revision={revision['revision_short']} sbom={sbom_name} provenance={prov_name}")
    return 0


def _lock_facts(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """The lock and its bill of materials travel with the artifacts, so record that they did."""
    lock = repo_root / LOCK_NAME
    facts: dict[str, Any] = {"name": LOCK_NAME, "sha256": sha256_of(lock) if lock.is_file() else None}
    bom = repo_root / BOM_NAME
    if bom.is_file():
        document = json.loads(bom.read_text(encoding="utf-8"))
        facts["bom"] = {"name": BOM_NAME, "sha256": sha256_of(bom), "components": len(document.get("components") or [])}
    return facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or verify release manifest, CycloneDX SBOM, and provenance.")
    parser.add_argument("--dist-dir", type=Path, default=None, help="directory containing built wheel and bundle (default: dist/)")
    parser.add_argument("--out", type=Path, default=None, help="directory for manifest/SBOM/provenance (default: --dist-dir)")
    parser.add_argument("--tag", default=None, help="the tag this revision must carry (checked, not assumed)")
    parser.add_argument("--verify", action="store_true", help="verify built artifacts, CycloneDX SBOM, provenance, and manifest")
    args = parser.parse_args(argv)
    return verify(args.dist_dir, args.out, args.tag) if args.verify else build(args.out, args.tag, dist_dir=args.dist_dir)


if __name__ == "__main__":
    sys.exit(main())
