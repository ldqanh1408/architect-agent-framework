"""Pointer prompt builder/validator (SPEC_05 S05.4) and job-file context resolution (SPEC_10 S10.8)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.kernel.context_broker import SkillContextBroker, _is_plugin_agent
from architect_framework.application.stages.prompt_isolation import update_isolated_instructions
from architect_framework.domain.errors import LeaseError, SchemaError, SecurityError

MAX_SUBAGENT_PROMPT_CHARS: int = 520
POINTER_PROMPT_INSTRUCTION: str = (
    "read the job file, read the files it points to, write only the target paths, "
    "then call `architect_job_complete` with job_id, agent_id, lease_token, pages"
)


def safe_job_name(job_id: str) -> str:
    """Return the sanitized on-disk stem for ``job_id`` (SPEC_05 S05.2); fail closed on unsafe ids."""
    if not isinstance(job_id, str) or not job_id or "\x00" in job_id:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe job_id: {job_id!r}")
    safe = job_id.replace(":", "_").replace("/", "_").replace("\\", "_")
    if ".." in safe or not safe:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe job_id: {job_id!r}")
    return safe


def extract_lease_token(lease: Any) -> str:
    """Return the compact lease token identifier from a lease mapping, ticket, or string."""
    if lease is None:
        return ""
    if isinstance(lease, str):
        return lease.strip()
    if isinstance(lease, Mapping):
        return str(lease.get("token_id") or lease.get("signature") or "").strip()
    return str(getattr(lease, "token_id", None) or getattr(lease, "signature", None) or "").strip()


def validate_pointer_prompt(
    prompt: str,
    *,
    max_chars: int = MAX_SUBAGENT_PROMPT_CHARS,
    source_texts: Sequence[str] = (),
) -> str:
    """Enforce S05.4 ``max_subagent_prompt_chars`` (520) and zero source text in ``subagent_prompt``."""
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise SchemaError("ERR-LIMIT-EXCEEDED", f"max_subagent_prompt_chars must be positive, got {max_chars!r}")
    if not isinstance(prompt, str) or not prompt.strip():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "subagent_prompt must be a non-empty string")
    if len(prompt) > max_chars:
        raise SchemaError(
            "ERR-LIMIT-EXCEEDED",
            f"subagent_prompt is {len(prompt)} chars, exceeding max_subagent_prompt_chars ({max_chars})",
        )
    min_snippet = 6
    structural = ("job_id:", "lease_token:", "job_file:")
    for raw in source_texts:
        if not isinstance(raw, str):
            continue
        for snippet in (raw.strip(), *(line.strip() for line in raw.splitlines())):
            if (
                len(snippet) >= min_snippet
                and snippet not in POINTER_PROMPT_INSTRUCTION
                and snippet not in structural
                and snippet in prompt
            ):
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    "subagent_prompt must not contain source text; put sources in the job file",
                )
    return prompt


def _normalize_job_file_path(job_file_path: Path | str) -> str:
    if isinstance(job_file_path, Path):
        raw = str(job_file_path).strip()
        if not raw or raw == ".":
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "job_file_path must be a non-empty path")
        return job_file_path.as_posix().strip()
    if isinstance(job_file_path, str):
        cleaned = job_file_path.strip().replace("\\", "/")
        if not cleaned or cleaned == ".":
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "job_file_path must be a non-empty path")
        return cleaned
    raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"job_file_path must be a path or string, got {job_file_path!r}")


def build_pointer_prompt(
    job_id: str,
    lease_token: Any,
    job_file_path: Path | str,
    *,
    max_chars: int = MAX_SUBAGENT_PROMPT_CHARS,
    source_texts: Sequence[str] = (),
    extra_note: str = "",
) -> str:
    """Build and validate the S05.4 pointer brief (job id, lease token, job file path, instruction)."""
    if not isinstance(job_id, str) or not job_id.strip():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "job_id must be a non-empty string for pointer prompt")
    job_file = _normalize_job_file_path(job_file_path)
    token = extract_lease_token(lease_token)
    if not token:
        raise LeaseError("ERR-LEASE-REQUIRED", f"A non-empty lease token is required for job {job_id!r}.")
    parts = [
        f"job_id: {job_id}",
        f"lease_token: {token}",
        f"job_file: {job_file}",
        POINTER_PROMPT_INSTRUCTION,
    ]
    if extra_note:
        parts.append(extra_note)
    prompt = "; ".join(parts) + "."
    return validate_pointer_prompt(prompt, max_chars=max_chars, source_texts=source_texts)


def pointer_prompt_for_job(
    layout: Any,
    job_id: str,
    lease_token: Any,
    *,
    safe_name: str | None = None,
    max_chars: int = MAX_SUBAGENT_PROMPT_CHARS,
    source_texts: Sequence[str] = (),
) -> str:
    """Build the S05.4 pointer brief pointing at the workspace's layout ``job_file``."""
    if not isinstance(job_id, str) or not job_id.strip():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "job_id must be a non-empty string for pointer prompt")
    if safe_name is not None and (not isinstance(safe_name, str) or not safe_name.strip()):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "safe_name must be a non-empty string when provided")
    if not extract_lease_token(lease_token):
        raise LeaseError("ERR-LEASE-REQUIRED", f"A non-empty lease token is required for job {job_id!r}.")
    job_file = layout.rel("job_file", name=safe_name or safe_job_name(job_id))
    return build_pointer_prompt(
        job_id,
        lease_token,
        job_file,
        max_chars=max_chars,
        source_texts=source_texts,
    )


