"""Subagent capability token and lease manager (KRN-005, E2E-10, E2E-13, E2E-22)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Callable

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_store import (
    LEASE_MAX_TOTAL_S,
    LEASE_TTL_S,
    LeaseStore,
    is_finite_number,
    validate_lease_attempt,
    validate_worker_identity,
)
from architect_framework.application.runtime_defaults import setting
from architect_framework.domain.errors import LeaseError, SecurityError, TamperError


def _validate_non_empty_id(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or "\x00" in value or not value.strip() or value != value.strip():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid {field}: expected a non-empty exact string.")
    return value


def _validate_scopes(write_scopes: Any) -> list[str]:
    if not isinstance(write_scopes, (list, tuple)) or not all(isinstance(s, str) for s in write_scopes):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease write_scopes must be a sequence of strings.")
    return list(write_scopes)


def _collect_authors(author_agent_id: str | None, author_agent_ids: str | Iterable[str] | None) -> list[str]:
    authors: list[str] = []
    if author_agent_id is not None:
        authors.append(validate_worker_identity(author_agent_id, role_label="author"))
    if author_agent_ids is not None:
        items = [author_agent_ids] if isinstance(author_agent_ids, str) else author_agent_ids
        for item in items:
            authors.append(validate_worker_identity(item, role_label="author"))
    return authors


def assert_independent_reviewer(reviewer_agent_id: str, author_agent_ids: str | Iterable[str]) -> str:
    """Enforce reviewer != author separation per S12.1 #6 / S05.5; raises ERR-RUBBER-STAMP-DETECTED on match."""
    reviewer = validate_worker_identity(reviewer_agent_id, role_label="reviewer")
    authors = _collect_authors(None, author_agent_ids)
    reviewer_cf = reviewer.casefold()
    for author in authors:
        if reviewer_cf == author.casefold():
            raise SecurityError(
                "ERR-RUBBER-STAMP-DETECTED",
                f"Reviewer {reviewer!r} cannot be the same agent as author {author!r}.",
            )
    return reviewer


