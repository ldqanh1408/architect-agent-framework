"""Stage 3 task graph and waves, derived from the approved plan (task M4-02).

The graph's nodes are the preview's pages (gating) and its deferred slots (optional). Which page precedes which is
read from the page relations the plan already carries (source, context, kind) under the rules of
``contracts/pipeline-fsm.yml`` ``dispatch.wave.task_graph``. A node's wave is its longest dependency chain, and a wave
is split into batches no larger than the host's ``max_parallel``: no wave size is written here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from architect_framework.domain.errors import SchemaError


@dataclass(frozen=True)
class TaskNode:
    task_id: str  # the page path
    node: Mapping[str, Any]
    gating: bool
    depends_on: tuple[str, ...]
    level: int


def _rank(rules: Mapping[str, Any], source: str) -> int:
    order = [str(s) for s in rules.get("source_order") or []]
    return order.index(source) if source in order else len(order)


def build_task_graph(
    pages: Iterable[Mapping[str, Any]], deferred: Iterable[Mapping[str, str]], rules: Mapping[str, Any]
) -> list[TaskNode]:
    """Dependencies and levels for ``pages`` and ``deferred`` slots; deterministic for a given plan."""
    prerequisite = {str(k) for k in rules.get("prerequisite_kinds") or []}
    nodes = sorted(
        (dict(n) for n in pages if n.get("path")),
        key=lambda n: (_rank(rules, str(n.get("source", ""))), n.get("kind") not in prerequisite, str(n["path"])),
    )
    prereqs = [n for n in nodes if n.get("kind") in prerequisite]
    levels: dict[str, int] = {}
    graph: list[TaskNode] = []
    for n in nodes:
        rank, is_pre = _rank(rules, str(n.get("source", ""))), n.get("kind") in prerequisite
        deps = tuple(
            str(q["path"])
            for q in prereqs
            if q is not n
            and str(q.get("context", "")) in (str(n.get("context", "")), "")
            and (
                _rank(rules, str(q.get("source", ""))) < rank
                or (not is_pre and _rank(rules, str(q.get("source", ""))) == rank)
            )
        )
        level = 1 + max((levels[d] for d in deps), default=-1)
        if str(n["path"]) in levels:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"plan lists the page {n['path']} twice")
        levels[str(n["path"])] = level
        graph.append(TaskNode(str(n["path"]), n, True, deps, level))
    for slot in sorted(deferred, key=lambda s: str(s["path"])):
        folder = str(slot["path"]).rpartition("/")[0]
        deps = tuple(
            t.task_id
            for t in graph
            if t.node.get("owner_skill") == slot.get("owner") and folder and t.task_id.startswith(folder + "/")
        )
        graph.append(
            TaskNode(str(slot["path"]), dict(slot), False, deps, 1 + max((levels[d] for d in deps), default=-1))
        )
    return graph


def plan_waves(graph: Iterable[TaskNode], max_parallel: int, rules: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Batches of gating pages: one wave per level, each batch at most ``max_parallel`` pages, in dependency order."""
    if max_parallel < 1:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"the harness descriptor gives max_parallel {max_parallel}")
    pages = [t for t in graph if t.gating]
    batches: list[dict[str, Any]] = []
    for wave in sorted({t.level for t in pages}):
        members = [t for t in pages if t.level == wave]
        for i in range(0, len(members), max_parallel):
            chunk = members[i : i + max_parallel]
            batches.append(
                {
                    "batch_id": f"batch_{len(batches)}",
                    "wave": wave,
                    "wave_name": str(rules["wave_label"]).format(wave=wave),
                    "page_count": len(chunk),
                    "pages": [{**t.node, "depends_on": list(t.depends_on)} for t in chunk],
                }
            )
    return batches or [
        {
            "batch_id": "batch_0",
            "wave": 0,
            "wave_name": str(rules["wave_label"]).format(wave=0),
            "page_count": 0,
            "pages": [],
        }
    ]
