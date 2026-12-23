"""Configuration reporting and actual transport timeouts must agree."""

from pathlib import Path

import pytest

from architect_framework.application.decision_rail import DEFAULT_DECISION_TIMEOUT_S
from architect_framework.infrastructure.llm.decision_transport import build_decision_transport
from architect_framework.interfaces.runtime_config import runtime_configuration


@pytest.mark.parametrize("kind", ["jev", "openai-compatible"])
@pytest.mark.parametrize("override", ["", "-3", "0", "NaN", "inf", "oops", "0.25"])
def test_timeout_parity(tmp_path: Path, kind: str, override: str) -> None:
    env = {
        "AAF_DECISION_MODEL": kind,
        "AAF_DECISION_TIMEOUT": override,
        "AAF_JEV_TIMEOUT": "8",
        "AAF_DECISION_BASE_URL": "https://example.org/v1",
        "AAF_DECISION_MODEL_ID": "sample",
    }
    transport = build_decision_transport(
        kind, "dummy", base_url=env["AAF_DECISION_BASE_URL"], model_id=env["AAF_DECISION_MODEL_ID"], environ=env
    )
    report = runtime_configuration(tmp_path, environ=env, home=tmp_path)
    row = next(r for r in report["settings"] if r["setting"] == "limits.decision_timeout_s")
    expected = 0.25 if override == "0.25" else (8.0 if kind == "jev" else DEFAULT_DECISION_TIMEOUT_S)
    assert transport.timeout == row["value"] == expected
    assert row["origin"] == ("declared_default" if expected == DEFAULT_DECISION_TIMEOUT_S else "environment")


@pytest.mark.parametrize("model_id", ["", "   "])
def test_missing_model_id_refused(model_id: str) -> None:
    with pytest.raises(ValueError, match="model ID"):
        build_decision_transport("openai-compatible", "dummy", base_url="https://example.org/v1", model_id=model_id)


def test_jev_ignores_stale_compatible_settings(tmp_path: Path) -> None:
    env = {
        "AAF_DECISION_MODEL": "jev",
        "AAF_JEV_MODEL": "jev-custom",
        "AAF_DECISION_BASE_URL": "https://example.org/v1",
        "AAF_DECISION_MODEL_ID": "stale",
    }
    report = runtime_configuration(tmp_path, environ=env, home=tmp_path)
    settings = {r["setting"]: (r["value"], r["origin"]) for r in report["settings"]}
    assert settings["rail.decision_model_id"] == ("jev-custom", "environment")
    assert settings["rail.decision_base_url"] == ("", "declared_default")


def test_model_origins_are_per_field(tmp_path: Path) -> None:
    config = tmp_path / ".aaf" / "config.json"
    config.parent.mkdir()
    config.write_text('{"decision_model": "openai-compatible", "decision_base_url": "https://example.org/v1"}', encoding="utf-8")
    report = runtime_configuration(tmp_path, environ={"AAF_DECISION_MODEL_ID": "sample"}, home=tmp_path / "home")
    settings = {r["setting"]: (r["value"], r["origin"]) for r in report["settings"]}
    assert settings["rail.decision_model_id"] == ("sample", "environment")
    assert settings["rail.decision_base_url"] == ("https://example.org/v1", "workspace_file")
