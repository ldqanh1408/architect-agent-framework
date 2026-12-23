"""Tests for the live Rail A transport (``infrastructure/llm/jev_transport.py``).

The transport is the piece that was missing: ``UnifiedJevGateway`` could only reach Rail A
when handed a ``transport_call``, and no shipped composition root passed one, so every
decision point abstained no matter what ``AAF_DECISION_API_KEY`` said. These tests pin the wire
format, the failure policy and the wiring, without needing the network.

Nothing here calls typesafe.ai. The one test that would (``test_live_judge_round_trip``)
is skipped unless ``AAF_LIVE_JEV=1`` is set, so the default suite stays offline and
deterministic.
"""

from __future__ import annotations

import io
import json
import os
import unittest
import urllib.error
from typing import Any
from unittest import mock

from architect_framework.infrastructure.llm import jev_transport
from architect_framework.infrastructure.llm.jev_transport import (
    DP_INSTRUCTIONS,
    TypesafeTransport,
    transport_from_env,
)
from architect_framework.infrastructure.llm.unified_jev_gateway import (
    RAIL_A_MIN_CONFIDENCE,
    UnifiedJevGateway,
)

_KEY = "apikey_test_" + "0" * 40


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for ``urlopen``'s context-managed response."""

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _answer(noul: float, model: str = "jev-1.14.0") -> _FakeResponse:
    payload = {"model": model, "answers": {"verdict": {"type": "noul", "noul": noul}}}
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


class TestWireFormat(unittest.TestCase):
    def test_request_uses_state_and_questions_not_chat_messages(self) -> None:
        """The endpoint is not an OpenAI chat completion; a `messages` body answers 400."""
        transport = TypesafeTransport(_KEY)
        captured: dict[str, Any] = {}

        def fake_urlopen(request, timeout=None):  # noqa: ANN001 - mirrors urlopen
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["headers"] = dict(request.headers)
            return _answer(0.81)

        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
            result = transport({"dp_id": "DP-07", "subject": "a real page"})

        body = captured["body"]
        self.assertIn("state", body)
        self.assertIn("questions", body)
        self.assertNotIn("messages", body)
        self.assertNotIn("prompt", body)
        self.assertEqual(body["questions"]["verdict"]["type"], "noul")
        self.assertEqual(result["choice"], "pass")
        self.assertAlmostEqual(result["confidence"], 0.81)

    def test_authorization_header_is_bearer_key(self) -> None:
        transport = TypesafeTransport(_KEY)
        captured: dict[str, Any] = {}

        def fake_urlopen(request, timeout=None):  # noqa: ANN001
            captured["headers"] = dict(request.headers)
            return _answer(0.5)

        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
            transport({"dp_id": "DP-07", "subject": "x"})

        # urllib normalises header names to capitalised form.
        self.assertEqual(captured["headers"].get("Authorization"), f"Bearer {_KEY}")


class TestThreshold(unittest.TestCase):
    def test_score_below_threshold_reports_fail(self) -> None:
        transport = TypesafeTransport(_KEY)
        with mock.patch.object(jev_transport.urllib.request, "urlopen", lambda r, timeout=None: _answer(0.42)):
            result = transport({"dp_id": "DP-07", "subject": "x"})
        self.assertEqual(result["choice"], "fail")

    def test_score_at_threshold_reports_pass(self) -> None:
        transport = TypesafeTransport(_KEY)
        with mock.patch.object(jev_transport.urllib.request, "urlopen", lambda r, timeout=None: _answer(0.60)):
            result = transport({"dp_id": "DP-07", "subject": "x"})
        self.assertEqual(result["choice"], "pass")

    def test_threshold_matches_gateway_min_confidence(self) -> None:
        """One threshold, one place: the transport splits at the gateway's own default."""
        import inspect

        source = inspect.getsource(UnifiedJevGateway.evaluate_decision)
        self.assertIn("min_confidence: float = RAIL_A_MIN_CONFIDENCE", source)
        self.assertEqual(RAIL_A_MIN_CONFIDENCE, 0.60)