@dataclass(frozen=True)
class LeaseTicket:
    run_id: str
    job_id: str
    agent_id: str
    charter_hash: str
    write_scopes: list[str]
    issued_at: float
    expires_at: float
    signature: str = ""
    attempt: int | None = None

    def payload_bytes(self) -> bytes:
        scopes = _validate_scopes(self.write_scopes)
        if not is_finite_number(self.issued_at) or not is_finite_number(self.expires_at):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease timestamps must be finite numbers.")
        d = {
            "run_id": self.run_id,
            "job_id": self.job_id,
            "agent_id": self.agent_id,
            "charter_hash": self.charter_hash,
            "write_scopes": sorted(scopes),
            "issued_at": round(float(self.issued_at), 2),
            "expires_at": round(float(self.expires_at), 2),
        }
        return json.dumps(d, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


class LeaseManager:
    """Issues and validates cryptographically signed subagent job leases.

    With a ``LeaseStore`` the lease state (issued, revoked, consumed, heartbeat, expiry) is persisted in the workspace and
    survives a restart; without one it is process-local.
    """

    def __init__(
        self,
        key_provider: KeyProvider | None = None,
        *,
        store: LeaseStore | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.key_provider = key_provider or KeyProvider.get_run_key()
        self.store = store
        self.clock = clock
        self.ttl_s = self.store.ttl_s if self.store else float(setting("lease_ttl_s"))
        self.max_total_s = self.store.max_total_s if self.store else float(LEASE_MAX_TOTAL_S)
        self._revoked: set[str] = set()
        self._issued: set[str] = set()
        self._used: set[str] = set()  # KRN-006: single-use — a consumed ticket signature cannot replay
        self._latest_signatures: dict[str, str] = {}
        self._attempts: dict[str, int] = {}
        self._used_attempts: set[tuple[str, int]] = set()

    def mint_lease(
        self,
        run_id: str,
        job_id: str,
        agent_id: str,
        charter_hash: str,
        write_scopes: list[str],
        duration_seconds: float | None = None,
        *,
        attempt: int | None = None,
        author_agent_id: str | None = None,
        author_agent_ids: Iterable[str] | None = None,
    ) -> LeaseTicket:
        _validate_non_empty_id(run_id, field="run_id")
        _validate_non_empty_id(job_id, field="job_id")
        validate_worker_identity(agent_id, role_label="worker")
        if author_agent_id is not None or author_agent_ids is not None:
            assert_independent_reviewer(agent_id, _collect_authors(author_agent_id, author_agent_ids))
        if not isinstance(charter_hash, str) or "\x00" in charter_hash:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Invalid charter_hash: expected string.")
        scopes_list = _validate_scopes(write_scopes)
        now = self.clock()
        if not is_finite_number(now):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease clock returned a non-finite timestamp.")
        if duration_seconds is None:
            duration_seconds = self.ttl_s
        elif not is_finite_number(duration_seconds):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease duration_seconds must be a finite number.")
        prev_attempt = self.store.current_attempt(job_id) if self.store else self._attempts.get(job_id, 0)
        if attempt is None:
            resolved_attempt = prev_attempt + 1
        else:
            resolved_attempt = validate_lease_attempt(attempt, label="lease", job_id=job_id)
            if prev_attempt and resolved_attempt <= prev_attempt:
                raise LeaseError(
                    "ERR-LEASE-STALE",
                    f"Cannot mint stale attempt {resolved_attempt} for job {job_id}; current attempt is {prev_attempt}.",
                )
        expires = float(now) + float(duration_seconds)
        unsigned = LeaseTicket(
            run_id=run_id,
            job_id=job_id,
            agent_id=agent_id,
            charter_hash=charter_hash,
            write_scopes=scopes_list,
            issued_at=float(now),
            expires_at=expires,
            attempt=resolved_attempt,
        )
        sig = self.key_provider.sign(unsigned.payload_bytes())
        self._issued.add(job_id)
        self._revoked.discard(job_id)
        self._latest_signatures[job_id] = sig
        self._attempts[job_id] = resolved_attempt
        ticket = LeaseTicket(
            run_id=run_id,
            job_id=job_id,
            agent_id=agent_id,
            charter_hash=charter_hash,
            write_scopes=scopes_list,
            issued_at=float(now),
            expires_at=expires,
            signature=sig,
            attempt=resolved_attempt,
        )
        if self.store:
            self.store.record_issue(ticket)
        return ticket

    def _validate_ticket(self, ticket: Any, *, missing_msg: str) -> LeaseTicket:
        if ticket is None:
            raise LeaseError("ERR-LEASE-REQUIRED", missing_msg)
        if not isinstance(ticket, LeaseTicket):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Malformed lease token: expected LeaseTicket.")
        _validate_non_empty_id(ticket.run_id, field="ticket.run_id")
        _validate_non_empty_id(ticket.job_id, field="ticket.job_id")
        validate_worker_identity(ticket.agent_id, role_label="ticket")
        _validate_non_empty_id(ticket.signature, field="ticket.signature")
        if not isinstance(ticket.charter_hash, str) or "\x00" in ticket.charter_hash:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Malformed lease charter_hash.")
        _validate_scopes(ticket.write_scopes)
        if not is_finite_number(ticket.issued_at) or not is_finite_number(ticket.expires_at):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease timestamps must be finite numbers.")
        if ticket.attempt is not None:
            validate_lease_attempt(ticket.attempt, label="ticket", job_id=ticket.job_id)
        return ticket

    def heartbeat(self, ticket: LeaseTicket | None, *, claimed_agent_id: str | None = None) -> float:
        """A live worker extends its lease by one lifetime (never past the cap); returns the new expiry."""
        checked = self._validate_ticket(ticket, missing_msg="A valid lease ticket is required for heartbeat.")
        if claimed_agent_id is not None:
            validate_worker_identity(claimed_agent_id, role_label="claimed")
            if checked.agent_id != claimed_agent_id:
                raise SecurityError(
                    "ERR-UNAUTHORIZED-WRITE",
                    f"Agent identity mismatch on heartbeat: ticket issued to {checked.agent_id}, claimed by {claimed_agent_id}.",
                )
        if self.store is None:
            raise LeaseError("ERR-LEASE-STALE", "Heartbeats need a durable lease store.")
        self._verify_signature(checked)
        return self.store.heartbeat(checked)

    def _verify_signature(self, ticket: LeaseTicket) -> None:
        try:
            self.key_provider.verify(ticket.payload_bytes(), ticket.signature)
        except (TamperError, TypeError, ValueError) as e:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Forged or tampered lease signature: {e}") from e

    def verify_lease(
        self,
        ticket: LeaseTicket | None,
        claimed_agent_id: str,
        claimed_job_id: str,
        claimed_charter_hash: str | None = None,
        *,
        claimed_run_id: str | None = None,
        claimed_attempt: int | None = None,
        author_agent_id: str | None = None,
        author_agent_ids: Iterable[str] | None = None,
    ) -> None:
        checked = self._validate_ticket(ticket, missing_msg=f"A valid lease is required for job {claimed_job_id}.")
        validate_worker_identity(claimed_agent_id, role_label="claimed")
        _validate_non_empty_id(claimed_job_id, field="claimed_job_id")
        if claimed_run_id is not None:
            _validate_non_empty_id(claimed_run_id, field="claimed_run_id")

        if not self.store and checked.job_id in self._revoked:
            raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {checked.job_id} has been revoked.")

        now = self.clock()
        if not self.store and (now > float(checked.expires_at) or now > float(checked.issued_at) + self.max_total_s):
            expired_at = min(float(checked.expires_at), float(checked.issued_at) + self.max_total_s)
            raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {checked.job_id} expired at {expired_at}.")

        if checked.agent_id != claimed_agent_id:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Agent identity mismatch: ticket issued to {checked.agent_id}, claimed by {claimed_agent_id}.",
            )

        if author_agent_id is not None or author_agent_ids is not None:
            assert_independent_reviewer(claimed_agent_id, _collect_authors(author_agent_id, author_agent_ids))

        if checked.job_id != claimed_job_id:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Job ID mismatch: ticket issued for {checked.job_id}, claimed for {claimed_job_id}.",
            )

        if claimed_run_id is not None and checked.run_id != claimed_run_id:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Run ID mismatch: ticket issued for {checked.run_id}, claimed for {claimed_run_id}.",
            )

        if claimed_charter_hash is not None and checked.charter_hash != claimed_charter_hash:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Charter hash mismatch between job and lease.")

        # Verify cryptographic signature
        self._verify_signature(checked)

        # A durable store judges revocation, expiry (with heartbeats), supersession and replay across restarts.
        if self.store:
            self.store.consume(checked, claimed_attempt=claimed_attempt)
            return

        # KRN-006: single-use lease — unissued, superseded, stale-attempt, or replayed tickets fail closed.
        if checked.job_id not in self._issued:
            raise LeaseError("ERR-LEASE-STALE", f"The runtime holds no lease for job {checked.job_id}.")
        latest_sig = self._latest_signatures.get(checked.job_id)
        latest_attempt = self._attempts.get(checked.job_id)
        if claimed_attempt is not None:
            parsed_claimed = validate_lease_attempt(claimed_attempt, label="claimed", job_id=checked.job_id)
            if checked.attempt is not None and parsed_claimed != checked.attempt:
                raise LeaseError("ERR-LEASE-STALE", f"Claimed attempt {parsed_claimed} mismatches ticket attempt.")
            if latest_attempt is not None and parsed_claimed != latest_attempt:
                raise LeaseError(
                    "ERR-LEASE-STALE",
                    f"Lease for job {checked.job_id} is from stale attempt {parsed_claimed}; current attempt is {latest_attempt}.",
                )
        if checked.attempt is not None and latest_attempt is not None and checked.attempt != latest_attempt:
            raise LeaseError(
                "ERR-LEASE-STALE",
                f"Lease for job {checked.job_id} is from stale attempt {checked.attempt}; current attempt is {latest_attempt}.",
            )
        if latest_sig is not None and latest_sig != checked.signature:
            raise LeaseError(
                "ERR-LEASE-STALE",
                f"Lease for job {checked.job_id} was superseded by a newer dispatch; this worker is stale.",
            )
        if checked.signature in self._used or (
            checked.attempt is not None and (checked.job_id, checked.attempt) in self._used_attempts
        ):
            raise LeaseError("ERR-LEASE-REPLAY", f"Lease for job {checked.job_id} was already consumed; replay rejected.")
        self._used.add(checked.signature)
        if checked.attempt is not None:
            self._used_attempts.add((checked.job_id, checked.attempt))

    def revoke(self, job_id: str) -> None:
        self._revoked.add(job_id)
        if self.store:
            self.store.revoke(job_id)

    def revoke_all(self) -> int:
        """KRN-015: revoke every issued lease (used on run stop). Returns count revoked."""
        if self.store:
            self._revoked |= self._issued
            return self.store.revoke_all()
        count = 0
        for job_id in self._issued - self._revoked:
            self._revoked.add(job_id)
            count += 1
        return count

    def active_lease_count(self) -> int:
        if self.store:
            return self.store.active_count()
        return len(self._issued - self._revoked)


__all__ = ["LEASE_MAX_TOTAL_S", "LEASE_TTL_S", "LeaseManager", "LeaseTicket", "assert_independent_reviewer"]
