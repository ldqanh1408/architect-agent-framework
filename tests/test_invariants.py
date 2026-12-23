"""Deterministic zero-heuristic invariant & mutation tests (P08-05, SPEC_13 S13.5, SPEC_15 S15.1).

Ported from v4 `structural/zero_heuristic_rules.py` and `structural/audit_v18_zero_heuristic.py`.
Every ported rule in `RULE_CODES` has a clean control and a targeted mutation that must fire
that exact rule code.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from scripts.check_zero_heuristic import (
    RETIRED_PACKAGE_DIRS,
    RULE_CODES,
    InvariantFinding,
    InvariantReport,
    ModuleSource,
    Violation,
    ZeroHeuristicModuleSpec,
    ZeroHeuristicRepositorySpec,
    audit_zero_heuristic,
    check_module_source,
    check_retired_packages,
    main,
)
from scripts.zero_heuristic_constants import RULE_DEFINITION_PATH

ROOT = Path(__file__).resolve().parents[1]

_CLEAN_MODULE = '"""Clean module docstring."""\n\n\ndef add(a: int, b: int) -> int:\n    return a + b\n'

# (rule_code, rel_path, clean_source, mutated_source)
MODULE_MUTATION_CASES: tuple[tuple[str, str, str, str], ...] = (
    (
        "ZH-STOPWORD",
        "architect_framework/application/stages/stage0_select.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nDOMAIN_STOPWORDS = frozenset({"the", "and"})\n',
    ),
    (
        "ZH-ROUTER-LIST",
        "architect_framework/application/stages/stage0_select.py",
        '"""Doc."""\n\nSHORT = ("a", "b", "c")\n',
        '"""Doc."""\n\nKEYWORDS = ("a", "b", "c", "d", "e", "f", "g", "h")\n',
    ),
    (
        "ZH-ROUTER-LIST",
        "architect_framework/application/stages/stage2_solver.py",
        '"""Doc."""\n\nSHORT = frozenset({"a", "b"})\n',
        '"""Doc."""\n\nWORDS = frozenset({"a", "b", "c", "d", "e", "f", "g", "h"})\n',
    ),
    (
        "ZH-FLOAT-WEIGHT",
        "architect_framework/application/stages/stage0_select.py",
        '"""Doc."""\n\n\ndef score(hits: int) -> int:\n    return hits * 2\n',
        '"""Doc."""\n\n\ndef score(hits: int) -> float:\n    return hits * 0.75\n',
    ),
    (
        "ZH-BANNED-IDENT",
        "architect_framework/application/decision_ladder.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\n\ndef python_fallback_scorer(items: list[str]) -> str:\n    return items[0]\n',
    ),
    (
        "ZH-BANNED-PARAM",
        "architect_framework/application/decision_rail.py",
        '"""Doc."""\n\n\ndef evaluate(prompt: str) -> str:\n    return prompt\n',
        '"""Doc."""\n\n\ndef evaluate(prompt: str, use_jev: bool = False) -> str:\n    return prompt\n',
    ),
    (
        "ZH-FALLBACK-INDEX",
        "architect_framework/application/decision_ladder.py",
        '"""Doc."""\n\n\ndef pick(selected: str) -> str:\n    return selected\n',
        '"""Doc."""\n\n\ndef pick(options: list[str]) -> str:\n    return options[0]\n',
    ),
    (
        "ZH-GATEWAY",
        "architect_framework/application/stages/stage0_select.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nfrom architect_framework.infrastructure.llm.typed_jev import TypedJevGateway\n',
    ),
    (
        "ZH-NETWORK",
        "architect_framework/application/run_service.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nimport httpx\n',
    ),
    (
        "ZH-MINT",
        "architect_framework/application/stages/stage0_select.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\n\ndef forge() -> object:\n    return Decided(value="x", origin="syntactic", decision_point_id="DP-01", contract_hash="abc")\n',
    ),
    (
        "ZH-DECISION-RETURN",
        "architect_framework/domain/ports/classifier_port.py",
        '"""Doc."""\n\n\ndef classify_closed_set(request: object) -> "Decided[object]":\n    return request\n',
        '"""Doc."""\n\n\ndef classify_closed_set(request: object) -> dict[str, object]:\n    return {}\n',
    ),
    (
        "ZH-AMBIENT-ENV",
        "architect_framework/domain/conditions.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nimport os\n\n\ndef mode() -> str:\n    return os.getenv("AAF_MODE", "")\n',
    ),
    (
        "ZH-AMBIENT-LITERAL",
        "architect_framework/application/run_service.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nTRANSPORT_KEY = "AAF_JEV_TRANSPORT"\n',
    ),
    (
        "ZH-TEST-DOUBLE",
        "architect_framework/application/orchestrator.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nfrom tests.e2e.host_driver import HostDriver\n',
    ),
    (
        "ZH-SWALLOWED-EXCEPT",
        "architect_framework/application/run_service.py",
        '"""Doc."""\n\n\ndef safe(fn) -> None:\n    try:\n        fn()\n    except Exception:\n        raise\n',
        '"""Doc."""\n\n\ndef unsafe(fn) -> None:\n    try:\n        fn()\n    except Exception:\n        pass\n',
    ),
    (
        "ZH-CLASS-SUFFIX",
        "architect_framework/application/stages/stage0_select.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\n\nclass ScoringMixin:\n    def score(self) -> int:\n        return 1\n',
    ),
    (
        "ZH-HOLLOW",
        "architect_framework/application/run_service.py",
        '"""Doc."""\n\n\nclass RealService:\n    def __init__(self, x: int) -> None:\n        self.x = x\n\n    def run(self) -> int:\n        return self.x\n',
        '"""Doc."""\n\n\nclass EmptyService:\n    def __init__(self, x: int) -> None:\n        self.x = x\n',
    ),
    (
        "ZH-LAYER",
        "architect_framework/domain/conditions.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nimport architect_framework.application.run_service\n',
    ),
    (
        "ZH-DUMMY-ASSIGN",
        "architect_framework/application/run_service.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\n\ndef noop(x: int) -> None:\n    _ = x\n',
    ),
    (
        "ZH-IGNORED-RESULT",
        "architect_framework/application/run_service.py",
        '"""Doc."""\n\n\ndef check(spec, item) -> bool:\n    return spec.is_satisfied_by(item)\n',
        '"""Doc."""\n\n\ndef check(spec, item) -> None:\n    spec.evaluate(item)\n',
    ),
    (
        "ZH-DOCSTRING",
        "architect_framework/domain/sample_mod.py",
        _CLEAN_MODULE,
        "VALUE = 1\n",
    ),
    (
        "ZH-SYNTAX",
        "architect_framework/domain/broken_mod.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\ndef broken(:\n    pass\n',
    ),
    (
        "ZH-V18-REGEX",
        "architect_framework/application/stages/stage1_anchors.py",
        '"""Doc."""\n\nimport re\n\nID_RE = re.compile(r"^FR-\\d+$")\n',
        '"""Doc."""\n\nimport re\n\nRESILIENCE_RE = re.compile(r"retry|backoff|circuit")\n',
    ),
    (
        "ZH-V18-INLINE-TUPLE",
        "architect_framework/application/stages/stage0_select.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\n\ndef is_fintech(text: str) -> bool:\n    return any(tok in text.lower() for tok in ("payment", "ledger"))\n',
    ),
    (
        "ZH-V18-FALLBACK-ID",
        "architect_framework/application/stages/stage1_anchors.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\nDEFAULT_ID = "REQ-CORE-001"\n',
    ),
    (
        "ZH-V18-HEURISTIC-SYMBOL",
        "architect_framework/application/stages/stage0_probe.py",
        _CLEAN_MODULE,
        '"""Doc."""\n\ncandidate_system_names = []\n',
    ),
)


def _codes(findings: tuple[InvariantFinding, ...]) -> set[str]:
    return {f.code for f in findings}


def test_every_rule_code_has_a_mutation_case() -> None:
    """Every rule declared in RULE_CODES must be backed by a mutation test in this file."""
    assert len(RULE_CODES) == len(set(RULE_CODES)), "RULE_CODES contains duplicates"
    covered = {code for code, _, _, _ in MODULE_MUTATION_CASES} | {"ZH-RETIRED-PACKAGE"}
    assert covered == set(RULE_CODES), f"Rule coverage drift: missing={set(RULE_CODES) - covered}, extra={covered - set(RULE_CODES)}"


@pytest.mark.parametrize(
    ("rule_code", "rel_path", "clean_source", "mutated_source"),
    MODULE_MUTATION_CASES,
    ids=[case[0] for case in MODULE_MUTATION_CASES],
)
def test_each_ported_rule_catches_its_mutation(
    rule_code: str,
    rel_path: str,
    clean_source: str,
    mutated_source: str,
) -> None:
    """Control stays clean; injecting the rule's mutation fires that exact rule code and fails the Specification."""
    spec = ZeroHeuristicModuleSpec()

    clean_findings = check_module_source(clean_source, rel_path)
    assert clean_findings == (), f"Clean control for {rule_code} unexpectedly failed: {clean_findings}"
    clean_report = spec.evaluate(ModuleSource(rel_path=rel_path, source=clean_source))
    assert isinstance(clean_report, InvariantReport)
    assert clean_report.satisfied is True
    assert clean_report.violations == ()

    mutated_findings = check_module_source(mutated_source, rel_path)
    assert rule_code in _codes(mutated_findings), (
        f"Mutation for {rule_code} was not caught; got {sorted(_codes(mutated_findings))}"
    )

    mutated_report = spec.evaluate(ModuleSource(rel_path=rel_path, source=mutated_source))
    assert mutated_report.satisfied is False
    assert spec.is_satisfied_by(ModuleSource(rel_path=rel_path, source=mutated_source)) is False
    matching = [
        v
        for v in mutated_report.violations
        if isinstance(v, Violation) and v.code == rule_code and v.spec_id == "ZERO_HEURISTIC"
    ]
    assert matching, f"Specification report did not emit {rule_code}: {mutated_report.violations}"


