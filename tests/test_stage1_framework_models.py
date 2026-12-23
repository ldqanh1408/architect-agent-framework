"""Framework models as data on CodeGraph bindings and ast-grep-py literal rules (P06-66, SPEC_25 S25.62, S03.1).

The harness runs the 17 cases of S25.62 section 6 with the synthetic framework ``acme``, which exists only here: no real
framework model ships with this task. The code index is a fake built from each fixture's ``index`` entry in
``tests/fixtures/corpus/frameworks/<family>/expected.json``; ``RealCodeGraphBindingTests`` runs the same fixtures
through the real binary named by ``AAF_CODEGRAPH_BIN`` and skips with a reason when it is absent.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unittest
from pathlib import Path
from typing import Any, Sequence

from architect_framework.application.ports import CodeFile, CodeIndexResult, CodeNode, CodeRef
from architect_framework.application.stages import stage1_parsers
from architect_framework.application.stages.stage1_bindings import (
    ModelItem,
    apply_framework_items,
    framework_items,
    join_path,
)
from architect_framework.application.stages.stage1_models import (
    DERIVATIONS,
    Binding,
    Emit,
    FrameworkModel,
    ModelError,
    Prefix,
)
from architect_framework.application.stages.stage1_parsers import ParserRegistry
from architect_framework.application.stages.stage1_parsers_base import (
    AUTHORIZATION,
    INBOUND_PORT,
    OUTBOUND_CALL,
    ParsedItem,
)
from architect_framework.application.evidence_vocabulary import EVIDENCE_KINDS
from tests.framework_model_docs import DOCS, OFFICIAL_HOSTS, doc_problems, real_models

ROOT = Path(__file__).resolve().parents[1]
STAGES = ROOT / "architect_framework" / "application" / "stages"
FRAMEWORKS = ROOT / "tests" / "fixtures" / "corpus" / "frameworks"
ACME = FRAMEWORKS / "acme"
BACKEND_CALL = "backend_call"
JS = frozenset({"javascript", "typescript"})
JAVA = frozenset({"java"})
JAVA_BINDING = Binding(imports=("com.acme.web",), superclasses=("AcmeController",))
JS_BINDING = Binding(imports=("acme",), factories=("acme", "acme.router"))


def _java_method(annotation: dict[str, Any]) -> dict[str, Any]:
    return {"rule": {"kind": "method_declaration", "has": {"kind": "modifiers", "has": annotation}}}


def _java_marker(name: str) -> dict[str, Any]:
    return {"kind": "marker_annotation", "regex": f"^@{name}$"}


# The synthetic family. Each model is one row of data; the engine has no branch for it.
ACME_ROUTE_JS = FrameworkModel(
    model_id="acme.route.js",
    framework="acme",
    languages=JS,
    binding=JS_BINDING,
    rule={"rule": {"pattern": "$R.$M($P, $$$)"}, "constraints": {"M": {"regex": "^(get|post)$"}}},
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="P", verb_capture="M"),
    derivation=("verb_table", "path_join"),
    doc_key="acme.routing",
    required=("P",),
    receiver="R",
    prefix=Prefix(
        rules=(
            {"rule": {"pattern": "const $R = acme.router($PREFIX)"}},  # a receiver's factory
            {"rule": {"pattern": "$G.group($PREFIX, $$$)"}},  # an enclosing block
        ),
        receiver="R",
    ),
    verb_table={"get": "GET", "post": "POST"},
)
ACME_CLIENT_JS = FrameworkModel(
    model_id="acme.client.js",
    framework="acme",
    languages=JS,
    binding=Binding(imports=("acme",), factories=("acme.client",)),
    rule={"rule": {"pattern": "$C.fetch($U)"}},
    emit=Emit(
        kind="client_call",
        name="{path}",
        path="U",
        url=True,
        absolute_tokens=(OUTBOUND_CALL,),
        relative_tokens=(BACKEND_CALL,),
    ),
    derivation=("verbatim", "template_path"),
    doc_key="acme.client",
    required=("U",),
    receiver="C",
)
ACME_AUTH_CHAIN_JS = FrameworkModel(
    model_id="acme.auth_chain.js",
    framework="acme",
    languages=JS,
    binding=Binding(imports=("acme",)),
    rule={"rule": {"pattern": "$X.auth()"}},
    emit=Emit(kind="augment", augment=(AUTHORIZATION,)),
    doc_key="acme.auth",
)
ACME_ROUTE_GO = FrameworkModel(
    model_id="acme.route.go",
    framework="acme",
    languages=frozenset({"go"}),
    binding=Binding(imports=("github.com/acme/acme",), factories=("acme.New",), types=("acme.Engine",)),
    rule={"rule": {"pattern": "$R.$M($P, $$$)"}, "constraints": {"M": {"regex": "^(GET|POST)$"}}},
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="P", verb_capture="M"),
    derivation=("verbatim",),
    doc_key="acme.routing",
    required=("P",),
    receiver="R",
)
ACME_FILE_ROUTE = FrameworkModel(
    model_id="acme.file_route",
    framework="acme",
    languages=frozenset({"typescript"}),
    binding=Binding(path_globs=("app/*/route.ts",)),
    rule={
        "rule": {
            "kind": "function_declaration",
            "has": {"field": "name", "pattern": "$V"},
            "inside": {"kind": "export_statement"},
        },
        "constraints": {"V": {"regex": "^(GET|POST)$"}},
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), verb_capture="V", declaration="V"),
    derivation=("file_route",),
    doc_key="acme.file_routes",
    file_root="app",
)
ACME_ROUTE_JAVA = FrameworkModel(
    model_id="acme.route.java",
    framework="acme",
    languages=JAVA,
    binding=JAVA_BINDING,
    rule=_java_method({"pattern": "@Get($P)"}),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="P", verb="GET"),
    derivation=("verbatim", "path_join"),
    doc_key="acme.routing",
    required=("P",),
    prefix=Prefix(
        rules=(
            {"rule": {"kind": "class_declaration", "has": {"kind": "modifiers", "has": {"pattern": "@Path($PREFIX)"}}}},
        ),
        reset_markers=("~/",),
    ),
)
ACME_AUTH_JAVA = FrameworkModel(
    model_id="acme.auth.java",
    framework="acme",
    languages=JAVA,
    binding=JAVA_BINDING,
    rule={"rule": {"kind": "class_declaration", "has": {"kind": "modifiers", "has": _java_marker("Authenticated")}}},
    emit=Emit(kind="augment", augment=(AUTHORIZATION,)),
    doc_key="acme.auth",
)
ACME_PUBLIC_JAVA = FrameworkModel(
    model_id="acme.public.java",
    framework="acme",
    languages=JAVA,
    binding=JAVA_BINDING,
    rule=_java_method(_java_marker("Public")),
    emit=Emit(kind="augment", augment_remove=(AUTHORIZATION,)),
    doc_key="acme.auth",
)
ACME_MODELS: tuple[FrameworkModel, ...] = (
    ACME_ROUTE_JS,
    ACME_CLIENT_JS,
    ACME_AUTH_CHAIN_JS,
    ACME_ROUTE_GO,
    ACME_FILE_ROUTE,
    ACME_ROUTE_JAVA,
    ACME_AUTH_JAVA,
    ACME_PUBLIC_JAVA,
)
FAMILIES = {"acme": ACME_MODELS}
# The synthetic family's documentation, on a reserved host: it shows the check, not a real page.
ACME_DOCS = {m.doc_key: f"https://docs.acme.example/{m.doc_key}" for m in ACME_MODELS}
ACME_HOSTS = {"acme": ("docs.acme.example",)}


def _expected(family: str) -> dict[str, dict[str, Any]]:
    return json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def fake_index(target: str, index: dict[str, Any]) -> CodeIndexResult:
    """A code index read of ``target`` with the imports, references and symbols of a fixture's ``index`` entry."""
    language = str(index["language"])
    nodes = [
        CodeNode(f"imp{i}", "import", name, name, target, language, 1, 1)
        for i, name in enumerate(index.get("imports", []))
    ]
    nodes += [
        CodeNode(f"sym{i}", kind, name, name, target, language, start, end)
        for i, (name, kind, start, end) in enumerate(index.get("symbols", []))
    ]
    refs = tuple(CodeRef("file", name, kind, line, target) for name, kind, line in index.get("refs", []))
    return CodeIndexResult(
        available=True,
        binary="fake",
        version="1.6.5",
        files=(CodeFile(target, language, len(nodes) + 1, ""),),
        nodes=tuple(nodes),
        unresolved_refs=refs,
    )


