"""P05-08: platform key store directory resolution and fail-closed validation (S01.4)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from architect_framework.application.kernel.trust_root import ERR_KEY, KeyPolicy
from architect_framework.domain.errors import SecurityError


def test_key_dir_with_localappdata_unset_is_absolute_and_outside_cwd_and_workspace() -> None:
    policy = KeyPolicy()
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "ws"
        key_dir = policy.key_dir("ws-test-1", platform="win32", env={})
        assert key_dir.is_absolute(), f"expected absolute path, got {key_dir!r}"
        assert "%" not in str(key_dir) and "$" not in str(key_dir)
        assert not key_dir.resolve().is_relative_to(Path.cwd().resolve())
        assert not key_dir.resolve().is_relative_to(workspace.resolve())
        assert key_dir == Path.home() / "AppData" / "Local" / "architect-agent-framework" / "keys" / "ws-test-1"


def test_key_dir_with_xdg_state_home_unset_is_absolute_and_outside_cwd_and_workspace() -> None:
    policy = KeyPolicy()
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "ws"
        key_dir = policy.key_dir("ws-test-1", platform="linux", env={})
        assert key_dir.is_absolute(), f"expected absolute path, got {key_dir!r}"
        assert "%" not in str(key_dir) and "$" not in str(key_dir)
        assert not key_dir.resolve().is_relative_to(Path.cwd().resolve())
        assert not key_dir.resolve().is_relative_to(workspace.resolve())
        assert key_dir == Path.home() / ".local" / "state" / "architect-agent-framework" / "keys" / "ws-test-1"


def test_key_dir_on_darwin_is_absolute_and_outside_cwd_and_workspace() -> None:
    policy = KeyPolicy()
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "ws"
        key_dir = policy.key_dir("ws-test-1", platform="darwin", env={})
        assert key_dir.is_absolute(), f"expected absolute path, got {key_dir!r}"
        assert not key_dir.resolve().is_relative_to(Path.cwd().resolve())
        assert not key_dir.resolve().is_relative_to(workspace.resolve())
        assert (
            key_dir
            == Path.home() / "Library" / "Application Support" / "architect-agent-framework" / "keys" / "ws-test-1"
        )


@pytest.mark.parametrize(
    ("platform", "env"),
    [
        ("win32", {"AAF_KEY_STORE": "relative/keys"}),
        ("linux", {"AAF_KEY_STORE": "$UNSET_STORE/keys"}),
        ("win32", {"AAF_KEY_STORE": "%UNSET_STORE%/keys"}),
        ("win32", {"LOCALAPPDATA": "relative/local"}),
        ("win32", {"LOCALAPPDATA": "%OTHER%/local"}),
        ("linux", {"XDG_STATE_HOME": "relative/state"}),
        ("linux", {"XDG_STATE_HOME": "$OTHER/state"}),
    ],
)
def test_key_dir_relative_or_unexpanded_env_raises_typed_security_error(
    platform: str, env: dict[str, str]
) -> None:
    policy = KeyPolicy()
    with pytest.raises(SecurityError) as exc_info:
        policy.key_dir("ws-test-1", platform=platform, env=env)
    assert exc_info.value.code == ERR_KEY


@pytest.mark.parametrize("platform", ["linux", "win32", "darwin"])
def test_key_dir_relative_or_unexpanded_template_raises_typed_security_error(platform: str) -> None:
    policy = KeyPolicy(
        store={
            "linux": "$UNSET_VAR/keys/{workspace_id}",
            "windows": "%UNSET_VAR%/keys/{workspace_id}",
            "darwin": "relative/keys/{workspace_id}",
        }
    )
    with pytest.raises(SecurityError) as exc_info:
        policy.key_dir("ws-test-1", platform=platform, env={})
    assert exc_info.value.code == ERR_KEY


def test_key_dir_with_explicit_env_vars_uses_env_and_is_absolute() -> None:
    policy = KeyPolicy()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        win_dir = policy.key_dir("ws-1", platform="win32", env={"LOCALAPPDATA": str(base)})
        linux_dir = policy.key_dir("ws-1", platform="linux", env={"XDG_STATE_HOME": str(base)})
        assert win_dir == base / "architect-agent-framework" / "keys" / "ws-1"
        assert linux_dir == base / "architect-agent-framework" / "keys" / "ws-1"


def test_attestation_levels_is_flat_collection_without_unread_keys_or_stale_state() -> None:
    from collections.abc import Mapping

    from architect_framework.application.stages import stage4_receipt

    levels = stage4_receipt.ATTESTATION_LEVELS
    assert not isinstance(levels, Mapping), "ATTESTATION_LEVELS must be a flat collection, not a nested dict"
    assert set(levels) == {"L0", "L1", "L2", "L3"}
    assert all(isinstance(level, str) for level in levels)

    source = Path(stage4_receipt.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "STAGE4_FINALIZED_CLEAN",
        "requires_hmac_result_lock",
        "requires_subagent_lease",
        "requires_session_log_audit",
        "requires_server_judge_signature",
        "eligible_for_finalized_clean",
        "target_state",
    ):
        assert forbidden not in source, f"unread policy token {forbidden!r} still present in stage4_receipt.py"


def test_attestation_policy_fallback_and_session_log_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from architect_framework.application.stages import stage4_receipt

    def _fake_svc(has_valid_log: bool) -> SimpleNamespace:
        auditor = SimpleNamespace(has_valid_session_log=lambda harness=None: has_valid_log)
        return SimpleNamespace(session_auditor=auditor, harness_id="test-harness")

    # Without a valid audited session log, level stays at minimum (L1) with L2 ceiling.
    level, ceiling, minimum = stage4_receipt._attestation_policy(_fake_svc(False))
    assert (level, ceiling, minimum) == ("L1", "L2", stage4_receipt.MINIMUM_PRODUCTION_LEVEL)

    # With a valid audited session log, level reaches the valid ceiling (L2).
    level, ceiling, minimum = stage4_receipt._attestation_policy(_fake_svc(True))
    assert (level, ceiling, minimum) == ("L2", "L2", stage4_receipt.MINIMUM_PRODUCTION_LEVEL)

    # When ceiling is not in ATTESTATION_LEVELS, it falls back to MINIMUM_PRODUCTION_LEVEL.
    monkeypatch.setattr(stage4_receipt, "SESSION_LOG_ATTESTATION_CEILING", "L99_INVALID")
    level, ceiling, minimum = stage4_receipt._attestation_policy(_fake_svc(True))
    assert (level, ceiling, minimum) == (
        stage4_receipt.MINIMUM_PRODUCTION_LEVEL,
        stage4_receipt.MINIMUM_PRODUCTION_LEVEL,
        stage4_receipt.MINIMUM_PRODUCTION_LEVEL,
    )