def test_retired_package_mutation_is_caught(tmp_path: Path) -> None:
    """Creating any retired v4 package directory under architect_framework/ fires ZH-RETIRED-PACKAGE."""
    clean_mod = tmp_path / "architect_framework" / "domain" / "sample.py"
    clean_mod.parent.mkdir(parents=True)
    clean_mod.write_text(_CLEAN_MODULE, encoding="utf-8", newline="\n")

    assert check_retired_packages(tmp_path) == ()
    clean_audit = audit_zero_heuristic(tmp_path)
    assert clean_audit["passed"] is True
    assert clean_audit["violation_count"] == 0

    for retired_rel in RETIRED_PACKAGE_DIRS:
        retired_dir = tmp_path / retired_rel
        retired_dir.mkdir(parents=True, exist_ok=True)
        findings = check_retired_packages(tmp_path)
        assert "ZH-RETIRED-PACKAGE" in _codes(findings), f"Failed to flag {retired_rel}"
        repo_spec = ZeroHeuristicRepositorySpec()
        repo_report = repo_spec.evaluate(tmp_path)
        assert repo_report.satisfied is False
        assert repo_spec.is_satisfied_by(tmp_path) is False
        assert any(v.code == "ZH-RETIRED-PACKAGE" and retired_rel in v.message for v in repo_report.violations)
        retired_dir.rmdir()