def _fixture(name: str, family: str = "acme") -> tuple[str, str, CodeIndexResult]:
    spec = _expected(family)[name]
    target = str(spec.get("target_path", name))
    return target, (FRAMEWORKS / family / name).read_text(encoding="utf-8"), fake_index(target, spec["index"])


def _run(name: str, models: Sequence[FrameworkModel] = ACME_MODELS) -> list[ModelItem]:
    target, text, result = _fixture(name)
    return framework_items(result, target, text, models)


def _named(found: Sequence[ModelItem]) -> dict[str, ParsedItem]:
    return {m.item.name: m.item for m in found}


def _row(item: ParsedItem) -> dict[str, Any]:
    return {
        "kind": item.kind,
        "name": item.name,
        "line_start": item.line_start,
        "line_end": item.line_end,
        "tokens": list(item.tokens),
        "members": list(item.members),
        "undecided": bool(item.undecided_reason),
    }


def _sha(text: str, start: int, end: int) -> str:
    return hashlib.sha256("\n".join(text.split("\n")[start - 1 : end]).encode("utf-8")).hexdigest()


class FrameworkModelHarnessTests(unittest.TestCase):
    def test_case01_import_and_factory_binding_decides_the_route(self) -> None:
        (found,) = _run("routes.js")
        item = found.item
        self.assertEqual(found.model_id, "acme.route.js")
        self.assertEqual(
            (item.kind, item.name, item.line_start, item.tokens, item.undecided_reason),
            ("endpoint", "GET /x", 3, (INBOUND_PORT,), ""),
        )

    def test_case02_same_call_shape_without_the_framework_import_yields_nothing(self) -> None:
        self.assertEqual(_run("msw.js"), [])

    def test_case03_unbound_receiver_is_undecided_with_candidate_tokens(self) -> None:
        (found,) = _run("unbound.js")
        self.assertEqual((found.item.name, found.item.tokens), ("GET /y", (INBOUND_PORT,)))
        self.assertIn("receiver `r` is not bound", found.item.undecided_reason)

    def test_case04_non_literal_argument_is_undecided_with_a_reason(self) -> None:
        found = _named(_run("dynamic.js"))
        dynamic = next(i for n, i in found.items() if "base" in n)
        self.assertIn('P is not a literal: base + "/z"', dynamic.undecided_reason)
        self.assertEqual(dynamic.tokens, (INBOUND_PORT,))
        named_constant = next(i for n, i in found.items() if "Paths.ORDERS" in n)
        self.assertIn("P is not a literal: Paths.ORDERS", named_constant.undecided_reason)
        self.assertEqual(found["GET /a/b"].undecided_reason, "")  # + of literal strings is a literal

    def test_case05_type_binding_decides_a_go_route(self) -> None:
        (found,) = _run("engine.go")
        self.assertEqual(
            (found.item.name, found.item.tokens, found.item.undecided_reason), ("GET /x", (INBOUND_PORT,), "")
        )
        self.assertEqual(_run("lookalike.go"), [])  # github.com/acme/acmex is not github.com/acme/acme

    def test_case06_path_binding_derives_the_route_from_the_file(self) -> None:
        (found,) = _run("route.ts")
        self.assertEqual((found.item.name, found.declaration, found.item.undecided_reason), ("GET /x", "GET", ""))
        self.assertEqual(_run("lib_route.ts"), [])

    def test_case07_same_file_prefixes_join_with_exactly_one_slash(self) -> None:
        js = _named(_run("prefix.js"))
        self.assertEqual(set(js), {"GET /api/x", "GET /g/y"})  # receiver factory, enclosing block
        java = _named(_run("Prefix.java"))
        self.assertIn("GET /api/x", java)  # class annotation
        self.assertTrue(all("//" not in name for name in [*js, *java]))
        self.assertEqual(join_path(["/api/", "/v1/", "/x/"]), "/api/v1/x")

    def test_case08_model_item_replaces_the_generic_item_of_the_same_declaration(self) -> None:
        target, text, result = _fixture("route.ts")
        # P06-67 registers real models by default; the generic side of this case is a registry with none.
        generic = ParserRegistry(code_index_result=result, models=()).for_path(target)
        modelled = ParserRegistry(code_index_result=result, models=ACME_MODELS).for_path(target)
        assert generic is not None and modelled is not None
        before = generic.parse(target, text)
        self.assertTrue(any(i.name == "GET" and i.line_start == 1 for i in before), before)
        after = modelled.parse(target, text)
        self.assertEqual([(i.kind, i.name) for i in after if i.line_start == 1], [("endpoint", "GET /x")])

        target, text, result = _fixture("Prefix.java")
        after = ParserRegistry(code_index_result=result, models=ACME_MODELS).for_path(target).parse(target, text)  # type: ignore[union-attr]
        self.assertEqual(
            [(i.kind, i.name) for i in after],
            [
                ("import", "com.acme.web.Get"),
                ("class", "Orders"),
                ("endpoint", "GET /api/x"),
                ("endpoint", "GET /health"),
            ],
        )
        duplicate = framework_items(result, target, text, ACME_MODELS)
        self.assertEqual(apply_framework_items(after, duplicate), after)  # applied twice, nothing is duplicated

    def test_case09_the_schema_is_closed(self) -> None:
        self.assertEqual(
            DERIVATIONS,
            {
                "verbatim",
                "path_join",
                "verb_table",
                "file_route",
                "token_replacement",
                "documented_default",
                "pattern_split",
                "template_path",
            },
        )
        base = dict(
            model_id="m",
            framework="acme",
            languages=JS,
            binding=Binding(imports=("acme",)),
            rule={"rule": {"pattern": "$X"}},
            doc_key="k",
        )
        emit = Emit(kind="endpoint", name="{path}", path="P", tokens=(INBOUND_PORT,))
        with self.assertRaisesRegex(ModelError, "closed set"):
            FrameworkModel(**base, emit=emit, required=("P",), derivation=("pluralise",))  # type: ignore[arg-type]
        with self.assertRaisesRegex(ModelError, "EVIDENCE_KINDS"):
            Emit(kind="endpoint", name="{path}", tokens=("route_word",))
        with self.assertRaisesRegex(ModelError, "verb_table"):
            FrameworkModel(**base, emit=emit, required=("P",), derivation=("verb_table",))  # type: ignore[arg-type]
        with self.assertRaisesRegex(ModelError, "verb_table"):
            FrameworkModel(**base, emit=emit, required=("P",), verb_table={"get": "GET"})  # type: ignore[arg-type]
        with self.assertRaisesRegex(ModelError, "at least one"):
            Binding(factories=("acme",))
        with self.assertRaisesRegex(ModelError, "C# only"):
            FrameworkModel(
                **{**base, "binding": Binding(implicit_types=("WebApplication",))}, emit=emit, required=("P",)
            )  # type: ignore[arg-type]
        with self.assertRaisesRegex(ModelError, "placeholders"):
            FrameworkModel(**base, emit=Emit(kind="endpoint", name="{plural}"))  # type: ignore[arg-type]
        with self.assertRaisesRegex(ModelError, "not an address"):
            FrameworkModel(**{**base, "doc_key": "https://x"}, emit=emit, required=("P",))  # type: ignore[arg-type]
        for model in ACME_MODELS:
            self.assertTrue(set(model.derivation) <= DERIVATIONS, model.model_id)
            emitted = {
                *model.emit.tokens,
                *model.emit.absolute_tokens,
                *model.emit.relative_tokens,
                *model.emit.augment,
            }
            self.assertTrue(emitted <= EVIDENCE_KINDS, model.model_id)
        self.assertEqual(dict(ACME_ROUTE_JS.verb_table), {"get": "GET", "post": "POST"})

    def test_case09_remaining_derivations_and_no_inflection(self) -> None:
        text = (
            'import acme from "acme";\nconst app = acme();\napp.on("GET /Orders/:id");\napp.on("BAD");\napp.mount();\n'
        )
        result = fake_index("src/on.js", {"language": "javascript", "imports": ["acme"]})
        on = FrameworkModel(
            model_id="acme.on.js",
            framework="acme",
            languages=JS,
            binding=Binding(imports=("acme",)),
            rule={"rule": {"any": [{"pattern": "$R.on($S)"}, {"pattern": "$R.mount()"}]}},
            emit=Emit(kind="endpoint", name="{VERB} {path}", tokens=(INBOUND_PORT,), path="PATH"),
            derivation=("pattern_split", "token_replacement", "documented_default"),
            doc_key="acme.on",
            required=("S",),
            split=("S", " ", ("VERB", "PATH")),
            replacements=((r":(\w+)", r"{\1}"),),
            defaults={"S": "GET /"},
        )
        names = {m.item.name: m.item.undecided_reason for m in framework_items(result, "src/on.js", text, [on])}
        # pattern_split names the parts; token_replacement rewrites :id; the documented default fills mount(); case kept.
        self.assertEqual(names["GET /Orders/{id}"], "")
        self.assertEqual(names["GET /"], "")
        self.assertIn("does not split", next(r for n, r in names.items() if n.startswith("BAD")))

    def test_case10_every_doc_key_is_https_on_an_official_host(self) -> None:
        self.assertEqual(doc_problems(real_models()), [])
        self.assertTrue(all(u.startswith("https://") for u in DOCS.values()))
        self.assertTrue(set(OFFICIAL_HOSTS) >= {m.framework for m in real_models()})
        self.assertEqual(doc_problems(ACME_MODELS, ACME_DOCS, ACME_HOSTS), [])
        plain = {**ACME_DOCS, "acme.routing": "http://docs.acme.example/r"}
        foreign = {**ACME_DOCS, "acme.routing": "https://blog.example/r"}
        self.assertTrue(any("not https" in p for p in doc_problems(ACME_MODELS, plain, ACME_HOSTS)))
        self.assertTrue(any("not an official host" in p for p in doc_problems(ACME_MODELS, foreign, ACME_HOSTS)))
        self.assertTrue(any("not in DOCS" in p for p in doc_problems(ACME_MODELS, {}, ACME_HOSTS)))

    def test_case11_every_model_has_a_positive_and_a_negative_fixture(self) -> None:
        real = real_models()
        print(f"real framework models: {len(real)}")
        self.assertEqual(set(stage1_parsers.FRAMEWORK_MODELS), set(real))  # every family is registered with the parsers
        for family, models in {**FAMILIES, **_real_families()}.items():
            self.assertEqual(_coverage_gaps(family, models), [], family)

    def test_case12_no_address_in_shipped_model_or_binding_code(self) -> None:
        shipped = [*STAGES.glob("stage1_models*.py"), STAGES / "stage1_bindings.py"]
        pattern = re.compile(r"https?://")
        hits = [
            f"{p.name}:{n}"
            for p in shipped
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if pattern.search(line)
        ]
        self.assertEqual(hits, [])

    def test_case13_every_framework_fixture_matches_its_expected_items(self) -> None:
        families = sorted(p.parent.name for p in FRAMEWORKS.glob("*/expected.json"))
        self.assertIn("acme", families)
        for family in families:
            expected = _expected(family)
            on_disk = {p.name for p in (FRAMEWORKS / family).iterdir() if p.is_file() and p.name != "expected.json"}
            self.assertEqual(set(expected), on_disk, family)
            models = (*_background_models(family), *{**FAMILIES, **_real_families()}[family])
            for name, spec in sorted(expected.items()):
                target = str(spec.get("target_path", name))
                text = (FRAMEWORKS / family / name).read_text(encoding="utf-8")
                found = framework_items(fake_index(target, spec["index"]), target, text, models)
                self.assertEqual([_row(m.item) for m in found], spec["items"], name)
                for m in found:
                    self.assertEqual(m.item.file, target, name)
                    self.assertEqual(m.item.sha256, _sha(text, m.item.line_start, m.item.line_end), name)

    def test_case14_template_path_and_url_shape_choose_the_tokens(self) -> None:
        found = _named(_run("client.js"))
        self.assertEqual((found["/orders"].tokens, found["/orders"].undecided_reason), ((BACKEND_CALL,), ""))
        absolute = found["https://api.example.com/o"]
        self.assertEqual((absolute.tokens, absolute.undecided_reason), ((OUTBOUND_CALL,), ""))
        self.assertEqual((found["/o/{id}"].tokens, found["/o/{id}"].undecided_reason), ((BACKEND_CALL,), ""))
        leading = next(i for n, i in found.items() if "base" in n)
        self.assertIn("U is not a literal", leading.undecided_reason)
        self.assertEqual(set(leading.tokens), {OUTBOUND_CALL, BACKEND_CALL})

    def test_case15_reset_marker_drops_the_class_prefix(self) -> None:
        found = _named(_run("Prefix.java"))
        self.assertEqual(set(found), {"GET /api/x", "GET /health"})
        self.assertEqual(join_path(["/api", "~/health"], ("~/",)), "/health")

    def test_case16_any_of_binding_imports_or_superclass(self) -> None:
        self.assertEqual(set(_named(_run("Prefix.java"))), {"GET /api/x", "GET /health"})  # bound by import
        inherited = _run("Inherited.java")  # bound by superclass, in the extending class only
        self.assertEqual([(m.item.name, m.item.line_start) for m in inherited], [("GET /x", 4)])
        self.assertEqual(_run("Plain.java"), [])  # neither

    def test_case17_augment_on_class_and_call_chain_and_remove_on_method(self) -> None:
        java = _named(_run("Secured.java"))
        self.assertEqual(java["GET /s"].tokens, (INBOUND_PORT, AUTHORIZATION))
        self.assertEqual(java["GET /p"].tokens, (INBOUND_PORT,))
        chain = _named(_run("chain.js"))
        self.assertEqual(chain["GET /s"].tokens, (INBOUND_PORT, AUTHORIZATION))
        self.assertEqual(chain["GET /p"].tokens, (INBOUND_PORT,))


