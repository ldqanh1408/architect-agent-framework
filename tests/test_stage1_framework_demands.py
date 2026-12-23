"""The endpoint models end to end (P06-67, SPEC_25 S25.63 section 6; P06-68, S25.64 section 6).

An Express project (``package.json`` + ``server.js``), a Spring project (``pom.xml`` + a controller) and a FastAPI
project (``requirements.txt`` + ``main.py``) go through Stage 0 (``FactExtractor``), the code index (``CodeIndexPort``)
and the parser registry, ``SuPartitioner``, ``applicable_predicates`` and ``classify_demand_state``:
``inbound_api_surface`` is satisfied by the endpoints the models read. The Express project without the models leaves
the demand unsatisfied. The persistence models (P06-70, S25.66 section 6) satisfy ``persistence_schema`` for a Spring
``@Entity @Table`` and a Django ``db_table`` project and leave a Django model without ``db_table`` unestablished. These
cases and the fixture checks through the real CodeGraph run only when ``AAF_CODEGRAPH_BIN`` names the binary; they skip
with a reason otherwise.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlsplit

from architect_framework.application import ports as app_ports
from architect_framework.application.stages import (
    stage1_models_dotnet,
    stage1_models_go,
    stage1_models_js,
    stage1_models_jvm,
    stage1_models_php,
    stage1_models_python,
    stage1_models_ruby,
    stage1_models_rust,
)
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage1_bindings import framework_items
from architect_framework.application.stages.stage1_coverage import _could_carry_structure, _fact_vocabulary
from architect_framework.application.stages.stage1_demand_policy import (
    DEMAND_STATE_ABSENT_ESTABLISHED,
    DEMAND_STATE_ABSENT_UNESTABLISHED,
    DEMAND_STATE_SATISFIED,
    applicable_predicates,
    classify_demand_state,
)
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage1_ledger import _structural_facts
from architect_framework.application.stages.stage1_models import FrameworkModel
from architect_framework.application.stages.stage1_parsers import FRAMEWORK_MODELS, ParserRegistry
from architect_framework.application.stages.stage1_units import HarvestDemand, SuPartitioner
from tests.framework_model_docs import DOC_KEY_HOSTS, DOCS

FRAMEWORKS = Path(__file__).resolve().parent / "fixtures" / "corpus" / "frameworks"
PROJECTS = Path(__file__).resolve().parent / "fixtures" / "projects"
WEB_JS = FRAMEWORKS / "web_js"


def _family(models: Sequence[FrameworkModel], family: str) -> tuple[FrameworkModel, ...]:
    return tuple(m for m in models if m.framework == family)


# S25.64: the endpoint families; a family module also holds its persistence family (S25.66), told by ``framework``.
FAMILY_MODELS = {
    "web_python": _family(stage1_models_python.MODELS, "web_python"),
    "web_jvm": _family(stage1_models_jvm.MODELS, "web_jvm"),
    "web_dotnet": _family(stage1_models_dotnet.MODELS, "web_dotnet"),
}
# S25.66 and S25.67: the persistence families.
DB_FAMILY_MODELS = {
    "db_python": _family(stage1_models_python.MODELS, "db_python"),
    "db_jvm": _family(stage1_models_jvm.MODELS, "db_jvm"),
    "db_dotnet": _family(stage1_models_dotnet.MODELS, "db_dotnet"),
    "db_js": _family(stage1_models_js.MODELS, "db_js"),
    "db_go": _family(stage1_models_go.MODELS, "db_go"),
    "db_rust": _family(stage1_models_rust.MODELS, "db_rust"),
    "db_php": _family(stage1_models_php.MODELS, "db_php"),
    "db_ruby": _family(stage1_models_ruby.MODELS, "db_ruby"),
}
# S25.65: the Go, Rust, PHP and Ruby families.
CF65_FAMILY_MODELS = {
    "web_go": _family(stage1_models_go.MODELS, "web_go"),
    "web_rust": _family(stage1_models_rust.MODELS, "web_rust"),
    "web_php": _family(stage1_models_php.MODELS, "web_php"),
    "web_ruby": _family(stage1_models_ruby.MODELS, "web_ruby"),
}
PACKAGE_JSON = {"name": "orders-api", "version": "1.0.0", "dependencies": {"express": "^4.21.2"}}
SERVER_JS = """const express = require("express");
const app = express();
const orders = express.Router();

