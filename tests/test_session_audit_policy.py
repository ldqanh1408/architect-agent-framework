"""Tests for P05-09: session-audit-policy constants in session_audit.py and tamper rejection."""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.kernel import session_audit
from architect_framework.application.kernel.session_audit import SessionLogAuditor
from architect_framework.infrastructure.contracts.repository import ContractRepository

REPO_ROOT = Path(__file__).resolve().parent.parent
_TEST_KEY = b"p05-09-host-session-audit-test-key"


def _sign_event(event: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in event.items() if k != "host_signature"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(_TEST_KEY, canonical, hashlib.sha256).hexdigest()


def _verify_event(event: Mapping[str, Any]) -> bool:
    sig = event.get("host_signature")
    if not isinstance(sig, str) or not sig:
        return False
    return hmac.compare_digest(sig, _sign_event(event))


def _make_signed_event(**overrides: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "event": "ask_user",
        "question_id": "q-1",
        "actor": "human-operator",
        "timestamp": "2026-11-24T07:00:00+00:00",
        "command": "approve plan",
        "exit_code": 0,
        "session_id": "sess-p05-09",
    }
    event.update(overrides)
    event["host_signature"] = _sign_event(event)
    return event


class TestSessionAuditPolicy(unittest.TestCase):
    def _setup_dirs(self, tmp: str) -> tuple[Path, Path, Path]:
        root = Path(tmp)
        contracts_dir = root / "contracts"
        harnesses_dir = contracts_dir / "harnesses"
        harnesses_dir.mkdir(parents=True)
        shutil.copy2(REPO_ROOT / "contracts" / "harnesses" / "dsh.yml", harnesses_dir / "dsh.yml")
        home_dir = root / "home"
        log_dir = home_dir / ".dsh" / "sessions" / "lead" / "run-1"
        log_dir.mkdir(parents=True)
        return contracts_dir, home_dir, log_dir / "session.v4.jsonl"

    def test_session_audit_constants_and_contract_absent(self) -> None:
        self.assertFalse((REPO_ROOT / "contracts" / "session-audit-policy.yml").exists())
        self.assertNotIn("session-audit-policy", ContractRepository(REPO_ROOT).ids())

        self.assertEqual(session_audit.SESSION_LOG_ATTESTATION_CEILING, "L2")
        self.assertEqual(
            tuple(session_audit.REQUIRED_AUDIT_FIELDS),
            ("actor", "timestamp", "command", "exit_code", "session_id"),
        )
        self.assertEqual(
            set(session_audit.FORBIDDEN_EVENTS),
            {"unauthorized_write", "secret_leak", "out_of_scope_read"},
        )
        for dead_const in ("INTEGRITY_HASH_ALGORITHM", "SIGNATURE_MODE", "MIN_EVIDENCE_RETENTION_DAYS"):
            self.assertFalse(hasattr(session_audit, dead_const), f"Dead constant {dead_const} must be removed")
            self.assertNotIn(dead_const, session_audit.__all__)

        with tempfile.TemporaryDirectory() as tmp:
            contracts_dir, home_dir, _ = self._setup_dirs(tmp)
            auditor = SessionLogAuditor(contracts_dir, home=home_dir)
            self.assertEqual(auditor.attestation_ceiling, "L2")
            self.assertEqual(
                auditor.required_fields,
                ["actor", "timestamp", "command", "exit_code", "session_id"],
            )
            self.assertEqual(
                auditor.forbidden_events,
                {"unauthorized_write", "secret_leak", "out_of_scope_read"},
            )
            for dead_attr in ("integrity_hash_algorithm", "signature_mode", "min_evidence_retention_days"):
                self.assertFalse(hasattr(auditor, dead_attr), f"Dead attribute {dead_attr} must be removed")

    def test_tampered_and_forbidden_session_evidence_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            contracts_dir, home_dir, log_file = self._setup_dirs(tmp)
            auditor = SessionLogAuditor(contracts_dir, home=home_dir, signature_verifier=_verify_event)

            # Valid signed event attests
            valid = _make_signed_event()
            log_file.write_text(json.dumps(valid) + "\n", encoding="utf-8")
            self.assertTrue(auditor.has_valid_session_log(harness="dsh"))
            att = auditor.attest("q-1", "yes", harness="dsh")
            self.assertTrue(att["human_attested"])
            self.assertEqual(att["source"], "verified_host_session_log")

            # Tampered command with original signature is rejected
            tampered = dict(valid)
            tampered["command"] = "bypass gate"
            log_file.write_text(json.dumps(tampered) + "\n", encoding="utf-8")
            self.assertFalse(auditor.has_valid_session_log(harness="dsh"))
            self.assertFalse(auditor.attest("q-1", "yes", harness="dsh")["human_attested"])

            # Forged signature is rejected
            forged = dict(valid)
            forged["host_signature"] = "0" * 64
            log_file.write_text(json.dumps(forged) + "\n", encoding="utf-8")
            self.assertFalse(auditor.has_valid_session_log(harness="dsh"))
            self.assertFalse(auditor.attest("q-1", "yes", harness="dsh")["human_attested"])

            # Forbidden events are rejected even with a valid host signature
            for forbidden in ("unauthorized_write", "secret_leak", "out_of_scope_read"):
                bad_event = _make_signed_event(event=forbidden)
                log_file.write_text(json.dumps(bad_event) + "\n", encoding="utf-8")
                self.assertFalse(
                    auditor.has_valid_session_log(harness="dsh"),
                    f"Forbidden event {forbidden!r} must be rejected",
                )
                self.assertFalse(
                    auditor.attest("q-1", "yes", harness="dsh")["human_attested"],
                    f"Forbidden event {forbidden!r} must not attest",
                )

            # Without a host signature verifier, even a signed disk record is rejected
            log_file.write_text(json.dumps(valid) + "\n", encoding="utf-8")
            untrusted = SessionLogAuditor(contracts_dir, home=home_dir)
            self.assertFalse(untrusted.has_valid_session_log(harness="dsh"))
            self.assertFalse(untrusted.attest("q-1", "yes", harness="dsh")["human_attested"])

    def test_missing_fields_and_caller_supplied_evidence_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            contracts_dir, home_dir, log_file = self._setup_dirs(tmp)
            auditor = SessionLogAuditor(contracts_dir, home=home_dir, signature_verifier=_verify_event)
            self.assertEqual(auditor.attestation_ceiling, "L2")

            # Caller-supplied record is always rejected even when valid disk log exists
            valid = _make_signed_event()
            log_file.write_text(json.dumps(valid) + "\n", encoding="utf-8")
            caller_res = auditor.attest("q-1", "yes", host_session_log=valid, harness="dsh")
            self.assertFalse(caller_res["human_attested"])
            self.assertEqual(caller_res["source"], "caller_supplied_record_untrusted")

            # Missing any required field causes rejection even with valid signature
            for field in ("actor", "timestamp", "command", "exit_code", "session_id"):
                incomplete = _make_signed_event()
                del incomplete[field]
                incomplete["host_signature"] = _sign_event(incomplete)
                log_file.write_text(json.dumps(incomplete) + "\n", encoding="utf-8")
                self.assertFalse(
                    auditor.attest("q-1", "yes", harness="dsh")["human_attested"],
                    f"Event missing {field!r} must be rejected",
                )

            # Boolean exit_code and malformed timestamp are rejected
            bad_exit = _make_signed_event(exit_code=True)
            log_file.write_text(json.dumps(bad_exit) + "\n", encoding="utf-8")
            self.assertFalse(auditor.attest("q-1", "yes", harness="dsh")["human_attested"])

            bad_ts = _make_signed_event(timestamp="not-a-timestamp")
            log_file.write_text(json.dumps(bad_ts) + "\n", encoding="utf-8")
            self.assertFalse(auditor.attest("q-1", "yes", harness="dsh")["human_attested"])


if __name__ == "__main__":
    unittest.main()