def resolve_job_context(
    workspace_root: Path | str,
    job: Mapping[str, Any],
    *,
    run_id: str | None = None,
    owner_skill: str = "",
    target_paths: Sequence[str] = (),
) -> dict[str, Any]:
    """Resolve the S10.8 job-file ``context`` block for ``job`` without failing on missing bundled files."""
    existing = job.get("context")
    if isinstance(existing, Mapping):
        return {
            "leaf_key": str(existing.get("leaf_key") or ""),
            "root": str(existing.get("root") or ""),
            "always_load": list(existing.get("always_load") or []),
            "references_index": list(existing.get("references_index") or []),
            "never_load_as_authority": list(existing.get("never_load_as_authority") or []),
            "package_status": str(existing.get("package_status") or "absent"),
            "missing_context": list(existing.get("missing_context") or []),
        }
    raw_node = job.get("node") if isinstance(job.get("node"), Mapping) else None
    resolved_owner = str(
        job.get("owner_skill") or owner_skill or job.get("target_agent") or job.get("agent_id") or ""
    ).strip()
    has_leaf_dir = job.get("leaf_dir") is not None
    if raw_node is not None:
        node = dict(raw_node)
        if not str(node.get("owner_skill") or "").strip() and resolved_owner:
            node["owner_skill"] = resolved_owner
    elif has_leaf_dir or (resolved_owner and not _is_plugin_agent(resolved_owner)):
        node = {
            "path": str(target_paths[0]) if target_paths else "",
            "owner_skill": resolved_owner,
            "kind": str(job.get("leaf_kind") or ""),
        }
    else:
        return {
            "leaf_key": "",
            "root": "",
            "always_load": [],
            "references_index": [],
            "never_load_as_authority": [],
            "package_status": "absent",
            "missing_context": [],
        }
    return SkillContextBroker().resolve_leaf_context(
        node=node,
        workspace_root=workspace_root,
        frame_catalog=job.get("frame_catalog"),
        run_id=run_id,
        environ=job.get("environ"),
        home=job.get("home"),
        leaf_dir=job.get("leaf_dir"),
        origin_root=job.get("origin_root"),
        derived=job.get("derived"),
    )


def render_task_envelope_instructions(env_path: Path, prompt: str) -> str | None:
    """Read-only render of non-empty host dispatch instructions into ``task_envelope.json`` (S02.1, S05.4)."""
    if not isinstance(prompt, str) or not prompt.strip() or not env_path.is_file():
        return None
    try:
        env = json.loads(env_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Task envelope {env_path.name} is unreadable: {exc}") from exc
    if not isinstance(env, dict):
        return None
    update_isolated_instructions(env, prompt)
    env["instructions"] = prompt
    return json.dumps(env, indent=2)


__all__ = [
    "MAX_SUBAGENT_PROMPT_CHARS",
    "POINTER_PROMPT_INSTRUCTION",
    "build_pointer_prompt",
    "extract_lease_token",
    "pointer_prompt_for_job",
    "render_task_envelope_instructions",
    "resolve_job_context",
    "safe_job_name",
    "validate_pointer_prompt",
]