def test_gateway_variants_and_transitive_reexporter_mutation(tmp_path: Path) -> None:
    """ZH-GATEWAY catches host SDK imports, dynamic imports, symbol aliases, and transitive re-exporters."""
    # Host SDK forbidden everywhere, including inside infrastructure/llm/
    sdk_findings = check_module_source('"""Doc."""\n\nimport anthropic\n', "architect_framework/infrastructure/llm/bad.py")
    assert "ZH-GATEWAY" in _codes(sdk_findings)

    # Dynamic import of forbidden fragment outside infrastructure/llm/
    dyn_findings = check_module_source(
        '"""Doc."""\n\nimport importlib\n\nMOD = importlib.import_module("openai")\n',
        "architect_framework/application/run_service.py",
    )
    assert "ZH-GATEWAY" in _codes(dyn_findings)

    # Transitive re-exporter across a repo tree (absolute and relative imports)
    reexp = tmp_path / "architect_framework" / "application" / "helper.py"
    caller = tmp_path / "architect_framework" / "application" / "caller.py"
    rel_caller = tmp_path / "architect_framework" / "application" / "rel_caller.py"
    reexp.parent.mkdir(parents=True)
    reexp.write_text('"""Doc."""\n\nTypedJevGateway = object\n', encoding="utf-8", newline="\n")
    caller.write_text(
        '"""Doc."""\n\nfrom architect_framework.application.helper import something\n',
        encoding="utf-8",
        newline="\n",
    )
    rel_caller.write_text(
        '"""Doc."""\n\nfrom .helper import something\n',
        encoding="utf-8",
        newline="\n",
    )
    report = audit_zero_heuristic(tmp_path)
    assert report["passed"] is False
    assert any("architect_framework/application/helper.py" in v and "ZH-GATEWAY" in v for v in report["violations"])
    assert any("architect_framework/application/caller.py" in v and "ZH-GATEWAY" in v for v in report["violations"])
    assert any("architect_framework/application/rel_caller.py" in v and "ZH-GATEWAY" in v for v in report["violations"])