def _real_families() -> dict[str, tuple[FrameworkModel, ...]]:
    families: dict[str, list[FrameworkModel]] = {}
    for model in real_models():
        families.setdefault(model.framework, []).append(model)
    return {k: tuple(v) for k, v in families.items()}


def _background_models(family: str) -> tuple[FrameworkModel, ...]:
    if family != "auth":
        return ()
    return tuple(m for k, ms in _real_families().items() if k.startswith("web_") for m in ms)


def _coverage_gaps(family: str, models: Sequence[FrameworkModel]) -> list[str]:
    """Models of ``family`` without a fixture whose items they change and one listed ``negative_for`` them that they
    leave unchanged (a model counts in a fixture when the items with it differ from the items without it)."""
    path = FRAMEWORKS / family / "expected.json"
    if not path.is_file():
        return [f"{family}: no fixtures"]
    positive: set[str] = set()
    negative: set[str] = set()
    background = _background_models(family)
    active = (*background, *models)
    for name, spec in _expected(family).items():
        target = str(spec.get("target_path", name))
        text = (FRAMEWORKS / family / name).read_text(encoding="utf-8")
        result = fake_index(target, spec["index"])
        all_items = framework_items(result, target, text, active)
        found = {
            m.model_id
            for m in models
            if framework_items(result, target, text, (*background, *(o for o in models if o is not m))) != all_items
        }
        positive |= found
        negative |= {m for m in spec.get("negative_for", []) if m not in found}
    ids = {m.model_id for m in models}
    return sorted(f"{m}: no positive fixture" for m in ids - positive) + sorted(
        f"{m}: no negative fixture" for m in ids - negative
    )


class RealCodeGraphBindingTests(unittest.TestCase):
    """The fixtures through the real CodeGraph: its import nodes and references bind as the fake index does."""

    @classmethod
    def setUpClass(cls) -> None:
        if not os.environ.get("AAF_CODEGRAPH_BIN", "").strip():
            raise unittest.SkipTest("AAF_CODEGRAPH_BIN is not set")
        from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter

        if not CodeGraphAdapter().probe(None).available:
            raise unittest.SkipTest("AAF_CODEGRAPH_BIN does not run CodeGraph 1.6.5")
        cls.adapter = CodeGraphAdapter()

    def test_real_index_binds_like_the_fake(self) -> None:
        for name, spec in sorted(_expected("acme").items()):
            target = str(spec.get("target_path", name))
            text = (ACME / name).read_text(encoding="utf-8")
            result = self.adapter.index_text(target, text)
            self.assertTrue(result.available, result.error)
            found = framework_items(result, target, text, ACME_MODELS)
            self.assertEqual([_row(m.item) for m in found], spec["items"], name)


if __name__ == "__main__":
    unittest.main()
