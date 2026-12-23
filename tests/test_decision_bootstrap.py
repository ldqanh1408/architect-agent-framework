"""Provider selection before and after a trusted workspace is available."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from architect_framework.application.decision_rail import resolve_decision_model, write_decision_model
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.llm.decision_transport import OpenAICompatibleTransport
from architect_framework.interfaces.runtime_config import runtime_configuration
from architect_framework.interfaces.bootstrap import build_decision_gateway, build_jev_gateway

MODEL_ENV = {
    "AAF_DECISION_MODEL": "openai-compatible",
    "AAF_DECISION_BASE_URL": "https://models.example/v1",
    "AAF_DECISION_MODEL_ID": "example-model",
}


class DecisionBootstrapTests(TestCase):
    def test_environment_only_gateway_uses_configured_provider(self):
        with patch("architect_framework.application.decision_rail._read_config", side_effect=AssertionError), patch(
            "architect_framework.infrastructure.llm.key_store.KeyStore.__init__", side_effect=AssertionError
        ):
            comp = build_decision_gateway(None, {**MODEL_ENV, "AAF_DECISION_API_KEY": "sample", "JEV_API_KEY": "other"})
        self.assertIsInstance(comp.gateway.transport_call, OpenAICompatibleTransport)
        self.assertEqual(comp.gateway.api_key, "sample")
        self.assertIs(build_jev_gateway, build_decision_gateway)

    def test_single_canonical_key_applies_to_active_provider_and_ignores_legacy_names(self):
        for legacy in ("JEV_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY"):
            for base in ({}, MODEL_ENV):
                with self.subTest(legacy=legacy, kind=base.get("AAF_DECISION_MODEL")):
                    comp = build_decision_gateway(None, {**base, legacy: "other"})
                    self.assertIsNone(comp.gateway.transport_call)
                    self.assertFalse(comp.gateway.rail_a)
                    self.assertFalse(comp.gateway.api_key)
        comp_jev = build_decision_gateway(None, {"AAF_DECISION_API_KEY": "sample"})
        self.assertTrue(comp_jev.gateway.rail_a)
        self.assertEqual(comp_jev.gateway.api_key, "sample")

    def test_reviewer_mode_blocks_model_even_with_key(self):
        comp = build_decision_gateway(None, {**MODEL_ENV, "AAF_DECISION_API_KEY": "sample", "AAF_DECISION_RAIL": "b"})
        self.assertFalse(comp.gateway.rail_a)

    def test_each_field_reports_its_layer_and_jev_drops_other_provider_fields(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".aaf").mkdir()
            settings = {"decision_model": "openai-compatible", "decision_base_url": MODEL_ENV["AAF_DECISION_BASE_URL"]}
            (root / ".aaf/config.json").write_text(json.dumps(settings), encoding="utf8")
            model = resolve_decision_model(root, {"AAF_DECISION_MODEL_ID": "m"}, root / "home")
            self.assertEqual((model.source, model.model_id_source, model.base_url_source), ("workspace", "env", "workspace"))
            jev = resolve_decision_model(root, {"AAF_DECISION_MODEL": "jev", "AAF_DECISION_MODEL_ID": "m"}, root / "home")
            self.assertEqual((jev.base_url, jev.model_id), ("", ""))
            self.assertEqual((jev.model_id_source, jev.base_url_source), ("default", "default"))

    def test_effective_config_agrees_with_gateway_on_invalid_model(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for invalid in ({"AAF_DECISION_MODEL_ID": " "}, {"AAF_DECISION_BASE_URL": "http://models.example"}):
                with self.subTest(invalid=invalid):
                    env = {**MODEL_ENV, "AAF_DECISION_API_KEY": "sample", **invalid}
                    comp = build_decision_gateway(root, env, root / "home")
                    config = runtime_configuration(root, environ=env, home=root / "home")
                    rows = {row["setting"]: row["value"] for row in config["settings"]}
                    self.assertEqual(comp.choice.rail, "b")
                    self.assertEqual(rows["rail.effective"], comp.choice.rail)

    def test_invalid_endpoints_never_echo_credentials_even_without_key(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for url in ("https://[broken", "https://opaque-secret@localhost", "https://localhost?q=opaque-secret",
                        "https://localhost#opaque-secret", "https://localhost:opaque-secret"):
                with self.subTest(url=url), self.assertRaises(PipelineError) as caught:
                    write_decision_model("openai-compatible", root, base_url=url, model_id="m", here=True)
                self.assertNotIn("opaque-secret", str(caught.exception))
                for key in ("", "sample"):
                    for env in ({"AAF_JEV_ENDPOINT": url, "AAF_DECISION_API_KEY": key},
                                {**MODEL_ENV, "AAF_DECISION_BASE_URL": url, "AAF_DECISION_API_KEY": key}):
                        with self.subTest(url=url, key=key, model=env.get("AAF_DECISION_MODEL")):
                            comp = build_decision_gateway(root, env, root / "home")
                            config = runtime_configuration(root, environ=env, home=root / "home")
                            self.assertEqual(comp.choice.rail, "b")
                            output = json.dumps([config, comp.report(), comp.model.record()])
                            self.assertNotIn("opaque-secret", output)
                            self.assertNotIn(url, output)
