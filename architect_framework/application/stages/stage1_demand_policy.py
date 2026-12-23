"""Stage 1 demand applicability: a demand is raised only when the project's facts say its predicate can apply.

The facts are the parsed structure of the source units and the Stage 0 source facts (dependencies, imports, schema
objects, file roles) when they were recorded. A predicate nothing points to is listed as not applicable with the reason;
it is not scored. The vocabulary lives here as data, not in the decision flow.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.application.stages.source_imports import IMPORT_NAMES_MATCH_MANIFEST
from architect_framework.application.stages.stage1_parsers_base import (
    DOMAIN_ENTITY,
    INBOUND_PORT,
    LIFECYCLE,
    OUTBOUND_CALL,
    PERSISTENCE,
)
from architect_framework.application.workspace_layout import control_path

WEB_DEPENDENCIES = frozenset(
    "fastapi flask django starlette aiohttp tornado bottle sanic falcon express koa hapi fastify nestjs next "
    "spring-boot-starter-web spring-webmvc spring-webflux ktor grpc grpcio graphql apollo-server gin echo fiber "
    "actix-web rocket axum openapi swagger chi @sveltejs/kit astro laravel/framework rails railties "
    "microsoft.net.sdk.web microsoft.aspnetcore.app grpc.aspnetcore".split()
)
DB_DEPENDENCIES = frozenset(
    "sqlalchemy psycopg psycopg2 asyncpg pymysql mysqlclient sqlite3 aiosqlite django peewee tortoise-orm pymongo "
    "prisma typeorm sequelize mongoose knex pg mysql mysql2 better-sqlite3 hibernate spring-boot-starter-data-jpa "
    "spring-data-jpa jooq room gorm diesel sqlx sqlmodel flask-sqlalchemy psycopg2-binary mysql-connector-python "
    "hibernate-core illuminate/database activerecord pgx sea-orm microsoft.entityframeworkcore "
    "microsoft.entityframeworkcore.sqlserver microsoft.entityframeworkcore.sqlite npgsql "
    "npgsql.entityframeworkcore.postgresql pomelo.entityframeworkcore.mysql entityframework dapper mongodb.driver "
    "microsoft.data.sqlclient".split()
)
HTTP_CLIENT_DEPENDENCIES = frozenset(
    "requests httpx urllib3 aiohttp axios node-fetch got superagent okhttp retrofit resttemplate webclient "
    "reqwest boto3 stripe kafka-python confluent-kafka pika amqplib kafkajs guzzlehttp/guzzle refit restsharp "
    "confluent.kafka rabbitmq.client spring-kafka spring-rabbit spring-boot-starter-amqp @nestjs/microservices".split()
)
# A PyPI distribution of the vocabulary whose import package has another name, by PEP 503 name. A new PyPI name in the
# vocabulary whose import package is named otherwise needs its entry here.
_IMPORT_NAME = {
    "mysqlclient": "mysqldb",
    "tortoise-orm": "tortoise",
    "kafka-python": "kafka",
    "grpcio": "grpc",
    "psycopg2-binary": "psycopg2",
    "mysql-connector-python": "mysql",
}
_WEB_PATH = re.compile(r"(^|/)(openapi|swagger)[^/]*\.(ya?ml|json)$|\.proto$|\.graphql$", re.I)
_SQL_PATH = re.compile(r"\.sql$", re.I)
_LIFECYCLE_HEADING = re.compile(r"\b(lifecycle|state machine|status transitions?|workflow states?)\b", re.I)
_STATE_ITEMS = frozenset({"state_set"})
_ENTITY_ITEMS = frozenset({"entity", "table", "type", "record"})
# A `structure:<token>` basis names a signal the parser saw without producing the answer; a `structure:<kind>` basis
# names a decided item, which is an answer.
_OPEN_STRUCTURE_BASES = frozenset(
    f"structure:{t}" for t in (INBOUND_PORT, PERSISTENCE, OUTBOUND_CALL, LIFECYCLE, DOMAIN_ENTITY)
)
PREDICATES = (
    "domain_entity_model",
    "inbound_api_surface",
    "outbound_integrations",
    "persistence_schema",
    "lifecycle_state_machine",
)
DEMAND_STATE_SATISFIED = "satisfied"
DEMAND_STATE_ABSENT_ESTABLISHED = "absent_established"
DEMAND_STATE_ABSENT_UNESTABLISHED = "absent_unestablished"
DEMAND_STATE_NOT_APPLICABLE = "not_applicable"
DEMAND_STATES = (
    DEMAND_STATE_SATISFIED,
    DEMAND_STATE_ABSENT_ESTABLISHED,
    DEMAND_STATE_ABSENT_UNESTABLISHED,
    DEMAND_STATE_NOT_APPLICABLE,
)


def load_source_facts(aaf_dir: Path) -> list[dict[str, Any]]:
    """The Stage 0 facts if recorded, else none; a missing or unreadable file means no dependency evidence."""
    path = control_path(aaf_dir, "source_facts")
    if not path.is_file() or path.is_symlink():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    facts = data.get("facts") if isinstance(data, dict) else None
    return [f for f in facts if isinstance(f, dict)] if isinstance(facts, list) else []


def _names(facts: list[dict[str, Any]], kind: str) -> set[str]:
    out: set[str] = set()
    for f in facts:
        if f.get("kind") == kind:
            value = str(f.get("value", "")).lower()
            out.add(value)
            out.update(re.split(r"[.:/@]", value))
    return {x for x in out if x}


def _pep503(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.lower())


def _imported(dependency: str, imports: set[str]) -> bool:
    """Whether some import names ``dependency`` as a whole: the same PEP 503 name (PyPI, npm, a Go module root), the
    distribution's other import name, or a Go package path under the module path."""
    name = dependency.lower()
    wanted = {_pep503(name), _IMPORT_NAME.get(_pep503(name), "")} - {""}
    return any(_pep503(v) in wanted or v.startswith(name + "/") for v in imports)


