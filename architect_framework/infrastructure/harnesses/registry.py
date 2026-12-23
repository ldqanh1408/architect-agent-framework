"""Schema-validated registry for contracts/harnesses/*.yml.

Detection is descriptor-driven. Multiple matching hosts are surfaced as
ambiguous instead of silently selecting one by a hardcoded priority list.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository


class HarnessRegistry:
    def __init__(self, plugin_root: Path | str, workspace_root: Path | str | None = None) -> None:
        self.plugin_root = Path(plugin_root).resolve()
        self.contracts_dir = self.plugin_root / "contracts"
        self.workspace_root = Path(workspace_root).resolve() if workspace_root is not None else None
        self.repository = ContractRepository(self.plugin_root)
        self._loaded: dict[str, dict[str, Any]] | None = None

    @property
    def _descriptors(self) -> dict[str, dict[str, Any]]:
        """Descriptors are read and validated on first use, so importing the package stays cheap."""
        if self._loaded is None:
            loaded: dict[str, dict[str, Any]] = {}
            harness_dir = self.contracts_dir / "harnesses"
            for path in sorted(harness_dir.glob("*.yml")) + sorted(harness_dir.glob("*.yaml")):
                descriptor = self.repository.load_file(path.relative_to(self.contracts_dir).as_posix())
                harness_id = str(descriptor.get("id", ""))
                if not harness_id or harness_id in loaded:
                    raise SchemaError("ERR-INVALID-HARNESS", f"Duplicate or missing harness id in {path}")
                loaded[harness_id] = dict(descriptor)
            self._loaded = loaded
        return self._loaded

    def ids(self) -> list[str]:
        return sorted(self._descriptors)

    def get(self, harness_id: str) -> dict[str, Any]:
        try:
            return dict(self._descriptors[harness_id])
        except KeyError as exc:
            raise SchemaError("ERR-INVALID-HARNESS", f"Unknown harness {harness_id!r}") from exc

    def detect(self, environ: Mapping[str, str] | None = None, workspace_root: Path | str | None = None) -> str:
        harness_id, _source = self.detect_with_source(environ=environ, workspace_root=workspace_root)
        return harness_id

    def detect_with_source(
        self,
        environ: Mapping[str, str] | None = None,
        workspace_root: Path | str | None = None,
        explicit: str | None = None,
    ) -> tuple[str, str]:
        harness_id, source, _signals = self.detect_with_details(environ=environ, workspace_root=workspace_root, explicit=explicit)
        return harness_id, source

    def detect_with_details(
        self,
        environ: Mapping[str, str] | None = None,
        workspace_root: Path | str | None = None,
        explicit: str | None = None,
    ) -> tuple[str, str, list[str]]:
        """Return (harness_id, detection_source, matched_signals).

        An ``explicit`` harness id always wins (source ``explicit``). Otherwise detection_source is
        ``detected`` when a session signal declared by one descriptor (``detect_env_vars``, never an
        install location) or a config directory matched, or ``fallback`` when only a descriptor marked
        ``default_for_detection`` was available. Signals of two hosts at once are ambiguous: that is an
        error, never a pick.
        """
        if explicit:
            self.get(explicit)
            return explicit, "explicit", ["--harness"]
        env = os.environ if environ is None else environ
        workspace = Path(workspace_root).resolve() if workspace_root is not None else self.workspace_root
        env_signals: dict[str, list[str]] = {}
        for harness_id, desc in self._descriptors.items():
            matched = [var for var in desc.get("detect_env_vars", []) if env.get(var)]
            if matched:
                env_signals[harness_id] = matched
        if len(env_signals) == 1:
            harness_id = next(iter(env_signals))
            return harness_id, "detected", sorted(env_signals[harness_id])
        if len(env_signals) > 1:
            raise SchemaError("ERR-HARNESS-AMBIGUOUS", f"Multiple harness environment signatures detected: {sorted(env_signals)}")
        if workspace is not None:
            dir_matches = [
                harness_id for harness_id, desc in self._descriptors.items()
                if any((workspace / directory).exists() for directory in desc.get("config_dirs", []))
            ]
            if len(dir_matches) == 1:
                return dir_matches[0], "detected", [f"config_dir:{dir_matches[0]}"]
            if len(dir_matches) > 1:
                raise SchemaError("ERR-HARNESS-AMBIGUOUS", f"Multiple harness config directories detected: {sorted(dir_matches)}")
        defaults = [harness_id for harness_id, desc in self._descriptors.items()
                    if desc.get("default_for_detection") is True]
        if len(defaults) == 1:
            return defaults[0], "fallback", ["default_for_detection"]
        if len(defaults) > 1:
            raise SchemaError("ERR-HARNESS-AMBIGUOUS", f"Multiple default harness descriptors declared: {sorted(defaults)}")
        raise SchemaError("ERR-INVALID-HARNESS", "No matching harness descriptor and no default fallback contract")

    def summary(self, harness_id: str) -> dict[str, Any]:
        desc = self.get(harness_id)
        dispatch = desc.get("dispatch_strategy") or {}
        subagents = desc.get("subagents") or {}
        session_log = desc.get("session_log") or {}
        mp = subagents["max_parallel"] if "max_parallel" in subagents else dispatch.get("max_parallel", 1)
        return {
            "id": harness_id,
            "display_name": desc.get("display_name", harness_id),
            "provenance": desc.get("provenance", "unverified"),
            "dispatch": {
                "kind": dispatch.get("kind", "unknown"),
                "tool_name": dispatch.get("tool_name"),
                "conformance": dispatch.get("conformance", "experimental"),
                "call_shape": dispatch.get("call_shape"),
                "max_parallel": mp,
            },
            "mcp_install": desc.get("mcp_install", "manual"),
            "session_log_available": bool(session_log.get("home_glob_patterns")),
            "hook_events": dict(desc.get("hook_events") or {}),
        }

    def summaries(self) -> list[dict[str, Any]]:
        return [self.summary(harness_id) for harness_id in self.ids()]


__all__ = ["HarnessRegistry"]
