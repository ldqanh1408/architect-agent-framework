"""Durable job leases: persisted, heartbeated, expiring, revocable (task M4-01, CODE-02; budgets moved from pipeline-policy in P05-10).

One record per job id lives in the workspace lease file. A restarted process reads the same file, so a completion from a
revoked, expired, consumed or superseded lease is refused after a restart exactly as before it.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable, TypeGuard

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.runtime_defaults import LEASE_MAX_TOTAL_S as LEASE_MAX_TOTAL_S
from architect_framework.application.runtime_defaults import LEASE_TTL_S as LEASE_TTL_S
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, SecurityError

_RENEW = "Request a new lease by stepping the run again."
_VALID_STATUSES = frozenset({"active", "used", "revoked"})
_SHELL_PID_RE = re.compile(r"^(?:shell[-_]?pid|p?pid|process[-_]?id|proc[-_]?id|shell)[:=_\-#]?\d+$", re.IGNORECASE)


def is_finite_number(value: Any) -> TypeGuard[float]:
    """Return True when ``value`` is a finite int/float (excluding bool, NaN, and Inf)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_shell_pid_identity(agent_id: str) -> bool:
    return agent_id.isdigit() or bool(_SHELL_PID_RE.match(agent_id))


def validate_worker_identity(agent_id: Any, *, role_label: str = "worker") -> str:
    """Validate worker/reviewer identity per S12.1 #6 / S05.3: non-empty exact string, never a shell PID."""
    if not isinstance(agent_id, str) or "\x00" in agent_id or "\n" in agent_id or "\r" in agent_id:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid {role_label} agent_id: expected a non-empty string.")
    if not agent_id.strip() or agent_id != agent_id.strip():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Blank or untrimmed {role_label} agent_id is refused.")
    if _is_shell_pid_identity(agent_id):
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            f"Shell PID cannot serve as {role_label} identity: {agent_id!r}.",
        )
    return agent_id


def _validate_ticket_identity(ticket: Any, *, role_label: str) -> tuple[str, str, str, str]:
    job_id = getattr(ticket, "job_id", None)
    run_id = getattr(ticket, "run_id", None)
    signature = getattr(ticket, "signature", None)
    agent_id = getattr(ticket, "agent_id", None)
    for field, value in (("job_id", job_id), ("run_id", run_id), ("signature", signature)):
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Lease ticket is missing a valid {field}.")
    validate_worker_identity(agent_id, role_label=role_label)
    return job_id, run_id, agent_id, signature  # type: ignore[return-value]


