"""Sample projects for the golden journeys (task M1-03). Every project starts with no ``.aaf``."""

from __future__ import annotations

import shutil
from pathlib import Path

from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "projects"
PROJECT_NAMES = ("rest_backend", "frontend_app", "documents_only_brief")  # the set the corpus-driven journeys run over
ALL_PROJECTS = (*PROJECT_NAMES, "versioned_api")  # every fixture the sample-projects test checks directly
EXTRA_KIND_PROJECTS = (
    "monorepo_services",
    "cli_library",
    "data_pipeline",
    "infra_only",
    "event_driven",
    "empty_idea",
    "vietnamese_brief",
)
KIND_PROJECTS = (*ALL_PROJECTS, *EXTRA_KIND_PROJECTS)  # every GJ-KINDS-01 fixture `materialize` can copy
PROJECT_VARIANTS = {("documents_only_brief", "essence"): FIXTURES / "documents_only_brief_essence"}

# What a run over `versioned_api` must be able to say about it (S10.9, S11.2): the facts a journey asserts against.
EXPECTED_FACTS = {
    "versioned_api": {
        "openapi_version": "2.1.0",
        "routes": ["/v1/books", "/v2/books", "/v2/books/{id}"],
        "deprecated_routes": ["/v1/books"],
        "route_modules": ["app/server.py"],
    }
}


def materialize(name: str, destination: Path, *, variant: str | None = None) -> Path:
    """Copy one sample project into ``destination`` (a fresh directory) and return its root."""
    source = FIXTURES / name
    if name not in KIND_PROJECTS or not source.is_dir():
        raise ValueError(f"unknown sample project {name!r}; known: {KIND_PROJECTS}")
    root = Path(destination) / name
    shutil.copytree(source, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if variant is not None:
        overlay = PROJECT_VARIANTS.get((name, variant))
        if overlay is None or not overlay.is_dir():
            raise ValueError(f"unknown variant {variant!r} for project {name!r}")
        shutil.copytree(overlay, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return root


_REST_BACKEND_CONTRACT = (
    "# Orders Contract\n\n"
    "The orders service SHALL accept new orders and mark them paid.\n\n"
    "## Interface\n\n"
    "```yaml\n"
    "openapi: 3.0.0\n"
    "info: {title: Orders, version: 1.0.0}\n"
    "paths:\n"
    "  /orders:\n"
    "    get: {summary: List orders}\n"
    "    post: {summary: Create an order}\n"
    "  /orders/{order_id}/pay:\n"
    "    post: {summary: Pay an order}\n"
    "components:\n"
    "  schemas:\n"
    "    Order:\n"
    "      type: object\n"
    "      properties:\n"
    "        id: {type: integer}\n"
    "        customer: {type: string}\n"
    "        total: {type: number}\n"
    "        status: {type: string}\n"
    "```\n\n"
    "## Data\n\n"
    "```sql\n"
    "CREATE TABLE orders (id int, customer text, total float, status text);\n"
    "```\n"
)


def seed_rest_backend_contract(project: Path, *, if_codegraph_absent: bool = False) -> Path:
    """Attach structured OpenAPI + SQL matching `rest_backend` so Stage 1 passes when CodeGraph is absent."""
    if if_codegraph_absent and CodeGraphAdapter().probe(project).available:
        return project
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / "docs" / "orders-contract.md").write_text(_REST_BACKEND_CONTRACT, encoding="utf-8")
    return project
