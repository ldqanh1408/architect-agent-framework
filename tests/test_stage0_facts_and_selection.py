"""Stage 0 facts, frame-declared selection and the evidence checks on a reviewer's ranking (task M2-02, tier T1)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Sequence

import architect_framework  # noqa: F401  (binds the contract repository)
from architect_framework.application.ports import CODE_INDEX_LANGUAGE_BY_SUFFIX, CodeFile, CodeIndexResult, CodeNode
from architect_framework.application.stages.stage0_evidence import ranking_problems
from architect_framework.application.stages.stage0_facts import Fact, FactExtractor
from architect_framework.application.stages.stage0_select import SelectionPolicy, rank, rule_choice
from tests.corpus import load_corpus, materialize

POLICY = SelectionPolicy(minimum_evidence_kinds=2, minimum_margin=1)
# What CodeGraph reports for the corpus files the tests below read imports from (P06-56): file -> import node names.
CORPUS_IMPORTS = {
    "dags/nightly_orders.py": ("python", ["airflow", "airflow.operators.python", "datetime", "pipeline.extract"]),
    "invoicer/consumer.py": ("python", ["kafka"]),
    "payments/consumer.py": ("python", ["kafka"]),
}


class FakeCodeIndex:
    """A ``CodeIndexPort`` that reports ``imports[path] = (language, names)`` for the files it is asked to index."""

    def __init__(self, imports: dict[str, tuple[str, list[str]]] | None = None, available: bool = True) -> None:
        self.imports, self.available, self.calls = imports or {}, available, []

    def probe(self, workspace_root: Any = None) -> CodeIndexResult:
        return CodeIndexResult(self.available)

    def index_text(self, rel_path: str, text: str) -> CodeIndexResult:
        raise AssertionError("Stage 0 indexes the workspace once")

    def index_workspace(self, workspace_root: Any, rel_paths: Sequence[str], mirror_dir: Any = None) -> CodeIndexResult:
        self.calls.append(list(rel_paths))
        if not self.available:
            return CodeIndexResult(False, "codegraph binary not found")
        files, nodes = [], []
        for path in rel_paths:
            language, names = self.imports.get(path, (CODE_INDEX_LANGUAGE_BY_SUFFIX[Path(path).suffix], []))
            files.append(CodeFile(path, language, len(names) + 1, ""))
            nodes.extend(CodeNode(f"i:{path}:{n}", "import", name, name, path, language, n, n) for n, name in enumerate(names, 1))
        return CodeIndexResult(True, "", "codegraph", "1.6.5", tuple(files), tuple(nodes))


def facts_for(project_id: str, goal: str = "") -> list[Fact]:
    project = next(p for p in load_corpus() if p.id == project_id)
    rels = sorted(f.relative_to(project.source).as_posix() for f in project.source.rglob("*") if f.is_file())
    return FactExtractor(project.source, code_index=FakeCodeIndex(CORPUS_IMPORTS)).extract(rels, goal or project.goal)


def values(facts: list[Fact], kind: str) -> set[str]:
    return {f.value for f in facts if f.kind == kind}


def frame(skill: str, *conditions: dict[str, Any]) -> dict[str, Any]:
    return {"skill_id": skill, "role": skill, "selection": {"conditions": list(conditions)}}


class FactTests(unittest.TestCase):
    def test_manifests_imports_resources_and_schema_objects_become_typed_facts(self) -> None:
        pipeline = facts_for("data_pipeline")
        self.assertIn("airflow", values(pipeline, "import"))
        self.assertLessEqual({"sql:table", "sql:view"}, values(pipeline, "schema_object"))
        self.assertLessEqual(
            {"aws_vpc", "aws_db_instance", "terraform:module"}, values(facts_for("terraform_infra"), "infra_resource")
        )
        self.assertIn("mlflow", values(facts_for("ml_serving"), "dependency"))
        self.assertIn("react", values(facts_for("monorepo_shop"), "dependency"))
        self.assertIn("kotlin", values(facts_for("mobile_app"), "language"))

    def test_every_fact_names_the_file_and_line_it_came_from(self) -> None:
        for project in load_corpus():
            for fact in facts_for(project.id):
                if fact.kind != "goal":
                    self.assertTrue(fact.path and fact.line >= 1, (project.id, fact))

    def test_a_malformed_manifest_is_reported_not_swallowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "package.json").write_text("{not json", encoding="utf-8")
            facts = FactExtractor(tmp).extract(["package.json"])
        self.assertIn("unparsed:JSONDecodeError", values(facts, "file_role"))

    def test_a_project_with_no_structure_has_no_dependency_or_resource_facts(self) -> None:
        facts = facts_for("conflicting_mixed")
        self.assertFalse(values(facts, "dependency") | values(facts, "infra_resource") | values(facts, "schema_object"))

    def test_python_2_and_latin_1_files_yield_their_imports(self) -> None:
        port = FakeCodeIndex({"legacy.py": ("python", ["httpx"]), "latin.py": ("python", ["httpx"])})
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "legacy.py").write_text("import httpx\nprint 'hello'\n", encoding="utf-8")
            (Path(tmp) / "latin.py").write_bytes("# caf\xe9\nimport httpx\n".encode("latin-1"))
            facts = FactExtractor(tmp, code_index=port).extract(["legacy.py", "latin.py", "README.md"])
        self.assertEqual([f.path for f in facts if f.kind == "import"], ["latin.py"])  # one fact per value
        self.assertIn("httpx", values(facts, "import"))
        self.assertNotIn("imports_unread", values(facts, "file_role"))
        self.assertEqual(port.calls, [["latin.py", "legacy.py"]])  # one index of the code files only

    def test_an_unavailable_code_index_leaves_imports_unread(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "app.py").write_text("import httpx\n", encoding="utf-8")
            facts = FactExtractor(tmp, code_index=FakeCodeIndex(available=False)).extract(["app.py"])
        self.assertIn("imports_unread", values(facts, "file_role"))
        self.assertEqual(values(facts, "import"), set())

    def test_a_vue_file_has_its_imports_read(self) -> None:
        port = FakeCodeIndex({"src/App.vue": ("vue", ["axios", "vue"]), "src/main.js": ("javascript", ["vue"])})
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "src").mkdir()
            (Path(tmp) / "src" / "App.vue").write_text("<script>\nimport axios from 'axios'\n</script>\n", encoding="utf-8")
            (Path(tmp) / "src" / "main.js").write_text("import { createApp } from 'vue'\n", encoding="utf-8")
            facts = FactExtractor(tmp, code_index=port).extract(["src/App.vue", "src/main.js"])
        self.assertEqual(values(facts, "import"), {"axios", "vue"})
        self.assertNotIn("imports_unread", values(facts, "file_role"))

    def test_the_old_import_readers_are_gone(self) -> None:
        stage0 = (STAGES / "stage0_facts.py").read_text(encoding="utf-8")
        for name in ("LANGUAGE_IMPORTS", "_python_imports", "_script_imports", "_jvm_imports", "import ast"):
            self.assertNotIn(name, stage0)

    @unittest.skipUnless(os.environ.get("AAF_CODEGRAPH_BIN"), "set AAF_CODEGRAPH_BIN to run against the real binary")
    def test_the_real_code_index_reads_python_2_latin_1_vue_and_go_imports(self) -> None:
        from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter

        go = 'package main\n\nimport (\n  // c\n  g "github.com/gin-gonic/gin/binding"\n)\n'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "legacy.py").write_text("import httpx\nprint 'hello'\n", encoding="utf-8")
            (root / "latin.py").write_bytes("# caf\xe9\nimport requests\n".encode("latin-1"))
            (root / "App.vue").write_text("<template><div/></template>\n<script>\nimport axios from 'axios'\n</script>\n", encoding="utf-8")
            (root / "main.go").write_text(go, encoding="utf-8")
            (root / "db.ts").write_text("export async function f() { return import('pg') }\n", encoding="utf-8")
            facts = FactExtractor(root, code_index=CodeGraphAdapter()).extract(["legacy.py", "latin.py", "App.vue", "main.go"])
            dynamic = FactExtractor(root, code_index=CodeGraphAdapter()).extract(["db.ts"])
        self.assertLessEqual({"httpx", "requests", "axios", "github.com/gin-gonic/gin/binding"}, values(facts, "import"))
        self.assertNotIn("imports_unread", values(facts, "file_role"))
        self.assertIn("imports_unread", values(dynamic, "file_role"))

    def test_changing_the_vocabulary_changes_the_roles_with_no_code_edit(self) -> None:
        class Repo:
            def load_file(self, name: str) -> dict:
                vocabulary = {"names": {"Makefile": {"role": "build_script"}}, "suffixes": {}, "test_directories": []}
                return {"fact_vocabulary": vocabulary}

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Makefile").write_text("all:\n", encoding="utf-8")
            facts = FactExtractor(tmp, Repo()).extract(["Makefile"])
        self.assertEqual(values(facts, "file_role"), {"build_script"})


def manifest_facts(files: dict[str, str]) -> list[Fact]:
    """The facts of a temporary project holding ``files`` (relative path -> text), with no code to index."""
    with tempfile.TemporaryDirectory() as tmp:
        for rel, text in files.items():
            (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / rel).write_text(text, encoding="utf-8")
        return FactExtractor(tmp, code_index=FakeCodeIndex()).extract(list(files))


_REQUIREMENTS = (
    "Flask-SQLAlchemy>=3\n"
    "psycopg2-binary==2.9 --hash=sha256:0123456789abcdef\n"
    'requests[socks]; python_version>"3.8"\n'
    "pkg @ https://x/y.whl\n"
    "-r other.txt\n"
    "-e .\n"
    "this is ((not a requirement\n"
)
_CSPROJ_SDK = (
    '<Project Sdk="Microsoft.NET.Sdk.Web">\n  <ItemGroup>\n'
    '    <PackageReference Include="Npgsql" Version="8.0.0" />\n'
    '    <PackageReference Include="Dapper">\n      <Version>2.1.0</Version>\n    </PackageReference>\n'
    '    <PackageReference Update="Only.Updated" Version="1.0.0" />\n'
    "  </ItemGroup>\n</Project>\n"
)
_CSPROJ_LEGACY = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">\n'
    '  <ItemGroup>\n    <PackageReference Include="RestSharp" Version="110.0.0" />\n  </ItemGroup>\n</Project>\n'
)
_DOCTYPE = '<?xml version="1.0"?>\n<!DOCTYPE p [<!ENTITY x "Evil">]>\n'
# Each name SPEC_25 S25.21 adds to the demand vocabulary, and a manifest whose reader yields it.
_NEW_DEMAND_NAMES = {
    "package.json": (
        '{"dependencies": {"@sveltejs/kit": "2", "astro": "4"}, "optionalDependencies": {"@nestjs/microservices": "10"}}',
        {"@sveltejs/kit", "astro", "@nestjs/microservices"},
    ),
    "requirements.txt": (
        "sqlmodel\nflask-sqlalchemy\npsycopg2-binary\nmysql-connector-python\n",
        {"sqlmodel", "flask-sqlalchemy", "psycopg2-binary", "mysql-connector-python"},
    ),
    "pom.xml": (
        "<project><dependencies>"
        + "".join(
            f"<dependency><groupId>g</groupId><artifactId>{a}</artifactId></dependency>"
            for a in ("hibernate-core", "spring-kafka", "spring-rabbit", "spring-boot-starter-amqp")
        )
        + "</dependencies></project>",
        {"hibernate-core", "spring-kafka", "spring-rabbit", "spring-boot-starter-amqp"},
    ),
    "composer.json": (
        '{"require": {"laravel/framework": "^11", "illuminate/database": "^11", "guzzlehttp/guzzle": "^7"}}',
        {"laravel/framework", "illuminate/database", "guzzlehttp/guzzle"},
    ),
    "Gemfile": ('gem "rails"\ngem "railties"\ngem "activerecord"\n', {"rails", "railties", "activerecord"}),
    "go.mod": (
        "module example.com/app\n\nrequire (\n\tgithub.com/go-chi/chi/v5 v5.0.0\n\tgithub.com/jackc/pgx/v5 v5.5.0\n)\n",
        {"chi", "pgx"},
    ),
    "Cargo.toml": ('[dependencies]\nsea-orm = "1"\n', {"sea-orm"}),
    "app.csproj": (
        '<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup>'
        '<FrameworkReference Include="Microsoft.AspNetCore.App" />'
        + "".join(
            f'<PackageReference Include="{p}" />'
            for p in (
                "Grpc.AspNetCore", "Microsoft.EntityFrameworkCore", "Microsoft.EntityFrameworkCore.SqlServer",
                "Microsoft.EntityFrameworkCore.Sqlite", "Npgsql", "Npgsql.EntityFrameworkCore.PostgreSQL",
                "Pomelo.EntityFrameworkCore.MySql", "Dapper", "MongoDB.Driver", "Microsoft.Data.SqlClient", "Refit",
                "RestSharp", "Confluent.Kafka", "RabbitMQ.Client",
            )
        )
        + "</ItemGroup></Project>",
        {
            "microsoft.net.sdk.web", "microsoft.aspnetcore.app", "grpc.aspnetcore", "microsoft.entityframeworkcore",
            "microsoft.entityframeworkcore.sqlserver", "microsoft.entityframeworkcore.sqlite", "npgsql",
            "npgsql.entityframeworkcore.postgresql", "pomelo.entityframeworkcore.mysql", "dapper", "mongodb.driver",
            "microsoft.data.sqlclient", "refit", "restsharp", "confluent.kafka", "rabbitmq.client",
        },
    ),
    "packages.config": ('<packages><package id="EntityFramework" version="6.4.4" /></packages>', {"entityframework"}),
}  # fmt: skip
_ADDED_DEMAND_NAMES = set(
    "chi @sveltejs/kit astro laravel/framework rails railties microsoft.net.sdk.web microsoft.aspnetcore.app "
    "grpc.aspnetcore sqlmodel flask-sqlalchemy psycopg2-binary mysql-connector-python hibernate-core "
    "illuminate/database activerecord pgx sea-orm microsoft.entityframeworkcore microsoft.entityframeworkcore.sqlserver "
    "microsoft.entityframeworkcore.sqlite npgsql npgsql.entityframeworkcore.postgresql pomelo.entityframeworkcore.mysql "
    "entityframework dapper mongodb.driver microsoft.data.sqlclient guzzlehttp/guzzle refit restsharp confluent.kafka "
    "rabbitmq.client spring-kafka spring-rabbit spring-boot-starter-amqp @nestjs/microservices".split()
)


class ManifestReaderTests(unittest.TestCase):
    """Every in-scope manifest is read by the standard parser of its format (P06-58, SPEC_25 S25.21)."""

    def test_requirements_are_read_as_pep_508_and_a_bad_line_is_reported_once(self) -> None:
        facts = manifest_facts({"requirements.txt": _REQUIREMENTS})
        self.assertEqual(values(facts, "dependency"), {"flask-sqlalchemy", "psycopg2-binary", "requests", "pkg"})
        unparsed = [f for f in facts if f.kind == "file_role" and f.value.startswith("unparsed:")]
        self.assertEqual([f.value for f in unparsed], ["unparsed:InvalidRequirement"])

    def test_pom_dependencies_are_artifact_ids(self) -> None:
        pom = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
            "  <packaging>war</packaging>\n  <dependencies>\n    <!-- <dependency><artifactId>ghost</artifactId>"
            "</dependency> -->\n    <dependency>\n      <groupId>org.hibernate.orm</groupId>\n"
            "      <artifactId>hibernate-core</artifactId>\n    </dependency>\n  </dependencies>\n</project>\n"
        )
        facts = manifest_facts({"pom.xml": pom})
        self.assertEqual(values(facts, "dependency"), {"hibernate-core"})
        self.assertIn("maven:packaging:war", values(facts, "infra_resource"))

    def test_groovy_gradle_reads_string_and_map_notation_but_not_comments(self) -> None:
        gradle = (
            "dependencies {\n"
            "    implementation 'org.springframework.boot:spring-boot-starter-web:3.2.0'\n"
            "    testImplementation group: 'junit', name: 'junit', version: '4.13'\n"
            "    // implementation 'com.example:commented-out:1.0'\n"
            "    /* api 'com.example:block-comment:1.0' */\n"
            "}\n"
        )
        facts = manifest_facts({"build.gradle": gradle})
        self.assertEqual(values(facts, "dependency"), {"org.springframework.boot.spring-boot-starter-web", "junit.junit"})

    def test_kotlin_gradle_reads_literal_coordinates_only(self) -> None:
        kts = (
            "dependencies {\n"
            '    // implementation("com.example:commented-out:1.0")\n'
            '    implementation("io.ktor:ktor-server-core:2.3.0")\n'
            "    implementation(libs.x)\n"
            "}\n"
        )
        facts = manifest_facts({"build.gradle.kts": kts})
        self.assertEqual(values(facts, "dependency"), {"io.ktor.ktor-server-core"})

    def test_gradle_version_catalog_libraries(self) -> None:
        toml = (
            '[versions]\ns = "6.1"\n[libraries]\n'
            'spring-web = { module = "org.springframework:spring-web", version.ref = "s" }\n'
        )
        facts = manifest_facts({"gradle/libs.versions.toml": toml})
        self.assertEqual(values(facts, "dependency"), {"org.springframework.spring-web"})

    def test_go_mod_direct_requirements_only(self) -> None:
        gomod = (
            "module example.com/app\n\ngo 1.22\n\nrequire github.com/gin-gonic/gin v1.9.1\n\n"
            "require (\n\tgorm.io/gorm v1.25.0\n\tgithub.com/labstack/echo/v4 v4.11.0\n"
            "\tgolang.org/x/net v0.20.0 // indirect\n)\n\n"
            "replace github.com/old/thing => github.com/new/thing v1.0.0\n"
        )
        facts = manifest_facts({"go.mod": gomod})
        self.assertEqual(
            values(facts, "dependency"),
            {"github.com/gin-gonic/gin", "gorm.io/gorm", "github.com/labstack/echo/v4"},
        )

    def test_cargo_tables_and_renamed_packages(self) -> None:
        cargo = (
            '[dependencies]\naxum = "0.7"\nhttp2 = { package = "h2", version = "0.4" }\n'
            '[dev-dependencies]\nmockall = "0.12"\n'
            "[target.'cfg(unix)'.dependencies]\nnix = \"0.28\"\n"
            '[workspace.dependencies]\nserde = "1"\n'
        )
        facts = manifest_facts({"Cargo.toml": cargo})
        self.assertEqual(values(facts, "dependency"), {"axum", "h2", "mockall", "nix", "serde"})

    def test_sdk_style_and_legacy_csproj(self) -> None:
        sdk = manifest_facts({"app.csproj": _CSPROJ_SDK})
        self.assertEqual(values(sdk, "dependency"), {"microsoft.net.sdk.web", "npgsql", "dapper"})
        legacy = manifest_facts({"Legacy.csproj": _CSPROJ_LEGACY})
        self.assertEqual(values(legacy, "dependency"), {"restsharp"})

    def test_packages_config(self) -> None:
        facts = manifest_facts({"packages.config": '<packages><package id="EntityFramework" version="6.4.4" /></packages>'})
        self.assertEqual(values(facts, "dependency"), {"entityframework"})

    def test_xml_with_a_doctype_is_refused_unread(self) -> None:
        for name, body in (
            ("app.csproj", '<Project><ItemGroup><PackageReference Include="Dapper" /></ItemGroup></Project>\n'),
            ("packages.config", '<packages><package id="EntityFramework" /></packages>\n'),
        ):
            facts = manifest_facts({name: _DOCTYPE + body})
            self.assertIn("unparsed:ValueError", values(facts, "file_role"), name)
            self.assertEqual(values(facts, "dependency"), set(), name)

    def test_composer_skips_platform_packages(self) -> None:
        composer = '{"require": {"php": "^8.2", "ext-json": "*", "laravel/framework": "^11"}, ' \
                   '"require-dev": {"guzzlehttp/guzzle": "^7"}}'  # fmt: skip
        facts = manifest_facts({"composer.json": composer})
        self.assertEqual(values(facts, "dependency"), {"laravel/framework", "guzzlehttp/guzzle"})

    def test_gemfile_reads_gem_calls_not_comments(self) -> None:
        gemfile = 'source "https://rubygems.org"\ngem "rails", "~> 7.1"\ngem \'pg\'\n# gem "x"\n'
        facts = manifest_facts({"Gemfile": gemfile})
        self.assertEqual(values(facts, "dependency"), {"rails", "pg"})

    def test_terraform_blocks_but_not_heredoc_text(self) -> None:
        tf = (
            'resource "aws_s3_bucket" "b" {\n  policy = <<EOT\nresource "aws_ghost" "g" {}\nEOT\n}\n'
            'module "m" {\n  source = "./m"\n}\n'
        )
        facts = manifest_facts({"main.tf": tf})
        self.assertEqual(values(facts, "infra_resource"), {"aws_s3_bucket", "terraform:module"})

    def test_scripts_and_templates_have_a_role_and_no_language(self) -> None:
        facts = manifest_facts({"deploy.sh": "echo hi\n", "views/index.erb": "<%= 1 %>\n"})
        self.assertLessEqual({"script", "template"}, values(facts, "file_role"))
        self.assertEqual(values(facts, "language"), set())

    def test_new_module_markers(self) -> None:
        files = {
            "svc/go.mod": "module x\n",
            "crate/Cargo.toml": "[package]\nname = 'c'\n",
            "web/app.csproj": "<Project />",
            "php/composer.json": "{}",
            "rb/Gemfile": "",
        }
        self.assertLessEqual(
            {"go:svc", "cargo:crate", "dotnet:web", "composer:php", "bundler:rb"},
            values(manifest_facts(files), "module"),
        )

    def test_new_languages_by_suffix(self) -> None:
        extractor = FactExtractor(tempfile.gettempdir(), code_index=FakeCodeIndex())
        for rel, role in (
            ("a.mjs", "source"), ("a.cts", "source"), ("a.php", "source"), ("a.h", "source"), ("a.hpp", "source"),
            ("a.lua", "source"), ("a.prisma", "schema"), ("a.razor", "markup"), ("a.ps1", "script"),
            ("a.j2", "template"), ("a.tfvars", "infrastructure_code"), ("compose.yaml", "container_compose"),
        ):  # fmt: skip
            self.assertEqual(extractor.role_of(rel), role, rel)

    def test_every_new_demand_name_comes_from_its_ecosystem_reader(self) -> None:
        from architect_framework.application.stages import stage1_demand_policy as policy

        vocabulary = policy.WEB_DEPENDENCIES | policy.DB_DEPENDENCIES | policy.HTTP_CLIENT_DEPENDENCIES
        self.assertLessEqual(_ADDED_DEMAND_NAMES, vocabulary)
        covered: set[str] = set()
        for rel, (text, names) in _NEW_DEMAND_NAMES.items():
            facts = [f.to_dict() for f in manifest_facts({rel: text})]
            self.assertLessEqual(names, policy._names(facts, "dependency"), rel)
            covered |= names
        self.assertEqual(covered, _ADDED_DEMAND_NAMES)

    def test_no_regex_reader_is_left_for_formats_with_a_parser(self) -> None:
        stage0 = (STAGES / "stage0_facts.py").read_text(encoding="utf-8")
        for start, end in (("def _norm_dep(", "def _package_json("), ("def _pom(", "def _csproj(")):
            self.assertNotIn("re.", stage0[stage0.index(start) : stage0.index(end)], start)
        terraform = stage0[stage0.index("def _terraform(") :]
        self.assertNotIn("re.", terraform[: terraform.index("\ndef ", 1)])


class SelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.facts = facts_for("event_driven_billing")

    def test_a_frame_is_chosen_when_its_conditions_cover_two_kinds_of_fact(self) -> None:
        frames = [
            frame(
                "broker-skill",
                {"id": "i", "kind": "import", "any_of": ["kafka"]},
                {"id": "s", "kind": "schema_object", "any_of": ["avro:*"]},
            ),
            frame("other-skill", {"id": "i", "kind": "import", "any_of": ["kafka"]}),
        ]
        ranked = rank(self.facts, frames)
        self.assertEqual([c.skill_id for c in ranked], ["broker-skill", "other-skill"])
        chosen = rule_choice(ranked, POLICY)
        self.assertEqual((chosen.skill_id, sorted(chosen.kinds)), ("broker-skill", ["import", "schema_object"]))

    def test_one_kind_of_evidence_never_decides(self) -> None:
        ranked = rank(self.facts, [frame("only-imports", {"id": "i", "kind": "import", "any_of": ["kafka"]})])
        self.assertIsNone(rule_choice(ranked, POLICY))

    def test_a_tie_or_a_thin_margin_is_left_to_a_reviewer(self) -> None:
        twin = [
            {"id": "i", "kind": "import", "any_of": ["kafka"]},
            {"id": "s", "kind": "schema_object", "any_of": ["avro:*"]},
        ]
        ranked = rank(self.facts, [frame("a", *twin), frame("b", *twin)])
        self.assertIsNone(rule_choice(ranked, POLICY))

    def test_a_frame_with_no_conditions_never_matches(self) -> None:
        self.assertEqual(rank(self.facts, [{"skill_id": "silent", "role": "x"}]), [])

    def test_changing_a_frame_condition_changes_the_choice_with_no_code_edit(self) -> None:
        def build(pattern: str) -> list[dict[str, Any]]:
            return [
                frame(
                    "s",
                    {"id": "i", "kind": "import", "any_of": [pattern]},
                    {"id": "k", "kind": "schema_object", "any_of": ["avro:*"]},
                )
            ]

        self.assertIsNotNone(rule_choice(rank(self.facts, build("kafka")), POLICY))
        self.assertIsNone(rule_choice(rank(self.facts, build("rabbitmq")), POLICY))

    def test_the_policy_comes_from_the_contract_and_is_required(self) -> None:
        with self.assertRaises(ValueError):
            SelectionPolicy.from_contract({})
        contract = {"selection_policy": {"minimum_evidence_kinds": 3, "minimum_margin": 2}}
        self.assertEqual(SelectionPolicy.from_contract(contract), SelectionPolicy(3, 2))


class RankingEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        project = next(p for p in load_corpus() if p.id == "ml_serving")
        self.root = materialize(project, Path(self._tmp.name))
        self.role_of = FactExtractor(self.root).role_of
        self.good = [
            {"doc_path": "requirements.txt", "quote": "mlflow==2.17.0"},
            {"doc_path": "docs/model-card.md", "quote": "re-evaluated before it is promoted"},
        ]

    def check(self, entry: dict[str, Any], goal: str = "document the model") -> list[str]:
        return ranking_problems(self.root, entry, minimum_kinds=2, skills={"a", "b"}, role_of=self.role_of, goal=goal)

    def test_checkable_evidence_of_two_kinds_is_accepted_for_the_choice_and_the_ranking(self) -> None:
        entry = {
            "choice": "a",
            "evidence_quotes": self.good,
            "ranking": [{"choice": "b", "evidence_quotes": self.good}],
        }
        self.assertEqual(self.check(entry), [])

    def test_a_quote_that_is_not_in_the_file_is_refused(self) -> None:
        bad = [{"doc_path": "requirements.txt", "quote": "tensorflow==9"}, self.good[1]]
        self.assertIn("does not appear", " ".join(self.check({"choice": "a", "evidence_quotes": bad})))

    def test_one_kind_of_file_is_not_enough_but_the_goal_is_a_second_kind(self) -> None:
        docs_only = [self.good[1], {"doc_path": "README.md", "quote": "Churn Model Service"}]
        self.assertIn("1 kind", " ".join(self.check({"choice": "a", "evidence_quotes": docs_only})))
        with_goal = [self.good[1], {"doc_path": "goal", "quote": "the model"}]
        self.assertEqual(self.check({"choice": "a", "evidence_quotes": with_goal}), [])
        wrong_goal = [{"doc_path": "goal", "quote": "other"}, self.good[1]]
        self.assertIn("goal quote", " ".join(self.check({"choice": "a", "evidence_quotes": wrong_goal})))

    def test_a_skill_that_is_not_a_frame_or_a_file_outside_the_project_is_refused(self) -> None:
        self.assertIn("not a skill frame", " ".join(self.check({"choice": "zzz", "evidence_quotes": self.good})))
        escape = [{"doc_path": "../outside.txt", "quote": "x"}, self.good[0]]
        self.assertIn("not a project file", " ".join(self.check({"choice": "a", "evidence_quotes": escape})))

    def test_an_unsupported_ranked_entry_spoils_the_verdict(self) -> None:
        entry = {
            "choice": "a",
            "evidence_quotes": self.good,
            "ranking": [{"choice": "b", "evidence_quotes": [self.good[0]]}],
        }
        self.assertIn("b: evidence covers 1", " ".join(self.check(entry)))


PARSERS_CORPUS = Path(__file__).resolve().parent / "fixtures" / "corpus" / "parsers"
STAGES = Path(__file__).resolve().parent.parent / "architect_framework" / "application" / "stages"
_FUNCTION_ONLY = (
    "CREATE FUNCTION f() RETURNS void AS $fn$\nBEGIN\n  CREATE TABLE ghost (id int);\nEND\n$fn$ LANGUAGE plpgsql;\n"
)


class SqlStatementTests(unittest.TestCase):
    """SQL is read by one statement reader (P06-50, SPEC_25 S25.13) shared by Stage 0 and Stage 1."""

    def test_ddl_in_a_dollar_quoted_body_is_no_schema_object_and_a_view_is(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fn.sql").write_text(_FUNCTION_ONLY, encoding="utf-8")
            (Path(tmp) / "views.sql").write_text("CREATE VIEW v AS SELECT 1 AS one;\n", encoding="utf-8")
            body_only = FactExtractor(tmp).extract(["fn.sql"])
            with_view = FactExtractor(tmp).extract(["views.sql"])
        self.assertEqual(values(body_only, "schema_object"), set())
        self.assertEqual(values(with_view, "schema_object"), {"sql:view"})

    def test_dialect_is_the_first_of_a_fixed_order_that_reads_every_statement(self) -> None:
        from architect_framework.application.stages.sql_statements import DIALECTS, statements

        self.assertEqual(DIALECTS, ("postgres", "mysql", "tsql", "sqlite"))
        chosen = {
            name: statements((PARSERS_CORPUS / name).read_text(encoding="utf-8")).dialect
            for name in ("sql_ledger.sql", "sql_mysql_enum.sql", "sql_postgres_fk_view.sql", "sql_tsql.sql")
        }
        self.assertEqual(
            chosen,
            {
                "sql_ledger.sql": "postgres",
                "sql_mysql_enum.sql": "mysql",
                "sql_postgres_fk_view.sql": "postgres",
                "sql_tsql.sql": "tsql",
            },
        )

    def test_a_broken_statement_is_scoped_to_its_own_lines(self) -> None:
        from architect_framework.application.stages.sql_statements import statements

        sql = statements((PARSERS_CORPUS / "sql_partial_error.sql").read_text(encoding="utf-8"))
        self.assertEqual(sql.dialect, "postgres")
        spans = [(s.line_start, s.line_end, s.parsed) for s in sql.statements]
        self.assertEqual(spans, [(1, 3, True), (4, 4, False), (5, 7, True)])

    def test_only_the_statement_reader_imports_sqlglot_and_no_sql_regex_is_left(self) -> None:
        package = STAGES.parent.parent
        importers = sorted(
            p.relative_to(package).as_posix()
            for p in package.rglob("*.py")
            if any(
                line.strip().startswith(("import sqlglot", "from sqlglot"))
                for line in p.read_text(encoding="utf-8").splitlines()
            )
        )
        self.assertEqual(importers, ["application/stages/sql_statements.py"])
        self.assertNotIn("import re", (STAGES / "stage1_parsers_sql.py").read_text(encoding="utf-8"))
        stage0 = (STAGES / "stage0_facts.py").read_text(encoding="utf-8")
        sql_reader = stage0[stage0.index("def _sql(") : stage0.index("def _avro(")]
        self.assertNotIn("re.", sql_reader)


if __name__ == "__main__":
    unittest.main()
