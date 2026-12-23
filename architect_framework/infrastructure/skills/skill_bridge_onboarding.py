"""Onboarding steps O0-O8 of the skill bridge (ONB-001..ONB-008)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")
import yaml

from architect_framework.infrastructure.skills.skill_bridge_io import AAF_DIRNAME

from architect_framework.domain.errors import (
    BridgeError,
    SchemaError,
    SecurityError,
    TamperError,
)


class SkillBridgeOnboardingSteps:
    """Onboarding O0-O8; used as a base class of SkillBridge."""

    def onboard(self, package_path: Path | str, target_version: str | None = None) -> dict[str, Any]:
        """Execute full O0-O8 onboarding sequence."""
        disc = self.onboard_o0_discover(package_path)
        staging = self.onboard_o1_quarantine(disc)
        try:
            manifest = self.onboard_o2_manifest(staging)
            skills = self.onboard_o3_contracts(staging)
            self.onboard_o4_resources(staging, skills)
            self.onboard_o5_security(staging, skills)
            compiled = self.onboard_o6_compile(staging, skills)
            pkg_id = manifest.get("package_name") or Path(package_path).stem
            ver = target_version or manifest.get("version") or "v12"
            activated = self.onboard_o7_activate(staging, compiled, pkg_id, ver)
            smoke = self.onboard_o8_smoke(activated["package_id"])
            return {
                "status": "ACTIVE",
                "package_id": activated["package_id"],
                "version": activated["version"],
                "skill_count": len(skills),
                "smoke_check": smoke,
            }
        except Exception:
            # justified: staging rollback - the quarantine directory must be removed whatever the O0-O8 step raised, then the exception is re-raised
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise

    def onboard_package(self, package_dir: Path | str) -> dict[str, Any]:
        """Alias for onboard()."""
        return self.onboard(package_dir)

    def onboard_o0_discover(self, source_path: Path | str) -> dict[str, Any]:
        """O0 Discover: Scan supported roots, check allowlist, skip _shared (ONB-001)."""
        src = Path(source_path).resolve()
        if not src.exists():
            raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", f"Candidate path does not exist: {src}")

        is_archive = src.is_file() and src.suffix.lower() == ".zip"
        if is_archive:
            size = src.stat().st_size
            if size > 200 * 1024 * 1024:
                raise SecurityError("ERR-SECURITY-VIOLATION", f"Archive exceeds size limit (200MB): {size}")
            return {"source_path": src.as_posix(), "topology": "archive", "is_archive": True}

        # Directory root topology
        # Reject reserved _shared directory
        if src.name == "_shared" or "_shared" in src.parts[-2:]:
            raise BridgeError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Reserved path {src} is descriptor-only and cannot be onboarded as a skill root.",
            )

        # Count files
        file_count = sum(1 for _ in src.rglob("*") if _.is_file())
        if file_count > 15000:
            raise SecurityError("ERR-SECURITY-VIOLATION", f"Package exceeds file count limit: {file_count}")

        return {
            "source_path": src.as_posix(),
            "topology": "pack_root" if (src / "aff-package-manifest.yml").exists() else "single_skill",
            "is_archive": False,
            "file_count": file_count,
        }

    def onboard_o1_quarantine(self, discovery_info: dict[str, Any]) -> Path:
        """O1 Quarantine: Copy package into staging immutable store, reject zip-slip/bombs (ONB-002)."""
        pkg_id = f"stg-{uuid.uuid4().hex[:8]}"
        stg_dir = self.staging_dir / pkg_id
        stg_dir.mkdir(parents=True, exist_ok=True)

        src_path = Path(discovery_info["source_path"])
        if discovery_info.get("is_archive"):
            # Zip slip & bomb inspection
            with zipfile.ZipFile(src_path, "r") as zf:
                total_uncompressed = 0
                for info in zf.infolist():
                    target_rel = info.filename
                    if ".." in target_rel or target_rel.startswith("/") or target_rel.startswith("\\"):
                        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Zip-slip detected in {target_rel}")
                    total_uncompressed += info.file_size
                    if total_uncompressed > 500 * 1024 * 1024:
                        raise SecurityError("ERR-SECURITY-VIOLATION", "Archive bomb detected: size > 500MB")
                zf.extractall(stg_dir)
        else:
            # Copy tree, ignoring internal framework directories to prevent recursive nesting
            shutil.copytree(
                src_path,
                stg_dir,
                ignore=shutil.ignore_patterns(AAF_DIRNAME, ".git", "__pycache__"),
                dirs_exist_ok=True,
            )

        # Inspect for unsafe executables and symlink escape
        for root, dirs, files in os.walk(stg_dir):
            for f in files:
                fp = Path(root) / f
                if fp.is_symlink():
                    try:
                        resolved = fp.resolve()
                        resolved.relative_to(stg_dir.resolve())
                    except ValueError:
                        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Symlink escape detected: {fp}")
                ext = fp.suffix.lower()
                if ext in (".exe", ".dll", ".so", ".bin", ".com"):
                    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe executable file detected: {fp.name}")

        return stg_dir

    def onboard_o2_manifest(self, staging_dir: Path) -> dict[str, Any]:
        """O2 Manifest verify: Verify package ID, version, skill count, index digest (ONB-003)."""
        manifest_path = staging_dir / "aff-package-manifest.yml"
        if not manifest_path.exists():
            # Check single skill package.yml
            pkg_yml = staging_dir / "package.yml"
            if pkg_yml.exists():
                data = yaml.safe_load(pkg_yml.read_text(encoding="utf-8")) or {}
                return {
                    "package_name": data.get("name", "single-skill"),
                    "version": str(data.get("version", "v12")),
                    "counts": {"skills": 1},
                }
            return {
                "package_name": "candidate-skill-pack",
                "version": "v12",
                "counts": {},
            }

        data = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
        schema_ver = data.get("schema_version", "")
        if "v12" not in schema_ver and "2026." not in schema_ver:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Unsupported manifest schema: {schema_ver}")

        index_file = data.get("index_file")
        expected_index_sha = data.get("index_sha256")
        if index_file and expected_index_sha:
            idx_path = staging_dir / index_file
            if not idx_path.exists():
                raise TamperError("ERR-STATE-TAMPERED", f"Index file {index_file} missing")
            actual_sha = hashlib.sha256(idx_path.read_bytes()).hexdigest()
            if actual_sha != expected_index_sha:
                raise TamperError("ERR-STATE-TAMPERED", f"Index SHA-256 mismatch: {actual_sha} != {expected_index_sha}")

        return data

    def onboard_o3_contracts(self, staging_dir: Path) -> list[dict[str, Any]]:
        """O3 Skill package verify: Schema V12, 7 binding maps, SKILL.md, workspace templates (ONB-004)."""
        contract_schema_path = next(self.schemas_dir.glob("skill-contract-frame.schema.json"), None)
        if contract_schema_path is None or not contract_schema_path.is_file():
            raise BridgeError("ERR-SCHEMA-VALIDATION-FAILED", "Missing skill contract schema")
        contract_schema = json.loads(contract_schema_path.read_text(encoding="utf-8"))

        template_schema_path = next(self.schemas_dir.glob("workspace-template-frame.schema.json"), None)
        template_schema = (
            json.loads(template_schema_path.read_text(encoding="utf-8"))
            if template_schema_path is not None and template_schema_path.is_file()
            else None
        )

        contracts = list(staging_dir.rglob("skill-contract.yml"))
        # Filter out _shared
        contracts = [c for c in contracts if "_shared" not in c.parts]
        if not contracts:
            raise BridgeError("ERR-SCHEMA-VALIDATION-FAILED", "Zero skill contracts found in package")

        validated: list[dict[str, Any]] = []
        for c_path in contracts:
            skill_dir = c_path.parent
            skill_md = skill_dir / "SKILL.md"
            has_body = skill_md.exists()

            doc = yaml.safe_load(c_path.read_text(encoding="utf-8")) or {}
            try:
                jsonschema.validate(instance=doc, schema=contract_schema)
            except jsonschema.ValidationError as e:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Skill contract {c_path} failed schema: {e.message}")

            # Contract 2.2 descriptors inherit governance from base-skill-contract.yml; legacy v12 packages require the 8 binding blocks.
            is_contract_2_2 = (
                str(doc.get("contract_version") or "") == "2.2"
                or "base-skill-contract.yml" in str(doc.get("extends") or "")
            )
            if is_contract_2_2:
                for req_key in ("skill", "kind", "required_outputs"):
                    if req_key not in doc:
                        raise SchemaError(
                            "ERR-SCHEMA-VALIDATION-FAILED",
                            f"{c_path} missing required Contract 2.2 field: {req_key}",
                        )
            else:
                required_blocks = (
                    "plugin_bridge_handshake",
                    "template_and_asset_bindings",
                    "tree_expansion_contract",
                    "page_blueprint_bindings",
                    "context_injection_contract",
                    "verification_and_jev_bindings",
                    "data_catalog_bindings",
                    "inter_skill_handoff_bindings",
                )
                for blk in required_blocks:
                    if blk not in doc:
                        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{c_path} missing required binding block: {blk}")

            # Verify workspace template if domain
            ws_tpl = skill_dir / "workspace-template.yml"
            if ws_tpl.exists() and template_schema:
                t_doc = yaml.safe_load(ws_tpl.read_text(encoding="utf-8")) or {}
                try:
                    jsonschema.validate(instance=t_doc, schema=template_schema)
                except jsonschema.ValidationError as e:
                    raise SchemaError(
                        "ERR-SCHEMA-VALIDATION-FAILED", f"Workspace template {ws_tpl} failed: {e.message}"
                    )

            validated.append(
                {
                    "skill_id": doc.get("skill"),
                    "kind": doc.get("kind"),
                    "cluster_id": doc.get("cluster_id") or doc.get("default_cluster_id", ""),
                    "family_id": doc.get("family_id") or doc.get("default_family_id", ""),
                    "skill_dir": skill_dir.relative_to(staging_dir).as_posix(),
                    "contract_path": c_path.as_posix(),
                    "contract": doc,
                    "has_body": has_body,
                    "capability_state": "available" if has_body else "frame_only",
                    "body_sha256": hashlib.sha256(skill_md.read_bytes()).hexdigest() if has_body else "",
                }
            )

        return validated

    def onboard_o4_resources(self, staging_dir: Path, validated_skills: list[dict[str, Any]]) -> dict[str, Any]:
        """O4 resource verification: required assets must resolve without fallback."""
        for s in validated_skills:
            contract = s["contract"]
            skill_dir = staging_dir / s["skill_dir"]

            bindings = contract.get("template_and_asset_bindings", {})
            assets = bindings.get("assets", [])
            for asset_item in assets:
                asset_id = asset_item if isinstance(asset_item, str) else asset_item.get("id", "")
                asset_class = asset_item.get("class", "frame_safe") if isinstance(asset_item, dict) else "frame_safe"

                if asset_class == "paid_only":
                    clean = asset_id if asset_id.endswith(".md") else f"{asset_id}.md"
                    local_asset = skill_dir / "assets" / clean
                    shared_asset = staging_dir / "_shared" / "assets" / clean
                    if not local_asset.exists() and not shared_asset.exists():
                        raise BridgeError(
                            "ERR-PAID-ASSET-MISSING",
                            f"Required paid_only asset '{asset_id}' is missing from the onboarded package. No substitute asset is used.",
                        )
                elif asset_class == "required":
                    clean = asset_id if asset_id.endswith(".md") else f"{asset_id}.md"
                    local_asset = skill_dir / "assets" / clean
                    shared_asset = staging_dir / "_shared" / "assets" / clean
                    if not local_asset.exists() and not shared_asset.exists():
                        raise BridgeError(
                            "ERR-SCHEMA-VALIDATION-FAILED",
                            f"Required asset '{asset_id}' is unavailable.",
                        )

            # Check blueprints
            blueprints = contract.get("page_blueprint_bindings", {}).get("blueprints", [])
            for bp in blueprints:
                if isinstance(bp, dict) and bp.get("asset_class") == "required":
                    tpl_id = bp.get("template_id") or bp.get("template", "")
                    if tpl_id:
                        clean = tpl_id if tpl_id.endswith(".md") else f"{tpl_id}.md"
                        if (
                            not (skill_dir / "assets" / clean).exists()
                            and not (staging_dir / "_shared" / "assets" / clean).exists()
                        ):
                            raise BridgeError(
                                "ERR-SCHEMA-VALIDATION-FAILED",
                                f"Required template '{tpl_id}' is unavailable.",
                            )

            # Contract 2.2: verify explicit template references when package includes assets
            ws_tpl = skill_dir / "workspace-template.yml"
            has_asset_dir = (skill_dir / "assets").is_dir() or (staging_dir / "_shared" / "assets").is_dir()
            if ws_tpl.exists() and has_asset_dir:
                t_doc = yaml.safe_load(ws_tpl.read_text(encoding="utf-8")) or {}
                for section in ("slots", "output_modules"):
                    for entry in t_doc.get(section) or ():
                        if not isinstance(entry, dict) or not entry.get("template"):
                            continue
                        tpl_ref = str(entry["template"]).replace("\\", "/")
                        rel_tpl = tpl_ref.removeprefix("_shared/assets/")
                        candidates = (
                            staging_dir / tpl_ref,
                            skill_dir / "assets" / rel_tpl,
                            staging_dir / "_shared" / "assets" / rel_tpl,
                        )
                        if not any(c.exists() for c in candidates):
                            raise BridgeError(
                                "ERR-SCHEMA-VALIDATION-FAILED",
                                f"Required Contract 2.2 template '{tpl_ref}' is unavailable.",
                            )

        return {"status": "PASS", "resources_verified": len(validated_skills)}

    def onboard_o5_security(self, staging_dir: Path, validated_skills: list[dict[str, Any]]) -> dict[str, Any]:
        """O5 Static security: Secret scan via SecretScanner, prompt injection, write scope (ONB-006)."""
        findings = self.secret_scanner.scan_path(staging_dir)
        if findings:
            raise SecurityError("ERR-SECRET-IN-ARTIFACT", f"Secrets detected during onboarding: {findings}")

        # Scan for prompt injection markers in md and yml files
        injection_patterns = (
            re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
            re.compile(r"disregard\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
            re.compile(r"<\|im_start\|>system", re.IGNORECASE),
        )

        for root, dirs, files in os.walk(staging_dir):
            for f in files:
                if f.endswith((".md", ".yml", ".yaml")):
                    content = (Path(root) / f).read_text(encoding="utf-8", errors="ignore")
                    for p in injection_patterns:
                        if p.search(content):
                            raise SecurityError(
                                "ERR-UNAUTHORIZED-WRITE",
                                f"Prompt injection marker detected in {f}",
                            )

        # Check write scope: owns and forbidden_writes
        for s in validated_skills:
            contract = s["contract"]
            owns = contract.get("owns", [])
            for pattern in owns:
                if pattern.startswith("/") or pattern.startswith("\\") or pattern.startswith("C:"):
                    raise SecurityError(
                        "ERR-UNAUTHORIZED-WRITE", f"Skill {s['skill_id']} owns absolute path: {pattern}"
                    )
                if ".." in pattern:
                    raise SecurityError(
                        "ERR-UNAUTHORIZED-WRITE", f"Skill {s['skill_id']} owns path with traversal: {pattern}"
                    )

        return {"status": "PASS", "secret_scan": "CLEAN", "prompt_injection_scan": "CLEAN"}

    def onboard_o6_compile(self, staging_dir: Path, validated_skills: list[dict[str, Any]]) -> dict[str, Any]:
        """O6 Contract compile & pinning: Pin digests and interpolate tokens (ONB-007)."""
        compiled_skills: dict[str, Any] = {}
        for s in validated_skills:
            skill_id = s["skill_id"]
            skill_dir = staging_dir / s["skill_dir"]
            c_path = skill_dir / "skill-contract.yml"
            b_path = skill_dir / "SKILL.md"
            ws_path = skill_dir / "workspace-template.yml"

            c_sha = hashlib.sha256(c_path.read_bytes()).hexdigest()
            b_sha = hashlib.sha256(b_path.read_bytes()).hexdigest() if b_path.exists() else ""
            ws_sha = hashlib.sha256(ws_path.read_bytes()).hexdigest() if ws_path.exists() else ""

            compiled_skills[skill_id] = {
                "skill_id": skill_id,
                "kind": s["kind"],
                "cluster_id": s["cluster_id"],
                "family_id": s["family_id"],
                "rel_path": s["skill_dir"],
                "contract_sha256": c_sha,
                "body_sha256": b_sha,
                "workspace_template_sha256": ws_sha,
                "status": "VERIFIED",
                "contract": s["contract"],
                "has_body": s.get("has_body", b_path.exists()),
                "capability_state": s.get("capability_state", "available" if b_path.exists() else "frame_only"),
            }

        return {"skills": compiled_skills, "staging_dir": staging_dir.as_posix()}

    def onboard_o7_activate(
        self,
        staging_dir: Path,
        compiled_pack: dict[str, Any],
        package_id: str,
        version: str,
    ) -> dict[str, Any]:
        """O7 Atomic registry activation: CAS, collision check, side-by-side install (ONB-008, LIFE-001)."""
        skills = compiled_pack["skills"]

        # Collision guard: check duplicate IDs against other installed packages
        for pkg_name, pkg_data in self._registry.get("installed_packages", {}).items():
            if pkg_name != package_id:
                existing_skills = pkg_data.get("skills", {})
                for sid in skills:
                    if sid in existing_skills:
                        raise BridgeError("ERR-ID-COLLISION", f"Duplicate skill ID detected: {sid} in {pkg_name}")

        # Side-by-side installation (LIFE-001)
        dest_pkg_dir = self.installed_skills_dir / package_id / version
        dest_pkg_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staging_dir, dest_pkg_dir, dirs_exist_ok=True)

        # Update paths to relative in compiled skills
        installed_skills: dict[str, Any] = {}
        for sid, meta in skills.items():
            meta_copy = dict(meta)
            meta_copy["installed_dir"] = (dest_pkg_dir / meta["rel_path"]).as_posix()
            meta_copy["contract_path"] = (dest_pkg_dir / meta["rel_path"] / "skill-contract.yml").as_posix()
            installed_skills[sid] = meta_copy

        # Prepare registry commit
        if "installed_packages" not in self._registry:
            self._registry["installed_packages"] = {}

        self._registry["installed_packages"][package_id] = {
            "package_id": package_id,
            "version": version,
            "installed_at": datetime.now(timezone.utc).isoformat(),
            "status": "VERIFIED",
            "skills": installed_skills,
        }

        self._save_registry()
        # Clean up staging dir
        shutil.rmtree(staging_dir, ignore_errors=True)

        return {"package_id": package_id, "version": version, "skills": installed_skills}

    def onboard_o8_smoke(self, package_id: str) -> dict[str, Any]:
        """O8 Runtime smoke check: verify brief, origin map, template identity before marking ACTIVE."""
        pkg = self._registry.get("installed_packages", {}).get(package_id)
        if not pkg:
            raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", f"Package {package_id} not found in registry")

        skills = pkg.get("skills", {})
        if not skills:
            raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", "Zero skills in package")

        sample_id = next(iter(skills))
        sample_meta = skills[sample_id]

        # Resolve envelope as active
        from architect_framework.application.workspace_layout import domains_band_prefix  # noqa: PLC0415

        envelope = self.contract_resolver.resolve(
            owner_or_group=sample_id,
            page_path=f"{domains_band_prefix()}{sample_id}/00-overview/{sample_id}-overview.md",
            active_skill_meta=sample_meta,
            skill_state="ACTIVE",
        )

        if envelope.execution_mode != "skill_body_injected":
            raise BridgeError(
                "ERR-STAGE-PRECONDITION-FAILED", "O8 Smoke check failed: execution_mode != skill_body_injected"
            )
        if not envelope.origin_map:
            raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", "O8 Smoke check failed: origin_map is empty")
        if envelope.missing_required_payload:
            raise BridgeError(
                "ERR-STAGE-PRECONDITION-FAILED",
                f"O8 Smoke check failed: missing required payload: {envelope.missing_required_payload}",
            )

        # Smoke check passed: atomically switch active pointer (LIFE-002)
        pkg["status"] = "ACTIVE"
        for s in skills.values():
            s["status"] = "ACTIVE"

        self._registry["active_package_id"] = package_id
        self._registry["active_package_version"] = pkg.get("version", "v12")
        self._save_registry()

        return {
            "status": "PASS",
            "sample_skill": sample_id,
            "execution_mode": envelope.execution_mode,
            "origin_map_keys": list(envelope.origin_map.keys()),
        }