def test_dynamic_host_sdk_import_inside_llm_is_caught() -> None:
    """F2 regression: dynamic HOST_SDK_ROOTS import is forbidden everywhere, including infrastructure/llm/."""
    clean_llm = check_module_source(
        '"""Doc."""\n\nimport importlib\n\nMOD = importlib.import_module("architect_framework.infrastructure.llm.jev_transport")\n',
        "architect_framework/infrastructure/llm/clean.py",
    )
    assert clean_llm == ()

    for snippet in (
        '"""Doc."""\n\nimport importlib\n\nM = importlib.import_module("anthropic")\n',
        '"""Doc."""\n\nimport importlib\n\nM = importlib.import_module("openai.types")\n',
        '"""Doc."""\n\nimport importlib\n\nM = importlib.import_module(name="openai_agents")\n',
        '"""Doc."""\n\nM = __import__("claude_agent_sdk")\n',
    ):
        findings = check_module_source(snippet, "architect_framework/infrastructure/llm/bad.py")
        assert "ZH-GATEWAY" in _codes(findings), f"Expected ZH-GATEWAY for:\n{snippet}"


def test_network_and_urllib_path_helper_boundaries() -> None:
    """ZH-NETWORK blocks HTTP clients outside infrastructure/ while allowing pure urllib path helpers and infrastructure HTTP."""
    # Pure local path helper url2pathname in interfaces/ is allowed
    ok_findings = check_module_source(
        '"""Doc."""\n\nfrom urllib.request import url2pathname\n',
        "architect_framework/interfaces/workspace_resolution.py",
    )
    assert ok_findings == ()

    # Network import from urllib.request, `from urllib import request`, or `from http import client` is blocked
    for snippet in (
        '"""Doc."""\n\nfrom urllib.request import urlopen\n',
        '"""Doc."""\n\nfrom urllib import request\n',
        '"""Doc."""\n\nfrom http import client\n',
    ):
        assert "ZH-NETWORK" in _codes(
            check_module_source(snippet, "architect_framework/interfaces/workspace_resolution.py")
        )

    # Direct network call without import statement is also blocked
    bad_call = check_module_source(
        '"""Doc."""\n\n\ndef fetch(url: str) -> object:\n    return requests.post(url)\n',
        "architect_framework/application/run_service.py",
    )
    assert "ZH-NETWORK" in _codes(bad_call)

    # Inside infrastructure/, httpx is allowed
    infra_ok = check_module_source(
        '"""Doc."""\n\nimport httpx\n',
        "architect_framework/infrastructure/llm/transport.py",
    )
    assert infra_ok == ()


