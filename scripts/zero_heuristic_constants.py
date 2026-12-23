"""Rule constants for deterministic zero-heuristic invariants (SPEC_13 S13.5, SPEC_15 S15.1, P08-05).

All parameters live here as pure stdlib constants (D-29; no YAML contract).
Every constant is read by `scripts/zero_heuristic_rules.py` or `scripts/check_zero_heuristic.py`.
"""

from __future__ import annotations

RULE_DEFINITION_PATH = "scripts/zero_heuristic_constants.py"
LAZY_IMPORT_PATH = "architect_framework/domain/utils/lazy_import.py"
DECIDED_MODEL_PATH = "architect_framework/domain/models/decided.py"

RULE_CODES: tuple[str, ...] = (
    "ZH-STOPWORD",
    "ZH-ROUTER-LIST",
    "ZH-FLOAT-WEIGHT",
    "ZH-BANNED-IDENT",
    "ZH-BANNED-PARAM",
    "ZH-FALLBACK-INDEX",
    "ZH-GATEWAY",
    "ZH-NETWORK",
    "ZH-MINT",
    "ZH-DECISION-RETURN",
    "ZH-AMBIENT-ENV",
    "ZH-AMBIENT-LITERAL",
    "ZH-TEST-DOUBLE",
    "ZH-SWALLOWED-EXCEPT",
    "ZH-CLASS-SUFFIX",
    "ZH-HOLLOW",
    "ZH-LAYER",
    "ZH-DUMMY-ASSIGN",
    "ZH-IGNORED-RESULT",
    "ZH-DOCSTRING",
    "ZH-SYNTAX",
    "ZH-V18-REGEX",
    "ZH-V18-INLINE-TUPLE",
    "ZH-V18-FALLBACK-ID",
    "ZH-V18-HEURISTIC-SYMBOL",
    "ZH-RETIRED-PACKAGE",
)

RETIRED_PACKAGE_DIRS: tuple[str, ...] = (
    "architect_framework/exporter",
    "architect_framework/linguistics",
    "architect_framework/tools",
    "architect_framework/validation",
    "architect_framework/evaluation",
    "architect_framework/sdd_core",
    "architect_framework/sdd_bridge",
    "architect_framework/phase0_clarifier",
    "architect_framework/phase1_harvester",
    "architect_framework/phase1_tree_solver",
)

ROUTER_FILES: frozenset[str] = frozenset(
    {
        "architect_framework/application/stages/stage0_select.py",
        "architect_framework/application/stages/stage2_solver.py",
        "architect_framework/application/decision_rail.py",
        "architect_framework/application/decision_ladder.py",
    }
)
MAX_ROUTER_STRING_ITEMS = 7

BANNED_NAME_SUBSTRINGS: tuple[str, ...] = ("STOPWORD", "GENERIC_SKILL", "AMBIGUOUS_SINGLE_STEM")
BANNED_PARAMS: frozenset[str] = frozenset({"live_jev", "use_jev", "strict_online"})
BANNED_IDENTIFIERS: frozenset[str] = frozenset(
    {
        "_infer_blinded_verdict",
        "_synthesize_blinded_from_inputs",
        "aff_hits",
        "rej_hits",
        "attested_summary",
        "python_fallback_scorer",
        "select_top_shortlisted",
    }
)
BANNED_FIRST_ITEM_SUBSCRIPTS: frozenset[str] = frozenset({"options", "non_abstain"})

GATEWAY_ALLOWED_PREFIXES: tuple[str, ...] = ("architect_framework/infrastructure/llm/",)
GATEWAY_FORBIDDEN_SYMBOLS: frozenset[str] = frozenset({"TypedJevGateway", "HttpJudge"})
GATEWAY_FORBIDDEN_MODULE_FRAGMENTS: tuple[str, ...] = ("jev_engine", "typed_jev", "judge_http")
HOST_SDK_ROOTS: frozenset[str] = frozenset({"anthropic", "openai", "claude_agent_sdk", "openai_agents"})
DYNAMIC_IMPORT_CALLABLES: frozenset[str] = frozenset({"importlib.import_module", "import_module", "__import__"})