orders.get("/", (req, res) => res.json([]));
orders.post("/", (req, res) => res.status(201).end());
app.use("/orders", orders);
app.get("/health", (req, res) => res.send("ok"));
app.listen(3000);
"""
POM_XML = """<project>
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.example</groupId>
  <artifactId>orders</artifactId>
  <version>1.0.0</version>
  <dependencies>
    <dependency>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-starter-web</artifactId>
      <version>3.3.5</version>
    </dependency>
  </dependencies>
</project>
"""
CONTROLLER_JAVA = """package com.example.orders;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/orders")
public class OrderController {
    @GetMapping
    public String list() {
        return "[]";
    }

    @PostMapping("/{id}/pay")
    public String pay() {
        return "ok";
    }
}
"""
CONTROLLER_PATH = "src/main/java/com/example/orders/OrderController.java"
MAIN_PY = """from fastapi import APIRouter, FastAPI

app = FastAPI()
orders = APIRouter(prefix="/orders")


@orders.get("/")
def list_orders():
    return []


@orders.post("/{order_id}/pay")
def pay(order_id: int):
    return order_id


app.include_router(orders)
"""
GO_MOD = """module example.com/orders

go 1.22

require github.com/gin-gonic/gin v1.10.0
"""
MAIN_GO = """package main

import "github.com/gin-gonic/gin"

func main() {
	r := gin.Default()
	orders := r.Group("/orders")
	orders.GET("", list)
	orders.POST("/:id/pay", pay)
	r.Run()
}
"""
COMPOSER_JSON = {"name": "acme/orders", "require": {"php": "^8.2", "laravel/framework": "^11.0"}}
WEB_PHP = """<?php

use App\\Http\\Controllers\\OrderController;
use Illuminate\\Support\\Facades\\Route;