def applicable_predicates(units: list[Any], facts: list[dict[str, Any]]) -> dict[str, str | None]:
    """Per predicate the evidence that lets it apply, or ``None`` when no fact points to it."""
    # A declared dependency counts only when some source imports it, and only when that can be told: every source
    # language names its imports by its manifest names (IMPORT_NAMES_MATCH_MANIFEST) and every import was read. Else
    # an import cannot be told from its absence and the declaration is all there is to go on.
    languages = _names(facts, "language")
    unread = any(f.get("kind") == "file_role" and f.get("value") == "imports_unread" for f in facts)
    declared = [f for f in facts if f.get("kind") == "dependency"]
    if languages and languages <= IMPORT_NAMES_MATCH_MANIFEST and not unread:
        imports = {str(f.get("value", "")).lower() for f in facts if f.get("kind") == "import"}
        declared = [f for f in declared if _imported(str(f.get("value", "")), imports)]
    deps = _names(declared, "dependency")
    items = [i for u in units for i in getattr(u, "structure", [])]
    kinds = {i["kind"] for i in items if not i.get("undecided_reason")}
    tokens = {t for i in items for t in i.get("tokens", [])}
    paths = [u.source_path for u in units] + [str(f.get("path", "")) for f in facts]
    schema_obj = next(
        (f["value"] for f in facts if f.get("kind") == "schema_object" and str(f.get("value", "")).startswith("sql:")),
        None,
    )

    def dep(group: frozenset[str]) -> str | None:
        hit = sorted(deps & group)
        return f"dependency:{hit[0]}" if hit else None

    def path(rx: re.Pattern[str]) -> str | None:
        return next((f"file:{p}" for p in paths if rx.search(p)), None)

    heading = next((f"heading:{u.heading}" for u in units if _LIFECYCLE_HEADING.search(u.heading)), None)
    return {
        "inbound_api_surface": ("structure:endpoint" if "endpoint" in kinds else None)
        or ("structure:inbound_port" if "inbound_port" in tokens else None)
        or dep(WEB_DEPENDENCIES)
        or path(_WEB_PATH),
        "persistence_schema": ("structure:table" if "table" in kinds else None)
        or ("structure:persistence_requirement" if "persistence_requirement" in tokens else None)
        or (f"schema_object:{schema_obj}" if schema_obj else None)
        or dep(DB_DEPENDENCIES)
        or path(_SQL_PATH),
        "outbound_integrations": ("structure:outbound_call" if "outbound_call" in tokens else None)
        or dep(HTTP_CLIENT_DEPENDENCIES),
        "lifecycle_state_machine": (f"structure:{sorted(kinds & _STATE_ITEMS)[0]}" if kinds & _STATE_ITEMS else None)
        or ("structure:lifecycle_state" if "lifecycle_state" in tokens else None)
        or heading,
        "domain_entity_model": (f"structure:{sorted(kinds & _ENTITY_ITEMS)[0]}" if kinds & _ENTITY_ITEMS else None)
        or ("structure:domain_entity" if "domain_entity" in tokens else None),
    }


def classify_demand_state(
    demand: Any,
    modules: Mapping[str, Any],
    unread_sources: bool,
    *,
    applicable: bool = True,
    basis: str | None = None,
) -> str:
    """Return one of the four distinct S03.1 demand states; they never collapse.

    An unsatisfied demand is ``absent_unestablished`` when some source was unread, or when its basis was seen but not
    answered by any parser: a ``dependency:``, ``schema_object:`` or ``heading:`` basis, or a ``structure:<token>``
    basis from the evidence-token vocabulary (a candidate token, or a token whose answer was not found). Otherwise it
    is ``absent_established``: no basis, a ``file:`` basis (that file's parser read it in full), or a
    ``structure:<kind>`` basis from a decided item, because a decided item (a table, an endpoint, a state set, an
    entity) is an answer the parser did produce; the demand is unsatisfied only because that answer belongs elsewhere.
    """
    if not applicable or getattr(demand, "status", None) == DEMAND_STATE_NOT_APPLICABLE:
        return DEMAND_STATE_NOT_APPLICABLE
    mod = modules.get(demand.context_slug) or {}
    tokens = mod.get("evidence_tokens", [])
    by_predicate = {
        "inbound_api_surface": mod.get("endpoints", []),
        "persistence_schema": mod.get("tables", []),
        "lifecycle_state_machine": mod.get("states", []),
        "domain_entity_model": [t for t in tokens if t == "domain_entity"],
        "outbound_integrations": [t for t in tokens if t == "outbound_call"],
    }
    if by_predicate.get(demand.field_path.rsplit(".", 1)[-1]):
        return DEMAND_STATE_SATISFIED
    read_in_full = basis is None or basis.startswith("file:") or (
        basis.startswith("structure:") and basis not in _OPEN_STRUCTURE_BASES
    )
    if unread_sources or not read_in_full:
        return DEMAND_STATE_ABSENT_UNESTABLISHED
    return DEMAND_STATE_ABSENT_ESTABLISHED


__all__ = [
    "DEMAND_STATES",
    "DEMAND_STATE_ABSENT_ESTABLISHED",
    "DEMAND_STATE_ABSENT_UNESTABLISHED",
    "DEMAND_STATE_NOT_APPLICABLE",
    "DEMAND_STATE_SATISFIED",
    "PREDICATES",
    "applicable_predicates",
    "classify_demand_state",
    "load_source_facts",
]