def validate_lease_attempt(value: Any, *, label: str, job_id: str) -> int:
    """Validate that an attempt counter is a positive integer (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise LeaseError("ERR-LEASE-STALE", f"Invalid {label} attempt {value!r} for job {job_id}. {_RENEW}")
    return value


class LeaseStore:
    def __init__(
        self,
        workspace_root: Path | str,
        *,
        clock: Callable[[], float] = time.time,
        ttl_s: float | None = None,
        max_total_s: float | None = None,
    ) -> None:
        self.path = layout_for(workspace_root).path("lease_store")
        self.clock = clock
        self.ttl_s = float(setting("lease_ttl_s", ttl_s))
        if max_total_s is not None and (not is_finite_number(max_total_s) or not 0 < max_total_s <= LEASE_MAX_TOTAL_S):
            raise ValueError(f"max_total_s must be in (0, {LEASE_MAX_TOTAL_S}]")
        self.max_total_s = float(LEASE_MAX_TOTAL_S if max_total_s is None else max_total_s)

    def _load(self) -> dict[str, dict[str, Any]]:
        if self.path.is_symlink():
            raise corrupt_error(self.path, "lease_store", "lease store must not be a symlink")
        if self.path.exists() and not self.path.is_file():
            raise corrupt_error(self.path, "lease_store", "lease store path is not a file")
        data = read_state_json(self.path, "lease_store")
        if data is None:
            return {}
        if "leases" not in data or not isinstance(data["leases"], dict):
            raise corrupt_error(self.path, "lease_store", "leases is missing or not an object")
        leases: dict[str, dict[str, Any]] = {}
        for job_id, record in data["leases"].items():
            if not isinstance(job_id, str) or not job_id.strip() or "\x00" in job_id:
                raise corrupt_error(self.path, "lease_store", "invalid job_id key in leases")
            if not isinstance(record, dict):
                raise corrupt_error(self.path, "lease_store", f"lease entry for {job_id!r} is not an object")
            if record.get("status") not in _VALID_STATUSES:
                raise corrupt_error(self.path, "lease_store", f"invalid lease status for {job_id!r}")
            for field in ("signature", "run_id", "agent_id"):
                val = record.get(field)
                if not isinstance(val, str) or not val.strip() or "\x00" in val:
                    raise corrupt_error(self.path, "lease_store", f"missing or invalid {field} for {job_id!r}")
            if _is_shell_pid_identity(record["agent_id"]):
                raise corrupt_error(self.path, "lease_store", f"invalid PID-like agent_id for {job_id!r}")
            if not is_finite_number(record.get("issued_at")) or not is_finite_number(record.get("expires_at")):
                raise corrupt_error(self.path, "lease_store", f"invalid lease timestamps for {job_id!r}")
            if "heartbeat_at" in record and not is_finite_number(record["heartbeat_at"]):
                raise corrupt_error(self.path, "lease_store", f"invalid heartbeat_at for {job_id!r}")
            if "attempt" in record:
                att = record["attempt"]
                if isinstance(att, bool) or not isinstance(att, int) or att < 1:
                    raise corrupt_error(self.path, "lease_store", f"invalid attempt for {job_id!r}")
            leases[job_id] = record
        return leases

    def _save(self, leases: dict[str, dict[str, Any]]) -> None:
        document = {"schema_version": "aaf-lease-store/v1", "leases": leases}
        atomic_write(self.path, json.dumps(document, indent=2, sort_keys=True, allow_nan=False))

    def current_attempt(self, job_id: str) -> int:
        """Return the latest recorded attempt for ``job_id`` (0 when never issued)."""
        leases = self._load()
        prev = leases.get(job_id)
        if prev is None:
            return 0
        att = prev.get("attempt")
        return att if isinstance(att, int) and not isinstance(att, bool) and att >= 1 else 1

    def record_issue(self, ticket: Any) -> None:
        """Record the newest lease of a job; an earlier lease of the same job becomes stale."""
        job_id, run_id, agent_id, signature = _validate_ticket_identity(ticket, role_label="worker")
        issued_at = getattr(ticket, "issued_at", None)
        expires_at = getattr(ticket, "expires_at", None)
        if not is_finite_number(issued_at) or not is_finite_number(expires_at):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease timestamps must be finite numbers.")
        leases = self._load()
        prev = leases.get(job_id)
        prev_attempt = (
            prev["attempt"]
            if isinstance(prev, dict) and isinstance(prev.get("attempt"), int) and not isinstance(prev.get("attempt"), bool)
            else (1 if prev is not None else 0)
        )
        raw_attempt = getattr(ticket, "attempt", None)
        if raw_attempt is None:
            attempt = prev_attempt + 1
        else:
            attempt = validate_lease_attempt(raw_attempt, label="lease", job_id=job_id)
            if prev_attempt and attempt <= prev_attempt:
                raise LeaseError(
                    "ERR-LEASE-STALE",
                    f"Cannot record stale attempt {attempt} for job {job_id}; current attempt is {prev_attempt}. {_RENEW}",
                )
        leases[job_id] = {
            "signature": signature,
            "run_id": run_id,
            "agent_id": agent_id,
            "attempt": attempt,
            "issued_at": float(issued_at),
            "expires_at": float(expires_at),
            "heartbeat_at": float(issued_at),
            "status": "active",
        }
        self._save(leases)

    def _record(
        self, leases: dict[str, dict[str, Any]], ticket: Any, *, claimed_attempt: int | None = None
    ) -> dict[str, Any]:
        if ticket is None:
            raise LeaseError("ERR-LEASE-REQUIRED", f"A valid lease ticket is required. {_RENEW}")
        job_id, run_id, agent_id, signature = _validate_ticket_identity(ticket, role_label="ticket")
        record = leases.get(job_id)
        if record is None:
            raise LeaseError("ERR-LEASE-STALE", f"The runtime holds no lease for job {job_id}. {_RENEW}")
        if record["run_id"] != run_id:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Run ID mismatch for job {job_id}: lease belongs to {record['run_id']}, ticket claimed {run_id}.",
            )
        if record["agent_id"] != agent_id:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Agent identity mismatch for job {job_id}: lease issued to {record['agent_id']}, ticket claimed {agent_id}.",
            )
        ticket_attempt = getattr(ticket, "attempt", None)
        parsed_ticket_attempt = (
            validate_lease_attempt(ticket_attempt, label="ticket", job_id=job_id) if ticket_attempt is not None else None
        )
        if claimed_attempt is not None:
            parsed_claimed = validate_lease_attempt(claimed_attempt, label="claimed", job_id=job_id)
            if parsed_ticket_attempt is not None and parsed_claimed != parsed_ticket_attempt:
                raise LeaseError("ERR-LEASE-STALE", f"Claimed attempt {parsed_claimed} mismatches ticket attempt. {_RENEW}")
            if "attempt" in record and parsed_claimed != record["attempt"]:
                raise LeaseError(
                    "ERR-LEASE-STALE",
                    f"Lease for job {job_id} is from stale attempt {parsed_claimed}; current attempt is {record['attempt']}. {_RENEW}",
                )
        if parsed_ticket_attempt is not None and "attempt" in record and parsed_ticket_attempt != record["attempt"]:
            raise LeaseError(
                "ERR-LEASE-STALE",
                f"Lease for job {job_id} is from stale attempt {parsed_ticket_attempt}; current attempt is {record['attempt']}. {_RENEW}",
            )
        if record["signature"] != signature:
            raise LeaseError(
                "ERR-LEASE-STALE",
                f"Lease for job {job_id} was superseded by a newer dispatch; this worker is stale. {_RENEW}",
            )
        if record["status"] == "revoked":
            raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {job_id} has been revoked. {_RENEW}")
        if record["status"] == "used":
            raise LeaseError(
                "ERR-LEASE-REPLAY", f"Lease for job {job_id} was already consumed; replay rejected. {_RENEW}"
            )
        now = self.clock()
        hard_cap = float(record["issued_at"]) + self.max_total_s
        if now > float(record["expires_at"]) or now > hard_cap:
            expired_at = min(float(record["expires_at"]), hard_cap)
            raise LeaseError(
                "ERR-LEASE-EXPIRED", f"Lease for job {job_id} expired at {expired_at}. {_RENEW}"
            )
        return record

    def consume(self, ticket: Any, *, claimed_attempt: int | None = None) -> None:
        """A lease verifies exactly once (KRN-006): refuse a stale, revoked or expired one, then mark it used."""
        leases = self._load()
        self._record(leases, ticket, claimed_attempt=claimed_attempt)["status"] = "used"
        self._save(leases)

    def heartbeat(self, ticket: Any) -> float:
        """Extend the lease by one lifetime from now, never past the total cap; returns the new expiry."""
        leases = self._load()
        record = self._record(leases, ticket)
        now = self.clock()
        cap = record["issued_at"] + self.max_total_s
        record["expires_at"] = min(max(record["expires_at"], min(now + self.ttl_s, cap)), cap)
        record["heartbeat_at"] = now
        self._save(leases)
        return float(record["expires_at"])

    def revoke(self, job_id: str) -> None:
        leases = self._load()
        if job_id in leases and leases[job_id]["status"] == "active":
            leases[job_id]["status"] = "revoked"
            self._save(leases)

    def revoke_all(self) -> int:
        leases = self._load()
        active = [record for record in leases.values() if record["status"] == "active"]
        for record in active:
            record["status"] = "revoked"
        if active:
            self._save(leases)
        return len(active)

    def active_count(self) -> int:
        return sum(1 for record in self._load().values() if record["status"] == "active")


__all__ = ["LeaseStore", "is_finite_number", "validate_lease_attempt", "validate_worker_identity"]


__all__ = ["LeaseStore"]