NETWORK_ALLOWED_PREFIXES: tuple[str, ...] = ("architect_framework/infrastructure/",)
NETWORK_CLIENT_MODULES: frozenset[str] = frozenset({"httpx", "requests", "http.client", "aiohttp"})
NETWORK_CLIENT_ROOTS: frozenset[str] = frozenset({"httpx", "requests", "aiohttp"})
URLLIB_PURE_PATH_HELPERS: frozenset[str] = frozenset({"url2pathname", "pathname2url"})
NETWORK_FORBIDDEN_CALLS: frozenset[str] = frozenset(
    {
        "httpx.post",
        "httpx.Client",
        "httpx.AsyncClient",
        "requests.post",
        "requests.get",
        "urllib.request.urlopen",
    }
)

MINT_ALLOWED_PREFIXES: tuple[str, ...] = ("architect_framework/application/kernel/",)
MINT_CONSTRUCTORS: frozenset[str] = frozenset({"Decided", "_MintToken", "MintToken"})
DECISION_ENTRYPOINTS: frozenset[str] = frozenset({"classify_closed_set", "run_task"})
DECIDED_RETURN_MARKER = "Decided["
REPLACE_FORBIDDEN_KEYWORDS: frozenset[str] = frozenset({"origin", "_mint_token", "verifier_report"})

AMBIENT_STRICT_PREFIXES: tuple[str, ...] = (
    "architect_framework/domain/",
    "architect_framework/application/",
    "architect_framework/infrastructure/",
)
AMBIENT_FORBIDDEN_LITERALS: frozenset[str] = frozenset({"pytest", "unittest", "AAF_ENV", "AAF_JEV_TRANSPORT"})
DOMAIN_FORBIDDEN_OS_ATTRS: frozenset[str] = frozenset({"environ", "getenv"})
INNER_FORBIDDEN_SYS_ATTRS: frozenset[str] = frozenset({"modules", "argv"})

TEST_DOUBLE_SYMBOLS: frozenset[str] = frozenset({"ScriptedExecutor", "HostDriver"})
SWALLOWED_EXCEPT_TYPES: frozenset[str] = frozenset(
    {"Exception", "BaseException", "CassetteMissError", "StaleCassetteError"}
)

CLEAN_LAYERS: frozenset[str] = frozenset({"domain", "application", "infrastructure", "interfaces"})
FORBIDDEN_CLASS_SUFFIX = "Mixin"
HOLLOW_CLASS_SUFFIXES: tuple[str, ...] = ("Service", "Builder", "Handler", "Gate", "Director")
HOLLOW_EXEMPT_BASES: frozenset[str] = frozenset(
    {"Protocol", "ABC", "Exception", "RuntimeError", "ValueError", "KeyError", "Enum"}
)
DOMAIN_FORBIDDEN_IMPORT_PREFIXES: tuple[str, ...] = (
    "architect_framework.application",
    "architect_framework.infrastructure",
    "architect_framework.interfaces",
    "architect_framework.console",
    "architect_framework.launcher",
)
DOMAIN_FORBIDDEN_THIRD_PARTY: frozenset[str] = frozenset({"yaml", "httpx", "markdown_it"})
IGNORED_RESULT_METHODS: frozenset[str] = frozenset({"evaluate", "is_satisfied_by"})

V18_REGEX_CALLS: frozenset[str] = frozenset({"re.compile", "re.search", "re.match", "re.finditer", "re.sub"})
V18_FORBIDDEN_REGEX_TOKENS: tuple[str, ...] = (
    "retry|backoff|circuit",
    "throughput|qps|rps|tps",
    r"explicitly\s+reject",
    "`[^`]+`",
)
V18_INLINE_TUPLE_STRICT_PREFIXES: tuple[str, ...] = (
    "architect_framework/domain/",
    "architect_framework/application/stages/",
)
V18_INLINE_TUPLE_ANYWHERE_MIN = 5
V18_TEXT_FOLD_METHODS: frozenset[str] = frozenset({"lower", "upper", "casefold"})
V18_FAKE_FALLBACK_IDS: frozenset[str] = frozenset({"REQ-CORE-001", "ENT-CORE-001", "NFR-PERF-001"})
V18_FAKE_SOURCE_STRING = "PostgreSQL 16 normative clause"
V18_HEURISTIC_TOKENS: tuple[str, ...] = (
    "candidate_system_names",
    "_evaluate_queued_packet_with_worker",
    "smart-jev-queue-worker",
)
