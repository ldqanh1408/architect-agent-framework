"""Test helper: mint REAL signed leases for `architect_job_complete` call sites.

C04 invariant (CRITIC-approved, task-5): any file-mutating completion must present a
verified, unexpired, single-use lease issued by the server's own LeaseManager (so the
signature keys match). These helpers exist so existing tests keep their original intent
while exercising the new security invariant instead of the old unleased path.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Mapping

DEFAULT_WRITE_SCOPES = ["architecture/**", ".aaf/**"]


def mint_lease_token(
    server: Any,
    *,
    job_id: str,
    agent_id: str = "worker",
    scopes: list[str] | None = None,
    run_id: str = "run-latest",
    charter_hash: str = "sha256-test-charter",
    duration_seconds: float = 120.0,
) -> dict[str, Any]:
    """Mint a real lease on the server's LeaseManager and return its mapping form."""
    ticket = server.lease_manager.mint_lease(
        run_id=run_id,
        job_id=job_id,
        agent_id=agent_id,
        charter_hash=charter_hash,
        write_scopes=list(DEFAULT_WRITE_SCOPES if scopes is None else scopes),
        duration_seconds=duration_seconds,
    )
    return asdict(ticket)


def complete_with_lease(
    server: Any,
    *,
    job_id: str,
    agent_id: str = "worker",
    pages: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None,
    idempotency_key: str | None = None,
    scopes: list[str] | None = None,
    lease_token: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Complete a job with a freshly minted real lease (or a caller-supplied token)."""
    token = lease_token or mint_lease_token(
        server, job_id=job_id, agent_id=agent_id, scopes=scopes
    )
    return server.architect_job_complete(
        job_id=job_id,
        agent_id=agent_id,
        pages=dict(pages or {}),
        payload=dict(payload or {}),
        lease_token=token,
        idempotency_key=idempotency_key,
    )