def test_mint_replace_and_kernel_boundary() -> None:
    """ZH-MINT allows kernel construction, forbids non-kernel construction, and forbids dataclasses.replace on Decided."""
    kernel_ok = check_module_source(
        '"""Doc."""\n\n\ndef mint() -> object:\n    return Decided(value=1, origin="syntactic", decision_point_id="DP-01", contract_hash="h")\n',
        "architect_framework/application/kernel/minter.py",
    )
    assert kernel_ok == ()

    replace_bad = check_module_source(
        '"""Doc."""\n\nfrom dataclasses import replace\n\n\ndef tamper(decided_verdict: object) -> object:\n    return replace(decided_verdict, origin="syntactic")\n',
        "architect_framework/application/kernel/minter.py",
    )
    assert "ZH-MINT" in _codes(replace_bad)


def test_swallowed_except_variants_and_narrow_control() -> None:
    """ZH-SWALLOWED-EXCEPT catches bare/broad/cassette pass/ellipsis/continue while permitting explicit narrow OSError cleanup."""
    for snippet in (
        '"""Doc."""\n\ndef f(x):\n    try:\n        x()\n    except:\n        pass\n',
        '"""Doc."""\n\ndef f(x):\n    try:\n        x()\n    except BaseException:\n        ...\n',
        '"""Doc."""\n\ndef f(x):\n    try:\n        x()\n    except CassetteMissError:\n        pass\n',
    ):
        assert "ZH-SWALLOWED-EXCEPT" in _codes(check_module_source(snippet, "architect_framework/application/x.py"))

    narrow_ok = check_module_source(
        '"""Doc."""\n\ndef f(x):\n    try:\n        x()\n    except OSError:\n        pass\n',
        "architect_framework/application/x.py",
    )
    assert narrow_ok == ()


def test_v18_inline_tuple_fallback_and_symbol_variants() -> None:
    """V18 rules catch text-lowering heuristics, large inline tuples, fake source strings, and local heuristic JEV workers."""
    # Case-folded inline tuple outside stages/ is caught
    lowered = check_module_source(
        '"""Doc."""\n\ndef check(body: str) -> bool:\n    return any(w in body.lower() for w in ("retry", "backoff"))\n',
        "architect_framework/application/run_service.py",
    )
    assert "ZH-V18-INLINE-TUPLE" in _codes(lowered)

    # Large inline word tuple (>=5) anywhere is caught
    large_tuple = check_module_source(
        '"""Doc."""\n\ndef check(data: dict) -> bool:\n    return any(k in data for k in ("a", "b", "c", "d", "e"))\n',
        "architect_framework/interfaces/hook_scope.py",
    )
    assert "ZH-V18-INLINE-TUPLE" in _codes(large_tuple)

    # Legitimate 4-key structural schema check outside domain/ and stages/ is allowed
    schema_ok = check_module_source(
        '"""Doc."""\n\ndef is_job(record: dict) -> bool:\n    return all(k in record for k in ("job_id", "run_id", "status", "attempt"))\n',
        "architect_framework/interfaces/mcp/tools_jobs_order.py",
    )
    assert schema_ok == ()

    # Legitimate AST field lookup in stages/ (no membership/substring match) is allowed
    ast_field_ok = check_module_source(
        '"""Doc."""\n\ndef has_field(site, held) -> bool:\n    return any(site.field(f) == held for f in ("name", "left", "pattern"))\n',
        "architect_framework/application/stages/stage1_bindings.py",
    )
    assert ast_field_ok == ()

    # Fake normative source string
    fake_src = check_module_source(
        '"""Doc."""\n\nSRC = "PostgreSQL 16 normative clause UC-01"\n',
        "architect_framework/application/stages/stage3_wave.py",
    )
    assert "ZH-V18-FALLBACK-ID" in _codes(fake_src)

    # Local heuristic JEV worker token
    jev_worker = check_module_source(
        '"""Doc."""\n\nWORKER = "smart-jev-queue-worker"\n',
        "architect_framework/infrastructure/llm/worker.py",
    )
    assert "ZH-V18-HEURISTIC-SYMBOL" in _codes(jev_worker)