class TestPerDecisionPointInstructions(unittest.TestCase):
    def test_each_decision_point_gets_its_own_claim(self) -> None:
        transport = TypesafeTransport(_KEY)
        seen: dict[str, str] = {}

        def fake_urlopen(request, timeout=None):  # noqa: ANN001
            body = json.loads(request.data.decode("utf-8"))
            seen["instr"] = body["questions"]["verdict"]["instructions"]
            return _answer(0.5)

        for dp in ("DP-01", "DP-05", "DP-07"):
            with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
                transport({"dp_id": dp, "subject": "x"})
            self.assertEqual(seen["instr"], DP_INSTRUCTIONS[dp])

    def test_explicit_instruction_wins(self) -> None:
        transport = TypesafeTransport(_KEY, instructions="custom claim")
        seen: dict[str, str] = {}

        def fake_urlopen(request, timeout=None):  # noqa: ANN001
            seen["instr"] = json.loads(request.data.decode("utf-8"))["questions"]["verdict"]["instructions"]
            return _answer(0.5)

        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
            transport({"dp_id": "DP-07", "subject": "x"})
        self.assertEqual(seen["instr"], "custom claim")


class TestFailClosed(unittest.TestCase):
    """Every failure path raises so the gateway records `abstain`, never a verdict."""

    def _raise(self, exc: BaseException):
        def fake_urlopen(request, timeout=None):  # noqa: ANN001
            raise exc

        return fake_urlopen

    def test_http_error_raises_with_code(self) -> None:
        transport = TypesafeTransport(_KEY)
        err = urllib.error.HTTPError(
            "https://api.typesafe.ai/v1/systemone", 401, "Unauthorized", {}, io.BytesIO(b'{"detail":"bad key"}')
        )
        with mock.patch.object(jev_transport.urllib.request, "urlopen", self._raise(err)):
            with self.assertRaises(RuntimeError) as ctx:
                transport({"dp_id": "DP-07", "subject": "x"})
        self.assertIn("ERR-JEV-HTTP-401", str(ctx.exception))

    def test_unreachable_raises(self) -> None:
        transport = TypesafeTransport(_KEY)
        err = urllib.error.URLError("no route to host")
        with mock.patch.object(jev_transport.urllib.request, "urlopen", self._raise(err)):
            with self.assertRaises(RuntimeError) as ctx:
                transport({"dp_id": "DP-07", "subject": "x"})
        self.assertIn("ERR-JEV-UNREACHABLE", str(ctx.exception))

    def test_malformed_json_raises(self) -> None:
        transport = TypesafeTransport(_KEY)
        with mock.patch.object(
            jev_transport.urllib.request, "urlopen", lambda r, timeout=None: _FakeResponse(b"not json")
        ):
            with self.assertRaises(RuntimeError) as ctx:
                transport({"dp_id": "DP-07", "subject": "x"})
        self.assertIn("ERR-JEV-BAD-JSON", str(ctx.exception))

    def test_missing_answers_raises(self) -> None:
        transport = TypesafeTransport(_KEY)
        with mock.patch.object(
            jev_transport.urllib.request,
            "urlopen",
            lambda r, timeout=None: _FakeResponse(json.dumps({"model": "jev-1.14.0"}).encode()),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                transport({"dp_id": "DP-07", "subject": "x"})
        self.assertIn("ERR-JEV-NO-ANSWERS", str(ctx.exception))

    def test_out_of_range_score_raises(self) -> None:
        transport = TypesafeTransport(_KEY)
        with mock.patch.object(jev_transport.urllib.request, "urlopen", lambda r, timeout=None: _answer(1.4)):
            with self.assertRaises(RuntimeError) as ctx:
                transport({"dp_id": "DP-07", "subject": "x"})
        self.assertIn("ERR-JEV-SCORE-RANGE", str(ctx.exception))

    def test_gateway_records_abstain_when_transport_raises(self) -> None:
        """The contract that matters: an unreachable judge is never a pass."""
        gateway = UnifiedJevGateway(transport_call=lambda payload: (_ for _ in ()).throw(RuntimeError("boom")))
        verdict = gateway.evaluate_decision(
            dp_id="DP-07", subject="x", deterministic_check=lambda c: None, allow_defaults=False
        )
        self.assertEqual(verdict.choice, "abstain")
        self.assertEqual(verdict.rail, "human_gate")
        self.assertFalse(verdict.verified)
        self.assertFalse(verdict.is_pass)


class TestEndpointPolicy(unittest.TestCase):
    def test_plain_http_remote_endpoint_is_refused(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            TypesafeTransport(_KEY, endpoint="http://api.typesafe.ai/v1/systemone")
        self.assertIn("ERR-JEV-TRANSPORT-INSECURE", str(ctx.exception))

    def test_loopback_http_is_allowed_for_test_seams(self) -> None:
        transport = TypesafeTransport(_KEY, endpoint="http://127.0.0.1:9999/v1/systemone")
        self.assertEqual(transport.endpoint, "http://127.0.0.1:9999/v1/systemone")

    def test_empty_key_is_refused(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            TypesafeTransport("")
        self.assertIn("ERR-JEV-TRANSPORT-NO-KEY", str(ctx.exception))


class TestEnvWiring(unittest.TestCase):
    def test_no_key_returns_none_so_gateway_behaves_exactly_as_before(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("AAF_DECISION_API_KEY", "JEV_API_KEY", "JEV_KEY", "SDD_JUDGE_API_KEY")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(transport_from_env())

    def test_only_canonical_decision_key_name_is_accepted(self) -> None:
        base = {k: v for k, v in os.environ.items() if k not in ("AAF_DECISION_API_KEY", "JEV_API_KEY", "JEV_KEY", "SDD_JUDGE_API_KEY")}
        with mock.patch.dict(os.environ, {**base, "AAF_DECISION_API_KEY": _KEY}, clear=True):
            transport = transport_from_env()
        self.assertIsNotNone(transport)
        self.assertEqual(transport.api_key, _KEY)
        for legacy in ("JEV_API_KEY", "JEV_KEY", "SDD_JUDGE_API_KEY"):
            with mock.patch.dict(os.environ, {**base, legacy: _KEY}, clear=True):
                self.assertIsNone(transport_from_env(), f"legacy {legacy} must not activate transport")

    def test_endpoint_and_model_overrides(self) -> None:
        env = dict(os.environ, AAF_DECISION_API_KEY=_KEY, AAF_JEV_MODEL="jev-preview",
                   AAF_JEV_ENDPOINT="http://127.0.0.1:9999/v1/systemone")
        with mock.patch.dict(os.environ, env, clear=True):
            transport = transport_from_env()
        self.assertIsNotNone(transport)
        self.assertEqual(transport.model, "jev-preview")
        self.assertEqual(transport.endpoint, "http://127.0.0.1:9999/v1/systemone")

        bad_env = dict(os.environ, AAF_DECISION_API_KEY=_KEY, AAF_JEV_ENDPOINT="https://example.test/v1/systemone")
        with mock.patch.dict(os.environ, bad_env, clear=True):
            with self.assertRaises(ValueError) as ctx:
                transport_from_env()
        self.assertIn("ERR-JEV-TRANSPORT-BAD-ENDPOINT", str(ctx.exception))


class TestCompositionRootWiring(unittest.TestCase):
    """The bug this module fixes: the roots constructed the gateway with no transport."""

    def test_package_bootstrap_passes_a_transport(self) -> None:
        from pathlib import Path

        import architect_framework

        source = (Path(architect_framework.__file__)).read_text(encoding="utf-8")
        self.assertIn("build_decision_gateway(None)", source)

    def test_mcp_server_passes_a_transport(self) -> None:
        import inspect

        import architect_framework.interfaces.bootstrap as bootstrap_mod
        import architect_framework.interfaces.mcp.server as server_mod

        # P02-14 / P10-02: the server delegates to compose_server_runtime, which calls build_decision_gateway,
        # which builds the transport by the configured rail and decision model (P02-22) with the key store.
        self.assertIn("compose_server_runtime(", inspect.getsource(server_mod.ArchitectMcpServer.__init__))
        self.assertIn("build_decision_gateway(", inspect.getsource(bootstrap_mod.compose_server_runtime))
        self.assertIn("build_decision_transport(", inspect.getsource(bootstrap_mod.build_jev_gateway))


class TestMultiChoiceNoul(unittest.TestCase):
    """Multi-option closed choices score each non-abstain option in one System One request."""

    def test_multi_choice_picks_strict_winner_above_threshold(self) -> None:
        from architect_framework.infrastructure.llm.decision_transport import JevDecisionTransport

        transport = JevDecisionTransport(TypesafeTransport(_KEY))
        captured: dict[str, Any] = {}

        def fake_urlopen(request, timeout=None):  # noqa: ANN001
            captured["body"] = json.loads(request.data.decode("utf-8"))
            payload = {
                "model": "jev-1.14.0",
                "answers": {
                    "opt_0": {"type": "noul", "noul": 0.22},
                    "opt_1": {"type": "noul", "noul": 0.87},
                },
            }
            return _FakeResponse(json.dumps(payload).encode("utf-8"))

        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
            res = transport({"dp_id": "DP-TASK", "subject": {"task": "t1"}, "options": ["select_task", "omit_task", "abstain"]})

        self.assertEqual(sorted(captured["body"]["questions"].keys()), ["opt_0", "opt_1"])
        self.assertEqual(res["choice"], "omit_task")
        self.assertAlmostEqual(res["confidence"], 0.87)

    def test_multi_choice_abstains_on_tie_or_low_confidence(self) -> None:
        transport = TypesafeTransport(_KEY)
        tie_payload = {
            "model": "jev-1.14.0",
            "answers": {
                "opt_0": {"type": "noul", "noul": 0.75},
                "opt_1": {"type": "noul", "noul": 0.75},
            },
        }
        with mock.patch.object(jev_transport.urllib.request, "urlopen", lambda r, timeout=None: _FakeResponse(json.dumps(tie_payload).encode("utf-8"))):
            res = transport({"dp_id": "DP-05", "subject": "x", "options": ["activate_plane", "omit_plane"]})
        self.assertEqual(res["choice"], "abstain")
        self.assertEqual(res["ranking"], ["activate_plane", "omit_plane"])
        self.assertEqual(res["scores"], {"activate_plane": 0.75, "omit_plane": 0.75})

    def test_multi_label_returns_ranked_scores_and_preserves_labels(self) -> None:
        from architect_framework.infrastructure.llm.decision_transport import JevDecisionTransport

        transport = JevDecisionTransport(TypesafeTransport(_KEY))
        captured: dict[str, Any] = {}

        def fake_urlopen(request, timeout=None):  # noqa: ANN001
            captured["body"] = json.loads(request.data.decode("utf-8"))
            payload = {
                "model": "jev-1.14.0",
                "answers": {
                    "opt_0": {"type": "noul", "noul": 0.91},
                    "opt_1": {"type": "noul", "noul": 0.91},
                    "opt_2": {"type": "noul", "noul": 0.25},
                },
            }
            return _FakeResponse(json.dumps(payload).encode("utf-8"))

        opts = [
            {"id": "solution-architect", "label": "End-to-end solution blueprint"},
            {"id": "enterprise-architect", "label": "Enterprise portfolio governance"},
            {"id": "game-architect", "label": "Realtime 3D game engine"},
        ]
        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
            res = transport({"dp_id": "DP-01", "subject": {"goal": "Enterprise portfolio"}, "options": opts, "multi_label": True})

        self.assertEqual(res["choice"], "solution-architect")
        self.assertEqual(res["ranking"], ["solution-architect", "enterprise-architect"])
        self.assertIn("Enterprise portfolio governance", captured["body"]["questions"]["opt_1"]["instructions"])

    def test_openai_compatible_parses_optional_ranking(self) -> None:
        from architect_framework.infrastructure.llm.decision_transport import OpenAICompatibleTransport

        raw = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "choice": "solution-architect",
                                    "confidence": 0.92,
                                    "reason": "Portfolio SRS spans enterprise and integration domains.",
                                    "ranking": ["solution-architect", "enterprise-architect", "invalid-id", "abstain"],
                                }
                            )
                        }
                    }
                ]
            }
        ).encode("utf-8")
        out = OpenAICompatibleTransport._answer(raw, ["solution-architect", "enterprise-architect", "abstain"])
        self.assertEqual(out["choice"], "solution-architect")
        self.assertEqual(out["ranking"], ["solution-architect", "enterprise-architect"])

    def test_stage0_rail_a_two_pass_ranks_primary_and_supporting_skills(self) -> None:
        import tempfile
        from pathlib import Path
        from architect_framework.application.stages.stage0_decision import Stage0Decision
        from architect_framework.infrastructure.contracts.repository import ContractRepository

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            aaf = ws / ".aaf"
            aaf.mkdir()
            (aaf / "source-facts.json").write_text(
                json.dumps(
                    {
                        "facts": [
                            {"kind": "goal", "value": "Enterprise healthcare portfolio & HIE platform"},
                            {"kind": "role", "value": "document"},
                            {"kind": "heading", "value": "1. Multi-Organization Governance"},
                            {"kind": "heading", "value": "2. Master Patient Index"},
                            {"kind": "heading", "value": "3. Interoperability & HIE"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            fake_catalog = mock.MagicMock()
            fake_catalog.load_domain_archetypes.return_value = {
                "source": "test",
                "count": 7,
                "sha256": "abc123",
                "archetypes": [
                    {"skill_id": "solution-architect", "cluster_id": "01-business", "role": "Solution blueprint"},
                    {"skill_id": "enterprise-architect", "cluster_id": "01-business", "role": "Portfolio governance"},
                    {"skill_id": "bounded-context-architect", "cluster_id": "02-domain", "role": "DDD bounded contexts"},
                    {"skill_id": "integration-adapter-architect", "cluster_id": "03-application", "role": "HIE integrations"},
                    {"skill_id": "master-data-architect", "cluster_id": "05-data", "role": "MPI golden record"},
                    {"skill_id": "security-architect", "cluster_id": "07-security", "role": "Trust boundaries"},
                    {"skill_id": "embedded-architect", "cluster_id": "06-infrastructure", "role": "Firmware"},
                ],
            }
            calls: list[dict[str, Any]] = []

            def fake_transport(req: dict[str, Any]) -> dict[str, Any]:
                calls.append(req)
                opt_ids = [o["id"] if isinstance(o, dict) else str(o) for o in (req.get("options") or [])]
                if "01-business" in opt_ids:
                    scores = {
                        "01-business": 0.94,
                        "02-domain": 0.88,
                        "03-application": 0.86,
                        "05-data": 0.84,
                        "07-security": 0.90,
                        "06-infrastructure": 0.15,
                    }
                    ranked = [k for k, v in sorted(scores.items(), key=lambda p: -p[1]) if v >= 0.6]
                    return {"choice": ranked[0], "confidence": scores[ranked[0]], "ranking": ranked, "scores": scores}
                scores = {
                    "solution-architect": 0.95,
                    "security-architect": 0.93,
                    "enterprise-architect": 0.91,
                    "bounded-context-architect": 0.87,
                    "integration-adapter-architect": 0.85,
                    "master-data-architect": 0.82,
                }
                present = {k: scores.get(k, 0.2) for k in opt_ids if k != "abstain"}
                ranked = [k for k, v in sorted(present.items(), key=lambda p: -p[1]) if v >= 0.6]
                return {"choice": ranked[0], "confidence": present[ranked[0]], "ranking": ranked, "scores": present}

            gateway = UnifiedJevGateway(transport_call=fake_transport, rail_a=True, api_key=_KEY)
            repo = ContractRepository(Path(__file__).resolve().parents[1])
            dec = Stage0Decision(ws, aaf, contracts_repo=repo, frame_catalog=fake_catalog, reviewer_rail=True, jev_gateway=gateway)
            output: dict[str, Any] = {
                "source_snapshot_sha256": "snap1",
                "passport": {
                    "schema": "aaf-project-passport/v3",
                    "generated_at": "2026-12-22T00:00:00+00:00",
                    "workspace": str(ws),
                    "project_slug": "healthgrid",
                    "project_title": "Healthgrid",
                    "skills": [],
                    "primary": None,
                    "decision": {"choice": "abstain", "verified": False, "origin": "abstained", "confidence": 0.0, "rail": "abstained"},
                    "catalog": {"source": "test", "count": 7, "sha256": "abc123"},
                    "candidates": [],
                    "source_snapshot_sha256": "a" * 64,
                    "facts_ref": {
                        "schema_version": "aaf-source-facts/v1",
                        "path": ".aaf/source-facts.json",
                        "fact_count": 5,
                        "facts_sha256": "b" * 64,
                        "provenance": {"source_snapshot_sha256": "a" * 64},
                    },
                    "assumptions": [],
                    "unknowns": [],
                    "decisions": [],
                },
            }
            with mock.patch("architect_framework.application.decision_ladder.prepare_rail_a_call", return_value=(gateway, False, None)), mock.patch(
                "architect_framework.application.stages.stage0_decision.prepare_rail_a_call", return_value=(gateway, False, None)
            ):
                outcome = dec.settle(output)

            self.assertEqual(outcome.status, "DECIDED")
            self.assertEqual(outcome.rail, "rail_a")
            self.assertEqual(outcome.choice, "solution-architect")
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0].get("dual_polarity"))
            skill_ids = [s["skill_id"] for s in output["passport"]["skills"]]
            self.assertEqual(
                skill_ids,
                [
                    "solution-architect",
                    "security-architect",
                    "enterprise-architect",
                    "bounded-context-architect",
                    "integration-adapter-architect",
                    "master-data-architect",
                ],
            )
            self.assertEqual(output["passport"]["skills"][0]["role"], "primary")
            self.assertTrue(all(s["role"] == "supporting" for s in output["passport"]["skills"][1:]))

    def test_stage2_rail_a_dp_task_activates_compatible_tasks(self) -> None:
        from pathlib import Path  # noqa: PLC0415
        import tempfile  # noqa: PLC0415

        from architect_framework.application.stages.stage2_solver import PlanInputs, _resolve_rail_a_tasks  # noqa: PLC0415
        from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            aaf = ws / ".aaf"
            aaf.mkdir()
            (aaf / "source-facts.json").write_text(
                json.dumps({
                    "facts": [
                        {"kind": "goal", "value": "Enterprise healthcare clinical operations and HIE architecture"},
                        {"kind": "heading", "value": "8. Non-functional requirements"},
                        {"kind": "heading", "value": "10. Security, privacy, and threat scenarios"},
                    ]
                }),
                encoding="utf-8",
            )
            eligible = [
                {"skill_id": "requirement-analysis", "kind": "task", "role": "Requirements analysis", "triggers": ["requirements"]},
                {"skill_id": "threat-modeling-task", "kind": "task", "role": "Threat modeling", "triggers": ["threat"]},
                {"skill_id": "helm-design", "kind": "task", "role": "Helm chart packaging", "triggers": ["helm"]},
            ]
            seen_subjects: list[str] = []

            def fake_transport(req: dict[str, Any]) -> dict[str, Any]:
                seen_subjects.append(str(req.get("subject") or ""))
                scores = {"requirement-analysis": 0.84, "threat-modeling-task": 0.72, "helm-design": 0.21}
                ranked = [k for k, v in sorted(scores.items(), key=lambda p: -p[1]) if v >= 0.6]
                return {"choice": ranked[0], "confidence": scores[ranked[0]], "ranking": ranked, "scores": scores}

            gateway = UnifiedJevGateway(transport_call=fake_transport, rail_a=True, api_key=_KEY)
            inputs = PlanInputs(
                frames=eligible,
                skeleton={},
                role_tokens={},
                selected_skills=["security-architect", "solution-architect"],
                contexts=["clinical-care"],
                ledger_modules={},
                level="portfolio",
                workspace_root=ws,
            )
            with mock.patch("architect_framework.application.jev_gate.prepare_rail_a_call", return_value=(gateway, False, None)), mock.patch(
                "architect_framework.application.decision_ladder.prepare_rail_a_call", return_value=(gateway, False, None)
            ):
                selected, scores = _resolve_rail_a_tasks(inputs, eligible)

            self.assertEqual(selected, ["requirement-analysis", "threat-modeling-task"])
            self.assertAlmostEqual(scores["requirement-analysis"], 0.84)
            self.assertAlmostEqual(scores["helm-design"], 0.21)
            self.assertTrue(any("Enterprise healthcare clinical operations" in s for s in seen_subjects))

    def test_stage2_bidirectional_task_compatibility_and_shared_overview_folder(self) -> None:
        from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan  # noqa: PLC0415

        skeleton = {
            "levels": ["minimal", "standard", "portfolio"],
            "global": {
                "bands": [
                    {
                        "id": "domains",
                        "path": "02-domains/",
                        "from_level": "minimal",
                        "slots": [
                            {
                                "path": "02-domains/00-overview/context-map.md",
                                "page_class": "overview",
                                "from_level": "minimal",
                            }
                        ],
                    }
                ]
            },
        }
        frames = [
            {
                "skill_id": "solution-architect",
                "kind": "domain",
                "cluster_id": "01-business",
                "group_id": "01-business",
                "compatible_task_families": ["01-discovery"],  # intentionally omits 02-business-analysis
                "availability": {"contract": "VALID"},
                "workspace": {"contribution": "none"},
            },
            {
                "skill_id": "capability-mapping",
                "kind": "task",
                "family_id": "02-business-analysis",
                "group_id": "02-business-analysis",
                "compatible_domain_clusters": ["01-business"],  # declares reverse compatibility
                "triggers": ["capability"],
                "required_outputs": [
                    {
                        "path": "architecture/02-domains/00-overview/business-capability-map.md",
                        "page_class": "overview",
                    }
                ],
                "availability": {"contract": "VALID"},
            },
        ]
        inputs = PlanInputs(
            frames=frames,
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["solution-architect"],
            contexts=["core"],
            ledger_modules={"m1": {"context_slug": "core", "evidence_tokens": ["capability"]}},
            level="portfolio",
        )
        plan = solve_plan(inputs)
        paths = {n["path"] for n in plan.nodes}
        self.assertIn("architecture/02-domains/00-overview/business-capability-map.md", paths)

    def test_stage2_contract_native_task_label_and_typed_handoff_eligibility(self) -> None:
        """_task_option_label uses contract-native metadata and typed_handoffs.consumes unlocks task eligibility."""
        from architect_framework.application.stages.stage2_solver import (
            PlanInputs,
            _task_option_label,
            _task_upstream_domains,
            solve_plan,
        )

        frame = {
            "skill_id": "threat-modeling-task",
            "kind": "task",
            "role": "Conduct STRIDE threat modeling across trust boundaries",
            "family_id": "17-security-design",
            "group_id": "17-security-design",
            "concerns": ["threat-identification", "trust-boundaries"],
            "triggers": ["threat"],
            "required_outputs": [
                {"path": "architecture/03-cross-cutting/threat-model.md", "page_class": "security"},
            ],
            "typed_handoffs": {
                "consumes": [
                    {"artifact": "threat-surface", "from": ["threat-modeling-architect", "inactive-architect"]}
                ]
            },
            "availability": {"contract": "VALID"},
        }
        self.assertEqual(
            _task_upstream_domains(frame),
            ["threat-modeling-architect", "inactive-architect"],
        )
        label = _task_option_label(frame, {"threat-modeling-architect"})
        self.assertIn("family: security design", label)
        self.assertIn("Conduct STRIDE threat modeling across trust boundaries", label)
        self.assertIn("concerns: threat-identification, trust-boundaries", label)
        self.assertIn("deliverables: threat-model", label)
        self.assertIn("upstream: threat-modeling-architect", label)
        self.assertNotIn("inactive-architect", label)

        skeleton = {
            "global": {
                "bands": [
                    {
                        "id": "cross-cutting",
                        "path": "03-cross-cutting/",
                        "from_level": "minimal",
                        "slots": [],
                    }
                ]
            }
        }
        frames = [
            {
                "skill_id": "threat-modeling-architect",
                "kind": "domain",
                "group_id": "07-security",
                "cluster_id": "07-security",
                "compatible_task_families": [],  # intentionally empty to verify typed_handoffs eligibility
                "availability": {"contract": "VALID"},
                "workspace": {"contribution": "none"},
            },
            frame,
        ]
        inputs = PlanInputs(
            frames=frames,
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["threat-modeling-architect"],
            contexts=["core"],
            ledger_modules={"m1": {"context_slug": "core", "evidence_tokens": ["threat"]}},
            level="portfolio",
        )
        plan = solve_plan(inputs)
        paths = {n["path"] for n in plan.nodes}
        self.assertIn("architecture/03-cross-cutting/threat-model.md", paths)

    def test_dp_task_multi_label_uses_dual_polarity_need_and_exclusion(self) -> None:
        """TypesafeTransport scores dual_polarity DP-01/DP-TASK with need+exclusion noul pairs and suppresses excluded items."""
        from architect_framework.application.stages.evidence_digest import spec_excerpt_chunks_from_units

        captured: list[dict[str, Any]] = []

        def fake_urlopen(req, timeout=None):  # type: ignore[no-untyped-def]
            body = json.loads(req.data.decode("utf-8"))
            captured.append(body)
            payload = {
                "model": "jev-1.14.0",
                "answers": {
                    "need_0": {"type": "noul", "noul": 0.85},
                    "excl_0": {"type": "noul", "noul": 0.18},
                    "need_1": {"type": "noul", "noul": 0.72},
                    "excl_1": {"type": "noul", "noul": 0.81},
                },
            }
            return _FakeResponse(json.dumps(payload).encode("utf-8"))

        transport = TypesafeTransport(api_key="test-key")
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res_task = transport({
                "dp_id": "DP-TASK",
                "subject": "SRS requires audit logs and stays cloud-neutral.",
                "options": [
                    {"id": "audit-logging-design", "label": "family: security design | Audit logging"},
                    {"id": "k8s-design", "label": "family: infra design | Kubernetes manifests"},
                ],
                "multi_label": True,
                "dual_polarity": True,
            })
            res_dom = transport({
                "dp_id": "DP-01",
                "subject": "SRS requires enterprise security and stays cloud-neutral.",
                "options": [
                    {"id": "security-architect", "label": "cluster: security | Trust boundaries"},
                    {"id": "kubernetes-architect", "label": "cluster: infrastructure | K8s topology"},
                ],
                "multi_label": True,
                "dual_polarity": True,
            })

        self.assertEqual(len(captured), 2)
        self.assertEqual(set(captured[0]["questions"].keys()), {"need_0", "excl_0", "need_1", "excl_1"})
        self.assertIn("domain discipline", captured[1]["questions"]["need_0"]["instructions"])
        self.assertEqual(res_task["choice"], "audit-logging-design")
        self.assertEqual(res_task["ranking"], ["audit-logging-design"])
        self.assertAlmostEqual(res_task["scores"]["audit-logging-design"], 0.85, places=4)
        self.assertLess(res_task["scores"]["k8s-design"], 0.60)
        self.assertEqual(res_dom["ranking"], ["security-architect"])

        # Privacy + lossless chunking: raw .txt / code_block units must NEVER enter spec excerpts,
        # while large headed Markdown specs split cleanly across chunks without dropping sections.
        chunks = spec_excerpt_chunks_from_units(
            [
                {"unit_type": "prose_block", "source_path": "SRS.md", "heading": "1. Intro", "content": "### 1. Intro\n**FR-1:** " + ("alpha " * 180)},
                {"unit_type": "prose_block", "source_path": "notes_private.txt", "heading": "root", "content": "SECRET_RAW_SENTINEL"},
                {"unit_type": "code_block", "source_path": "app/main.py", "heading": "main", "content": "SECRET_CODE_SENTINEL"},
                {"unit_type": "prose_block", "source_path": "SRS.md", "heading": "16. Glossary", "content": "### 16. Glossary\n| Term | Def |\n|---|---|\n| MPI | Index |"},
            ],
            chunk_budget=1_000,
        )
        combined = "\n".join(chunks)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertIn("[1. Intro]", combined)
        self.assertIn("[16. Glossary]", combined)
        self.assertNotIn("SECRET_RAW_SENTINEL", combined)
        self.assertNotIn("SECRET_CODE_SENTINEL", combined)


@unittest.skipUnless(os.environ.get("AAF_LIVE_JEV") == "1", "live judge calls need AAF_LIVE_JEV=1")
class TestLiveJudge(unittest.TestCase):
    """One real round trip, opt-in only, so the default suite stays offline."""

    def test_live_judge_round_trip(self) -> None:
        transport = transport_from_env()
        if transport is None:
            self.skipTest("no JEV key configured")

        stub = transport({"dp_id": "DP-07", "subject": "TODO"})
        self.assertIn(stub["choice"], ("fail", "pass"))
        self.assertLess(stub["confidence"], 0.60, "a bare TODO stub must not pass")

        real = transport({
            "dp_id": "DP-07",
            "subject": (
                "## 1. Purpose\nThis page inventories the architectural concerns constraining "
                "Atlas across all five deployables.\n"
                "## 2. Scope\nThe seventeen bounded contexts of S1 Platform, S2 Event, S3 MAS "
                "Orchestration, S4 Governance and S5 Action.\n"
                "## 3. Concerns\nC-01 Tenant isolation: every table carries a tenant "
                "discriminator with forced row level security.\n"
                "## 4. Constraints\nPre-production; no customer data migration.\n"
                "## 5. Consequences\nConcern identifiers are stable; citing pages must update."
            ),
        })
        self.assertGreater(real["confidence"], stub["confidence"],
                           "the judge did not separate a stub from real content")


if __name__ == "__main__":
    unittest.main()
