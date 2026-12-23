"""The workspace's durable run key: the one secret every process of a run derives its seals from (D-25).

This is the part of the old approval service that the v1 runtime still needs. Approval itself is a recorded answer (P02-12), so
the shipped entry points (CLI, MCP server, hooks) use this store and never load the passkey or attestation code.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.domain.identity import workspace_id_for
from architect_framework.application.kernel.trust_root import KeyPolicy, TrustRoot
from architect_framework.application.workspace_layout import layout_for


class RunKeyStore:
    def __init__(self, workspace_root: Path, policy: Mapping[str, Any] | None = None, key_dir: Path | None = None) -> None:
        self.workspace_root = workspace_root.resolve()
        self.layout = layout_for(self.workspace_root)
        self.keys = KeyPolicy.from_policy(policy)
        self._key_dir = key_dir

    @property
    def workspace_id(self) -> str:
        return workspace_id_for(self.workspace_root)

    @property
    def public_dir(self) -> Path:
        return self.layout.path("public_keys_dir")

    def trust_root(self) -> TrustRoot:
        key_dir = self._key_dir or self.keys.key_dir(self.workspace_id)
        return TrustRoot(key_dir, self.keys, workspace_root=self.workspace_root)

    def durable_run_key(self) -> bytes:
        """The run signing secret of this workspace, derived from its durable key (created on first use)."""
        root = self.trust_root()
        root.ensure()
        root.export_public(self.public_dir)
        return root.derived_secret(self.keys.run_key_context)


__all__ = ["RunKeyStore"]