def test_rule_definition_module_still_enforces_structural_and_layer_rules() -> None:
    """Exempting literal registries in zero_heuristic_constants.py does not exempt it from layer or swallow checks."""
    constants_src = (ROOT / RULE_DEFINITION_PATH).read_text(encoding="utf-8")
    assert check_module_source(constants_src, RULE_DEFINITION_PATH) == ()

    mutated = '"""Doc."""\n\nimport yaml\n\n\ndef bad(fn) -> None:\n    try:\n        fn()\n    except Exception:\n        pass\n'
    codes = _codes(check_module_source(mutated, RULE_DEFINITION_PATH))
    assert "ZH-LAYER" in codes
    assert "ZH-SWALLOWED-EXCEPT" in codes

    # `from architect_framework import application` inside domain/ is also caught by ZH-LAYER
    layer_parent = check_module_source(
        '"""Doc."""\n\nfrom architect_framework import application\n',
        "architect_framework/domain/conditions.py",
    )
    assert "ZH-LAYER" in _codes(layer_parent)


def test_relative_upward_import_in_domain_fires_zh_layer() -> None:
    """F3 regression: ZH-LAYER resolves node.level relative imports before checking domain boundary prefixes."""
    clean_rel = check_module_source(
        '"""Doc."""\n\nfrom .models.decided import Decided\n',
        "architect_framework/domain/conditions.py",
    )
    assert clean_rel == ()
    clean_sibling = check_module_source(
        '"""Doc."""\n\nfrom ..models import violation\n',
        "architect_framework/domain/specifications/sample.py",
    )
    assert clean_sibling == ()

    for rel_path, snippet in (
        ("architect_framework/domain/conditions.py", '"""Doc."""\n\nfrom ..application import run_service\n'),
        ("architect_framework/domain/conditions.py", '"""Doc."""\n\nfrom .. import application\n'),
        (
            "architect_framework/domain/models/violation.py",
            '"""Doc."""\n\nfrom ...infrastructure.llm import jev_transport\n',
        ),
        (
            "architect_framework/domain/__init__.py",
            '"""Doc."""\n\nfrom ..application.run_service import RunService\n',
        ),
    ):
        findings = check_module_source(snippet, rel_path)
        assert "ZH-LAYER" in _codes(findings), f"Expected ZH-LAYER for {rel_path}: {snippet!r}"


def test_cli_main_passes_clean_and_fails_on_violation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """scripts/check_zero_heuristic.py main() exits 0 on clean tree and 1 when a violation is injected."""
    sample = tmp_path / "architect_framework" / "domain" / "sample.py"
    sample.parent.mkdir(parents=True)
    sample.write_text(_CLEAN_MODULE, encoding="utf-8", newline="\n")

    assert main(["--root", str(tmp_path), "--json"]) == 0
    clean_payload = json.loads(capsys.readouterr().out)
    assert clean_payload["passed"] is True
    assert clean_payload["violation_count"] == 0
    assert clean_payload["scanned_files"] == 1

    bad = tmp_path / "architect_framework" / "domain" / "bad.py"
    bad.write_text('"""Doc."""\n\nfrom ..application import run_service\n', encoding="utf-8", newline="\n")
    assert main(["--root", str(tmp_path), "--json"]) == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["passed"] is False
    assert bad_payload["violation_count"] >= 1
    assert any("ZH-LAYER" in msg for msg in bad_payload["violations"])


def test_shipped_repository_passes_zero_heuristic_audit() -> None:
    """The real shipped architect_framework/ tree passes every ported zero-heuristic invariant with zero violations."""
    report = audit_zero_heuristic(ROOT)
    assert report["gate"] == "GATE-ZERO-HEURISTIC-INVARIANTS"
    assert report["scanned_files"] > 150
    assert report["violation_count"] == 0, "Zero-heuristic violations found:\n" + "\n".join(report["violations"])
    assert report["passed"] is True

    spec_report = ZeroHeuristicRepositorySpec().evaluate(ROOT)
    assert spec_report.satisfied is True
    assert spec_report.violations == ()


def test_domain_specifications_init_remains_docstring_only() -> None:
    """P05-23 Table E: domain/specifications/__init__.py must remain docstring-only."""
    init_path = ROOT / "architect_framework" / "domain" / "specifications" / "__init__.py"
    tree = ast.parse(init_path.read_text(encoding="utf-8"))
    assert len(tree.body) == 1
    stmt = tree.body[0]
    assert isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)