Route::prefix('orders')->group(function () {
    Route::get('/', [OrderController::class, 'index']);
    Route::post('{order}/pay', [OrderController::class, 'pay']);
});
"""
DEMAND = HarvestDemand(
    demand_id="DEM-0001",
    context_slug="orders",
    field_path="modules.orders.inbound_api_surface",
    predicate="inbound_api_surface",
)


def _require_codegraph() -> None:
    if not os.environ.get("AAF_CODEGRAPH_BIN", "").strip():
        raise unittest.SkipTest("AAF_CODEGRAPH_BIN is not set")
    if not app_ports.get_code_index().probe(None).available:
        raise unittest.SkipTest("AAF_CODEGRAPH_BIN does not run CodeGraph 1.6.5")


def _demand_state(
    root: Path, models: Sequence[FrameworkModel], rels: Sequence[str] = ("package.json", "server.js")
) -> tuple[str, str | None, list[str]]:
    """Stage 0 facts, one code index, the units of the code file (the last of ``rels``) and the state of
    ``inbound_api_surface``."""
    facts = [f.to_dict() for f in FactExtractor(root).extract(list(rels))]
    result = app_ports.get_code_index().index_workspace(root, list(rels))
    assert result.available, result.error
    registry = ParserRegistry(code_index_result=result, models=models)
    code = rels[-1]
    text = (root / code).read_text(encoding="utf-8")
    units = SuPartitioner(root, registry=registry).partition_document(code, text, "code")
    _tables, endpoints, _states, tokens = _structural_facts(units)
    modules: dict[str, Any] = {"orders": {"endpoints": endpoints, "evidence_tokens": tokens}}
    basis = applicable_predicates(units, facts)["inbound_api_surface"]
    return classify_demand_state(DEMAND, modules, False, basis=basis), basis, endpoints


class ExpressDemandEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "package.json").write_text(json.dumps(PACKAGE_JSON), encoding="utf-8")
        (self.root / "server.js").write_text(SERVER_JS, encoding="utf-8")

    def test_express_inbound_api_surface_is_satisfied(self) -> None:
        state, basis, endpoints = _demand_state(self.root, FRAMEWORK_MODELS)
        self.assertEqual(endpoints, ["GET /orders", "POST /orders", "GET /health"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_without_the_models_the_demand_is_not_satisfied(self) -> None:
        state, basis, endpoints = _demand_state(self.root, ())
        self.assertEqual(endpoints, [])
        self.assertEqual(basis, "dependency:express")
        self.assertNotEqual(state, DEMAND_STATE_SATISFIED)


class SpringAndFastApiDemandEndToEndTests(unittest.TestCase):
    """S25.64 section 6: a Spring and a FastAPI project satisfy ``inbound_api_surface`` with the endpoints read."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _write(self, files: dict[str, str]) -> list[str]:
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")
        return list(files)

    def test_spring_inbound_api_surface_is_satisfied(self) -> None:
        rels = self._write({"pom.xml": POM_XML, CONTROLLER_PATH: CONTROLLER_JAVA})
        state, basis, endpoints = _demand_state(self.root, FRAMEWORK_MODELS, rels)
        self.assertEqual(endpoints, ["GET /orders", "POST /orders/{id}/pay"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_fastapi_inbound_api_surface_is_satisfied(self) -> None:
        rels = self._write({"requirements.txt": "fastapi==0.115.6\n", "app/main.py": MAIN_PY})
        state, basis, endpoints = _demand_state(self.root, FRAMEWORK_MODELS, rels)
        self.assertEqual(endpoints, ["GET /orders", "POST /orders/{order_id}/pay"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)


class GinAndLaravelDemandEndToEndTests(unittest.TestCase):
    """S25.65 section 6: a Gin and a Laravel project satisfy ``inbound_api_surface`` with the endpoints read."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _write(self, files: dict[str, str]) -> list[str]:
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")
        return list(files)

    def test_gin_inbound_api_surface_is_satisfied(self) -> None:
        rels = self._write({"go.mod": GO_MOD, "cmd/api/main.go": MAIN_GO})
        state, basis, endpoints = _demand_state(self.root, FRAMEWORK_MODELS, rels)
        self.assertEqual(endpoints, ["GET /orders", "POST /orders/:id/pay"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_laravel_inbound_api_surface_is_satisfied(self) -> None:
        rels = self._write({"composer.json": json.dumps(COMPOSER_JSON), "routes/web.php": WEB_PHP})
        state, basis, endpoints = _demand_state(self.root, FRAMEWORK_MODELS, rels)
        self.assertEqual(endpoints, ["GET /orders", "POST /orders/{order}/pay"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_without_the_models_gin_and_laravel_read_no_endpoint(self) -> None:
        for files in (
            {"go.mod": GO_MOD, "cmd/api/main.go": MAIN_GO},
            {"composer.json": json.dumps(COMPOSER_JSON), "routes/web.php": WEB_PHP},
        ):
            _state, basis, endpoints = _demand_state(self.root, (), self._write(files))
            self.assertEqual(endpoints, [])
            self.assertNotEqual(basis, "structure:endpoint")


class RealCodeGraphCf65FamilyTests(unittest.TestCase):
    """The web_go, web_rust, web_php and web_ruby fixtures through the real CodeGraph bind as their fake index does."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def test_real_index_matches_expected(self) -> None:
        port = app_ports.get_code_index()
        for family, models in CF65_FAMILY_MODELS.items():
            expected = json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8"))
            for name, spec in sorted(expected.items()):
                target = str(spec["target_path"])
                text = (FRAMEWORKS / family / name).read_text(encoding="utf-8")
                result = port.index_text(target, text)
                self.assertTrue(result.available, result.error)
                found = framework_items(result, target, text, models)
                rows = [(m.item.name, m.item.line_start, m.item.line_end, bool(m.item.undecided_reason)) for m in found]
                want = [(i["name"], i["line_start"], i["line_end"], i["undecided"]) for i in spec["items"]]
                self.assertEqual(rows, want, f"{family}/{name}")


class GoRustPhpRubyModelTests(unittest.TestCase):
    def test_registered_and_each_doc_on_its_own_framework_host(self) -> None:
        for family, models in CF65_FAMILY_MODELS.items():
            self.assertTrue(set(models) <= set(FRAMEWORK_MODELS), family)
            for model in models:
                self.assertEqual(model.framework, family)
                host = next(h for prefix, h in DOC_KEY_HOSTS.items() if model.doc_key.startswith(prefix))
                self.assertEqual(urlsplit(DOCS[model.doc_key]).hostname, host, model.model_id)

    def test_no_model_for_frameworks_below_the_threshold(self) -> None:
        ids = " ".join(m.model_id for models in CF65_FAMILY_MODELS.values() for m in models).lower()
        for name in ("symfony", "drupal", "actix", "rocket"):
            self.assertNotIn(name, ids)

    def test_resource_members_are_documented_actions_never_inflected(self) -> None:
        """A resource is one item; its members are documented action names; its name is the resource as written."""
        for family in ("web_php", "web_ruby"):
            expected = json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8"))
            resources = [i for spec in expected.values() for i in spec["items"] if i["name"].startswith("RESOURCE ")]
            self.assertTrue(resources, family)
            for item in resources:
                self.assertTrue(item["members"], item["name"])
                self.assertTrue(
                    set(item["members"])
                    <= set(stage1_models_php.RESOURCE_ACTIONS) | set(stage1_models_ruby.RESOURCES_ACTIONS),
                    item["name"],
                )
        names = {
            i["name"]
            for family in CF65_FAMILY_MODELS
            for spec in json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8")).values()
            for i in spec["items"]
        }
        # the parameters and resource names keep the source spelling: no singular parameter is made up
        for invented in ("{photo}", "{album}", ":photo_id", ":magazine_id", "{tag}", "{order_id}"):
            self.assertFalse(any(invented in n for n in names), invented)


class RealCodeGraphFamilyTests(unittest.TestCase):
    """The web_python, web_jvm and web_dotnet fixtures through the real CodeGraph bind as their fake index does."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def test_real_index_matches_expected(self) -> None:
        port = app_ports.get_code_index()
        for family, models in FAMILY_MODELS.items():
            expected = json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8"))
            for name, spec in sorted(expected.items()):
                target = str(spec["target_path"])
                text = (FRAMEWORKS / family / name).read_text(encoding="utf-8")
                result = port.index_text(target, text)
                self.assertTrue(result.available, result.error)
                found = framework_items(result, target, text, models)
                rows = [(m.item.name, m.item.line_start, m.item.line_end, bool(m.item.undecided_reason)) for m in found]
                want = [(i["name"], i["line_start"], i["line_end"], i["undecided"]) for i in spec["items"]]
                self.assertEqual(rows, want, f"{family}/{name}")


class RealCodeGraphWebJsTests(unittest.TestCase):
    """The web_js fixtures through the real CodeGraph bind as their fake index does (a CommonJS ``require`` included)."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def test_real_index_matches_expected(self) -> None:
        expected = json.loads((WEB_JS / "expected.json").read_text(encoding="utf-8"))
        port = app_ports.get_code_index()
        for name, spec in sorted(expected.items()):
            target = str(spec["target_path"])
            text = (WEB_JS / name).read_text(encoding="utf-8")
            result = port.index_text(target, text)
            self.assertTrue(result.available, result.error)
            found = framework_items(result, target, text, stage1_models_js.MODELS)
            rows = [(m.item.name, m.item.line_start, m.item.line_end, bool(m.item.undecided_reason)) for m in found]
            want = [(i["name"], i["line_start"], i["line_end"], i["undecided"]) for i in spec["items"]]
            self.assertEqual(rows, want, name)


class WebJsModelTests(unittest.TestCase):
    def test_registered_and_each_doc_on_its_own_framework_host(self) -> None:
        self.assertTrue(set(stage1_models_js.MODELS) <= set(FRAMEWORK_MODELS))
        for model in stage1_models_js.MODELS:
            host = next(h for prefix, h in DOC_KEY_HOSTS.items() if model.doc_key.startswith(prefix))
            self.assertEqual(urlsplit(DOCS[model.doc_key]).hostname, host, model.model_id)

    def test_no_model_for_frameworks_below_the_threshold(self) -> None:
        ids = " ".join(m.model_id for m in stage1_models_js.MODELS).lower()
        for name in ("nuxt", "deno", "fastify", "hono", "koa", "remix", "msw"):
            self.assertNotIn(name, ids)


class PythonJvmDotnetModelTests(unittest.TestCase):
    def test_registered_and_each_doc_on_its_own_framework_host(self) -> None:
        for family, models in FAMILY_MODELS.items():
            self.assertTrue(set(models) <= set(FRAMEWORK_MODELS), family)
            for model in models:
                self.assertEqual(model.framework, family)
                host = next(h for prefix, h in DOC_KEY_HOSTS.items() if model.doc_key.startswith(prefix))
                self.assertEqual(urlsplit(DOCS[model.doc_key]).hostname, host, model.model_id)

    def test_no_model_for_frameworks_below_the_threshold_or_out_of_scope(self) -> None:
        ids = " ".join(m.model_id for models in FAMILY_MODELS.values() for m in models).lower()
        for name in ("quarkus", "ktor", "rest_framework", "drf", "viewset", "websocket", "webflux", "methodview"):
            self.assertNotIn(name, ids)


# S25.66 section 6: the persistence demand of a Spring project and a Django project.
PERSISTENCE_DEMAND = HarvestDemand(
    demand_id="DEM-0002",
    context_slug="orders",
    field_path="modules.orders.persistence_schema",
    predicate="persistence_schema",
)
JPA_POM_XML = POM_XML.replace("spring-boot-starter-web", "spring-boot-starter-data-jpa")
ORDER_ENTITY_JAVA = """package com.example.orders;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "orders")
public class Order {
    @Id
    private Long id;

    private String customer;
}
"""
DJANGO_MODELS_PY = """from django.db import models


class Order(models.Model):
    customer = models.CharField(max_length=80)
    total = models.DecimalField(max_digits=10, decimal_places=2)
{meta}"""
DJANGO_META = """
    class Meta:
        db_table = "shop_order"
"""


def _persistence_state(root: Path, rels: Sequence[str]) -> tuple[str, str | None, list[str]]:
    """Stage 0 facts, one code index, the units of the code files (all but the first of ``rels``) and the state of
    ``persistence_schema``."""
    facts = [f.to_dict() for f in FactExtractor(root).extract(list(rels))]
    result = app_ports.get_code_index().index_workspace(root, list(rels))
    assert result.available, result.error
    registry = ParserRegistry(code_index_result=result, models=FRAMEWORK_MODELS)
    units = []
    for code in rels[1:]:
        text = (root / code).read_text(encoding="utf-8")
        units.extend(SuPartitioner(root, registry=registry).partition_document(code, text, "code"))
    tables, _endpoints, _states, tokens = _structural_facts(units)
    modules: dict[str, Any] = {"orders": {"tables": tables, "evidence_tokens": tokens}}
    basis = applicable_predicates(units, facts)["persistence_schema"]
    return classify_demand_state(PERSISTENCE_DEMAND, modules, False, basis=basis), basis, tables


class PersistenceDemandEndToEndTests(unittest.TestCase):
    """S25.66 section 6: Spring ``@Entity @Table`` and Django ``db_table`` satisfy ``persistence_schema``; a Django model
    without ``db_table`` leaves it ``absent_unestablished`` (its table name needs the app label of another file)."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _write(self, files: dict[str, str]) -> list[str]:
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")
        return list(files)

    def test_spring_entity_table_satisfies_persistence(self) -> None:
        rels = self._write({"pom.xml": JPA_POM_XML, "src/main/java/com/example/orders/Order.java": ORDER_ENTITY_JAVA})
        state, basis, tables = _persistence_state(self.root, rels)
        self.assertEqual(tables, ["orders"])
        self.assertEqual(basis, "structure:table")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_django_db_table_satisfies_persistence(self) -> None:
        models_py = DJANGO_MODELS_PY.format(meta=DJANGO_META)
        rels = self._write({"requirements.txt": "Django==5.1.4\n", "shop/models.py": models_py})
        state, basis, tables = _persistence_state(self.root, rels)
        self.assertEqual(tables, ["shop_order"])
        self.assertEqual(basis, "structure:table")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_django_without_db_table_is_absent_unestablished(self) -> None:
        rels = self._write({"requirements.txt": "Django==5.1.4\n", "shop/models.py": DJANGO_MODELS_PY.format(meta="")})
        state, basis, tables = _persistence_state(self.root, rels)
        self.assertEqual(tables, [])  # no table name is derived: neither "order", "orders" nor "shop_order"
        self.assertEqual(basis, "structure:persistence_requirement")
        self.assertEqual(state, DEMAND_STATE_ABSENT_UNESTABLISHED)

    def test_laravel_migration_satisfies_persistence(self) -> None:
        rels = self._write({
            "composer.json": '{"require": {"laravel/framework": "^12.0"}}\n',
            "database/migrations/2026_01_01_create_flights.php": """<?php
use Illuminate\\Support\\Facades\\Schema;
Schema::create('flights', function ($table) {
    $table->id();
    $table->string('flight_number');
});
""",
        })
        self.assertEqual(
            _persistence_state(self.root, rels), (DEMAND_STATE_SATISFIED, "structure:table", ["flights"])
        )

    def test_rails_schema_satisfies_persistence(self) -> None:
        rels = self._write({
            "Gemfile": 'gem "rails", "~> 8.0"\n',
            "db/schema.rb": """ActiveRecord::Schema[8.0].define(version: 2026_01_01) do
  create_table "orders" do |t|
    t.decimal "total"
    t.references :buyer
  end
end
""",
        })
        self.assertEqual(_persistence_state(self.root, rels), (DEMAND_STATE_SATISFIED, "structure:table", ["orders"]))

    def test_rest_backend_keeps_the_orders_table(self) -> None:
        """``tests/fixtures/projects/rest_backend/app/models.py`` imports SQLAlchemy: ``OrderRow`` is the table."""
        rel = "app/models.py"
        self._write({rel: (PROJECTS / "rest_backend" / rel).read_text(encoding="utf-8")})
        result = app_ports.get_code_index().index_workspace(self.root, [rel])
        registry = ParserRegistry(code_index_result=result, models=FRAMEWORK_MODELS)
        items = registry.for_path(rel).parse(rel, (self.root / rel).read_text(encoding="utf-8"))  # type: ignore[union-attr]
        (table,) = [i for i in items if i.kind == "table"]
        self.assertEqual(
            (table.name, table.members, table.undecided_reason), ("orders", ("id", "customer", "total", "status"), "")
        )


class RealCodeGraphPersistenceFamilyTests(unittest.TestCase):
    """The persistence fixtures through the real CodeGraph bind as their fake index does."""

    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def test_real_index_matches_expected(self) -> None:
        port = app_ports.get_code_index()
        for family, models in DB_FAMILY_MODELS.items():
            expected = json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8"))
            for name, spec in sorted(expected.items()):
                target = str(spec["target_path"])
                text = (FRAMEWORKS / family / name).read_text(encoding="utf-8")
                result = port.index_text(target, text)
                self.assertTrue(result.available, result.error)
                found = framework_items(result, target, text, models)
                rows = [
                    (i.kind, i.name, i.line_start, i.line_end, i.tokens, i.members, bool(i.undecided_reason))
                    for i in (m.item for m in found)
                ]
                want = [
                    (i["kind"], i["name"], i["line_start"], i["line_end"], tuple(i["tokens"]), tuple(i["members"]), i["undecided"])
                    for i in spec["items"]
                ]
                self.assertEqual(rows, want, f"{family}/{name}")


class PersistenceModelTests(unittest.TestCase):
    def test_registered_and_each_doc_on_its_own_framework_host(self) -> None:
        for family, models in DB_FAMILY_MODELS.items():
            self.assertTrue(models, family)
            self.assertTrue(set(models) <= set(FRAMEWORK_MODELS), family)
            for model in models:
                host = next(h for prefix, h in DOC_KEY_HOSTS.items() if model.doc_key.startswith(prefix))
                self.assertEqual(urlsplit(DOCS[model.doc_key]).hostname, host, model.model_id)

    def test_no_table_name_is_inflected(self) -> None:
        """Rule T: every table name is a literal or an identifier as the fixture writes it; a default that needs
        snake_case, pluralisation or an app label is an undecided table, never a derived name."""
        for family in DB_FAMILY_MODELS:
            expected = json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8"))
            for name, spec in expected.items():
                text = (FRAMEWORKS / family / name).read_text(encoding="utf-8")
                for item in spec["items"]:
                    if item["kind"] == "table":
                        self.assertIn(item["name"], text, f"{family}/{name}")
        names = {
            i["name"]
            for family in DB_FAMILY_MODELS
            for spec in json.loads((FRAMEWORKS / family / "expected.json").read_text(encoding="utf-8")).values()
            for i in spec["items"]
            if i["kind"] == "table"
        }
        # snake_case (Flask-SQLAlchemy), app label (Django), lowercase or plural forms never appear.
        for invented in ("blog_post", "shop_order", "order", "team", "customer", "products"):
            self.assertNotIn(invented, names)

    def test_out_of_scope_persistence_is_not_modelled(self) -> None:
        cf66 = ("db_python", "db_jvm", "db_dotnet")
        cf66_ids = " ".join(m.model_id for family in cf66 for m in DB_FAMILY_MODELS[family]).lower()
        for name in ("migration", "document", "mongo"):
            self.assertNotIn(name, cf66_ids)
        ids = " ".join(m.model_id for models in DB_FAMILY_MODELS.values() for m in models).lower()
        for name in ("alembic", "jdbc", "relationship", "onetomany", "prisma", "drizzle", "knex", "doctrine", "sqlx"):
            self.assertNotIn(name, ids)


class HttpClientDemandEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def test_requests_call_satisfies_outbound_integrations(self) -> None:
        demand = HarvestDemand(
            demand_id="DEM-0003",
            context_slug="orders",
            field_path="modules.orders.outbound_integrations",
            predicate="outbound_integrations",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code = "client.py"
            rels = ["requirements.txt", code]
            text = 'import requests\n\nresponse = requests.get("https://api.example.test/orders")\n'
            (root / rels[0]).write_text("requests==2.32.4\n", encoding="utf-8")
            (root / code).write_text(text, encoding="utf-8")
            facts = [f.to_dict() for f in FactExtractor(root).extract(rels)]
            result = app_ports.get_code_index().index_workspace(root, rels)
            self.assertTrue(result.available, result.error)
            registry = ParserRegistry(code_index_result=result)
            units = SuPartitioner(root, registry=registry).partition_document(code, text, "code")
        _tables, _endpoints, _states, tokens = _structural_facts(units)
        basis = applicable_predicates(units, facts)["outbound_integrations"]
        self.assertEqual(basis, "structure:outbound_call")
        self.assertEqual(
            classify_demand_state(demand, {"orders": {"evidence_tokens": tokens}}, False, basis=basis),
            DEMAND_STATE_SATISFIED,
        )


class RealCodeGraphHttpClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _require_codegraph()

    def test_client_fixtures_and_unknown_destinations(self) -> None:
        models = _family(FRAMEWORK_MODELS, "client")
        known = {m.model_id for m in models}
        dynamic: set[str] = set()
        decided: set[str] = set()
        negative: set[str] = set()
        root = FRAMEWORKS / "client"
        index = app_ports.get_code_index()
        for name, spec in json.loads((root / "expected.json").read_text(encoding="utf-8")).items():
            target = spec["target_path"]
            text = (root / name).read_text(encoding="utf-8")
            result = index.index_text(target, text)
            self.assertTrue(result.available, result.error)
            found = framework_items(result, target, text, models)
            rows = [
                (i.kind, i.name, i.line_start, i.line_end, i.tokens, i.members, bool(i.undecided_reason))
                for i in (m.item for m in found)
            ]
            expected = [
                (i["kind"], i["name"], i["line_start"], i["line_end"], tuple(i["tokens"]), tuple(i["members"]), i["undecided"])
                for i in spec["items"]
            ]
            self.assertEqual(rows, expected, name)
            dynamic.update(m.model_id for m in found if m.item.undecided_reason)
            decided.update(m.model_id for m in found if not m.item.undecided_reason)
            negative.update(set(spec.get("negative_for", [])) - {m.model_id for m in found})
        self.assertEqual(decided, known)
        self.assertEqual(negative, known)
        self.assertEqual(dynamic, known)



_GQL_INBOUND_DEMAND = HarvestDemand(
    demand_id="DEM-0001",
    context_slug="orders",
    field_path="modules.orders.inbound_api_surface",
    predicate="inbound_api_surface",
)
_PRISMA_PERSISTENCE_DEMAND = HarvestDemand(
    demand_id="DEM-0002",
    context_slug="orders",
    field_path="modules.orders.persistence_schema",
    predicate="persistence_schema",
)


class ProtocolDslDemandEndToEndTests(unittest.TestCase):
    """S25.50 section 6 item 3: GraphQL-only project satisfies ``inbound_api_surface``;
    Prisma-only project stays ``absent_unestablished`` (never ``absent_established``)."""

    def test_graphql_only_project_satisfies_inbound_api_surface(self) -> None:
        sdl = (
            "type Query {\n"
            "  order(id: ID!): Order\n"
            "}\n\n"
            "type Order {\n"
            "  id: ID!\n"
            "  total: Int\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "schema.graphql").write_text(sdl, encoding="utf-8")
            facts = [f.to_dict() for f in FactExtractor(root).extract(["schema.graphql"])]
            registry = ParserRegistry()
            units = SuPartitioner(root, registry=registry).partition_document("schema.graphql", sdl, "schema")
        _tables, endpoints, _states, tokens = _structural_facts(units)
        basis = applicable_predicates(units, facts)["inbound_api_surface"]
        state = classify_demand_state(
            _GQL_INBOUND_DEMAND, {"orders": {"endpoints": endpoints, "evidence_tokens": tokens}}, False, basis=basis
        )
        self.assertEqual(endpoints, ["QUERY order"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)

    def test_prisma_only_project_is_absent_unestablished(self) -> None:
        prisma = (
            'datasource db {\n'
            '  provider = "postgresql"\n'
            '}\n\n'
            'model Order {\n'
            '  id    Int @id\n'
            '  total Int\n'
            '}\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "schema.prisma").write_text(prisma, encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({"name": "orders-db", "dependencies": {"@prisma/client": "^5.0.0"}}),
                encoding="utf-8",
            )
            registry = ParserRegistry()
            self.assertIsNone(registry.for_path("schema.prisma"))
            vocab = _fact_vocabulary()
            for rels in (["schema.prisma"], ["package.json", "schema.prisma"]):
                facts = [f.to_dict() for f in FactExtractor(root).extract(rels)]
                units = SuPartitioner(root, registry=registry).partition_document("schema.prisma", prisma, "schema")
                unread = [i for u in units for i in u.structure if i.get("kind") in ("unparsed", "parse_error")]
                self.assertTrue(unread, rels)
                unread_sources = any(_could_carry_structure(str(i.get("file", "")), vocab) for i in unread)
                self.assertTrue(unread_sources, rels)
                tables, _endpoints, _states, tokens = _structural_facts(units)
                basis = applicable_predicates(units, facts)["persistence_schema"]
                state = classify_demand_state(
                    _PRISMA_PERSISTENCE_DEMAND,
                    {"orders": {"tables": tables, "evidence_tokens": tokens}},
                    unread_sources,
                    basis=basis,
                )
                self.assertEqual(tables, [])
                self.assertEqual(state, DEMAND_STATE_ABSENT_UNESTABLISHED)
                self.assertNotEqual(state, DEMAND_STATE_ABSENT_ESTABLISHED)



class InfrastructureEvidenceLedgerTests(unittest.TestCase):
    """S25.53 section 6: a project with ``compose.yaml`` and ``main.tf`` puts ``deployable_unit`` and
    ``managed_resource`` into the module's ``evidence_tokens`` in ``canonical-architecture-ledger.json``."""

    def test_compose_and_terraform_tokens_reach_canonical_ledger(self) -> None:
        compose = (
            "services:\n"
            "  orders:\n"
            "    image: app/orders:1.0\n"
            "  db:\n"
            "    image: postgres:16\n"
            "volumes:\n"
            "  data: {}\n"
        )
        main_tf = (
            'resource "aws_db_instance" "orders" {\n'
            '  engine = "postgres"\n'
            "}\n\n"
            'data "aws_ami" "orders_base" {}\n\n'
            'module "vpc" {\n'
            '  source = "./vpc"\n'
            "}\n\n"
            'provider "aws" {}\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "compose.yaml").write_text(compose, encoding="utf-8")
            (root / "main.tf").write_text(main_tf, encoding="utf-8")
            inventory = [
                {
                    "path": "compose.yaml",
                    "rel_path": "compose.yaml",
                    "tier_role": "tier2_implementation",
                    "disposition": "included",
                },
                {
                    "path": "main.tf",
                    "rel_path": "main.tf",
                    "tier_role": "tier2_implementation",
                    "disposition": "included",
                },
            ]
            # Verify directly through SuPartitioner + _structural_facts (stage1_ledger.py:23)
            partitioner = SuPartitioner(root, registry=ParserRegistry())
            units = (
                partitioner.partition_document("compose.yaml", compose, "tier2_implementation")
                + partitioner.partition_document("main.tf", main_tf, "tier2_implementation")
            )
            _tables, _endpoints, _states, fact_tokens = _structural_facts(units)
            self.assertIn("deployable_unit", fact_tokens)
            self.assertIn("managed_resource", fact_tokens)
            self.assertIn("external_dependency", fact_tokens)

            # Verify full Stage 1 harvest writes them into canonical-architecture-ledger.json
            result = Stage1HarvestService(root).execute_harvest(
                ["orders"], source_inventory=inventory, self_audit=False
            )
            self.assertEqual(result["status"], "HARVESTED")
            ledger = json.loads((root / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
            module_tokens = ledger["modules"]["orders"]["evidence_tokens"]
            self.assertIn("deployable_unit", module_tokens)
            self.assertIn("managed_resource", module_tokens)
            self.assertIn("external_dependency", module_tokens)
            undecided_kinds = {(u["kind"], u["name"]) for u in ledger["undecided"]}
            self.assertIn(("module", "vpc"), undecided_kinds)
            self.assertIn(("provider", "aws"), undecided_kinds)



PROTO_ORDERS = """syntax = "proto3";
package orders.v1;

enum OrderState {
  ORDER_STATE_UNSPECIFIED = 0;
  CREATED = 1;
  PAID = 2;
}

message CreateReq {
  string order_id = 1;
}

message OrderReply {
  string order_id = 1;
  OrderState state = 2;
}

service OrderService {
  rpc CreateOrder(CreateReq) returns (OrderReply);
}
"""


class ProtobufDemandEndToEndTests(unittest.TestCase):
    """S25.73 section 6: a project with only ``orders.proto`` satisfies ``inbound_api_surface``."""

    def test_proto_only_project_satisfies_inbound_api_surface(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "orders.proto").write_text(PROTO_ORDERS, encoding="utf-8")
            facts = [f.to_dict() for f in FactExtractor(root).extract(["orders.proto"])]
            units = SuPartitioner(root).partition_document("orders.proto", PROTO_ORDERS, "tier2_implementation")
            _tables, endpoints, states, tokens = _structural_facts(units)
            modules: dict[str, Any] = {
                "orders": {"endpoints": endpoints, "states": states, "evidence_tokens": tokens}
            }
            basis = applicable_predicates(units, facts)["inbound_api_surface"]
            state = classify_demand_state(DEMAND, modules, False, basis=basis)
        self.assertEqual(endpoints, ["RPC OrderService.CreateOrder"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)


if __name__ == "__main__":
    unittest.main()
