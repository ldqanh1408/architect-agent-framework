"""CodeGraph v1.6.5 behind ``CodeIndexPort`` (P06-64, SPEC_25 S25.60, S03.1).

Unit tests use fake binaries, a mocked ``subprocess.run`` and SQLite fixture databases, so they need no CodeGraph. The
tests marked ``RealCodeGraphTests`` run the real binary found through ``AAF_CODEGRAPH_BIN`` and skip with a reason when it
is absent or is not version 1.6.5.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Sequence
from unittest import mock

import yaml

from architect_framework.application import ports as app_ports
from architect_framework.application.ports import CodeEdge, CodeFile, CodeIndexPort, CodeIndexResult, CodeNode
from architect_framework.application.stages.stage1_bindings import FrameworkModelParser
from architect_framework.application.stages.stage1_code_index import CodeIndexParser, code_index_items, trusted_edges
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage1_parsers import ParserRegistry, default_registry
from architect_framework.infrastructure.code_index import codegraph_adapter as cga
from architect_framework.infrastructure.code_index.codegraph_adapter import (
    CodeGraphAdapter,
    code_index_report,
    read_database,
    resolve_binary,
)

ROOT = Path(__file__).resolve().parents[1]
REAL_BIN = os.environ.get("AAF_CODEGRAPH_BIN", "").strip()
ISOLATION = {
    "CODEGRAPH_DIR": ".cg_aaf",
    "CODEGRAPH_TELEMETRY": "0",
    "DO_NOT_TRACK": "1",
    "CODEGRAPH_NO_UPDATE_CHECK": "1",
    "CODEGRAPH_NO_DAEMON": "1",
    "NO_COLOR": "1",
}
CONTAINER_KINDS = {"import"}


def _i1_violations(items: Sequence[Any]) -> list[Any]:
    return [i for i in items if i.kind not in CONTAINER_KINDS and not i.tokens and not i.undecided_reason]


def _sha(lines: list[str], start: int, end: int) -> str:
    return hashlib.sha256("\n".join(lines[start - 1 : end]).encode("utf-8")).hexdigest()


def _fake_bin(folder: Path, version: str = "1.6.5", init_rc: int = 0) -> str:
    """A stand-in ``codegraph`` that prints ``version`` and exits ``init_rc`` for any other command."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        path = folder / "codegraph.cmd"
        path.write_text(f'@if "%1"=="--version" (echo {version}) else (exit /b {init_rc})\r\n', encoding="utf-8")
    else:
        path = folder / "codegraph"
        path.write_text(
            f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo {version}; else exit {init_rc}; fi\n', encoding="utf-8"
        )
        path.chmod(0o755)
    return str(path)


def _fixture_db(
    path: Path,
    files: Sequence[tuple[str, str, int, str | None]],
    nodes: Sequence[tuple[str, str, str, str, str, str, int, int]],
    edges: Sequence[tuple[str, str, str, str | None]] = (),
    *,
    schema: int = 16,
    meta: dict[str, str] | None = None,
) -> Path:
    """A database with CodeGraph 1.6.5's tables (only the columns the adapter reads)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = {"indexed_with_version": "1.6.5", "indexed_with_extraction_version": "29", "index_state": "complete"}
    metadata.update(meta or {})
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            "CREATE TABLE schema_versions (version INTEGER, applied_at INTEGER, description TEXT);"
            "CREATE TABLE project_metadata (key TEXT, value TEXT, updated_at INTEGER);"
            "CREATE TABLE files (path TEXT, content_hash TEXT, language TEXT, size INTEGER, modified_at REAL,"
            " indexed_at INTEGER, node_count INTEGER, errors TEXT, generated INTEGER);"
            "CREATE TABLE nodes (id TEXT, kind TEXT, name TEXT, qualified_name TEXT, file_path TEXT, language TEXT,"
            " start_line INTEGER, end_line INTEGER);"
            "CREATE TABLE edges (id INTEGER PRIMARY KEY, source TEXT, target TEXT, kind TEXT, metadata TEXT,"
            " line INTEGER, col INTEGER, provenance TEXT);"
            "CREATE TABLE unresolved_refs (id INTEGER PRIMARY KEY, from_node_id TEXT, reference_name TEXT,"
            " reference_kind TEXT, line INTEGER, col INTEGER, candidates TEXT, file_path TEXT, language TEXT,"
            " status TEXT, name_tail TEXT);"
        )
        conn.executemany("INSERT INTO schema_versions VALUES (?, 0, '')", [(1,), (schema,)])
        conn.executemany("INSERT INTO project_metadata VALUES (?, ?, 0)", list(metadata.items()))
        conn.executemany(
            "INSERT INTO files VALUES (?, '', ?, 0, 0, 0, ?, ?, 0)", [(p, lang, n, err) for p, lang, n, err in files]
        )
        conn.executemany("INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", list(nodes))
        conn.executemany(
            "INSERT INTO edges (source, target, kind, metadata, line, col, provenance) VALUES (?, ?, ?, ?, NULL, NULL, NULL)",
            list(edges),
        )
        conn.commit()
    finally:
        conn.close()
    return path


JAVA = "\n".join(
    [
        "package a;",  # 1
        "import java.util.List;",  # 2
        "import local.Helper;",  # 3 (the index names it "./local", a relative spelling: never an external import)
        "public class Order {",  # 4
        "  private int id;",  # 5
        "  public String status;",  # 6
        "  void pay() {}",  # 7
        "}",  # 8
        "enum State { NEW, PAID }",  # 9
        "",
    ]
)
JAVA_NODES = [
    ("file:o", "file", "Order.java", "src/Order.java", "src/Order.java", "java", 1, 11),
    ("ns:a", "namespace", "a", "a", "src/Order.java", "java", 1, 1),
    ("imp:list", "import", "java.util.List", "a::java.util.List", "src/Order.java", "java", 2, 2),
    ("imp:local", "import", "./local", "./local", "src/Order.java", "java", 3, 3),
    ("cls:order", "class", "Order", "a::Order", "src/Order.java", "java", 4, 8),
    ("fld:id", "field", "id", "a::Order::id", "src/Order.java", "java", 5, 5),
    ("fld:status", "field", "status", "a::Order::status", "src/Order.java", "java", 6, 6),
    ("m:pay", "method", "pay", "a::Order::pay", "src/Order.java", "java", 7, 7),
    ("route:x", "route", "GET /orders", "GET /orders", "src/Order.java", "java", 7, 7),
    ("enum:state", "enum", "State", "a::State", "src/Order.java", "java", 9, 9),
    ("em:new", "enum_member", "NEW", "a::State::NEW", "src/Order.java", "java", 9, 9),
    ("em:paid", "enum_member", "PAID", "a::State::PAID", "src/Order.java", "java", 9, 9),
    ("file:b", "file", "broken.go", "broken.go", "broken.go", "go", 1, 2),
    ("file:u", "file", "util.py", "util.py", "util.py", "python", 1, 4),
    ("fn:helper", "function", "helper", "helper", "util.py", "python", 1, 2),
    ("cls:Svc", "class", "Svc", "Svc", "util.py", "python", 3, 4),
]
JAVA_EDGES = [
    ("file:o", "ns:a", "contains", None),
    ("ns:a", "cls:order", "contains", None),
    ("cls:order", "fld:id", "contains", None),
    ("cls:order", "fld:status", "contains", None),
    ("cls:order", "m:pay", "contains", None),
    ("ns:a", "enum:state", "contains", None),
    ("enum:state", "em:new", "contains", None),
    ("enum:state", "em:paid", "contains", None),
    ("m:pay", "fn:helper", "calls", json.dumps({"resolvedBy": "exact-match"})),
    ("m:pay", "cls:Svc", "references", json.dumps({"resolvedBy": "import"})),
    ("cls:order", "m:pay", "calls", json.dumps({"resolvedBy": "exact-match"})),
    ("fn:helper", "cls:Svc", "imports", None),
]
JAVA_FILES = [
    ("src/Order.java", "java", 12, None),
    ("broken.go", "go", 1, json.dumps([{"message": "broken.go: parse produced no symbols", "code": "parse_error"}])),
    ("util.py", "python", 3, None),
]


class BinaryLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.ws, self.home = self.base / "ws", self.base / "home"
        for root, value in ((self.ws, "ws-bin"), (self.home, "user-bin")):
            (root / ".aaf").mkdir(parents=True)
            (root / ".aaf" / "config.json").write_text(json.dumps({"codegraph_bin": value}), encoding="utf-8")

    def test_env_wins_then_workspace_then_user_then_path(self) -> None:
        on_path = _fake_bin(self.base / "bin")
        env = {"AAF_CODEGRAPH_BIN": "env-bin", "PATH": str(self.base / "bin")}
        self.assertEqual(resolve_binary(self.ws, env, self.home), ("env-bin", "environment"))
        env.pop("AAF_CODEGRAPH_BIN")
        self.assertEqual(resolve_binary(self.ws, env, self.home), ("ws-bin", "workspace_file"))
        (self.ws / ".aaf" / "config.json").unlink()
        self.assertEqual(resolve_binary(self.ws, env, self.home), ("user-bin", "user_file"))
        (self.home / ".aaf" / "config.json").unlink()
        found, origin = resolve_binary(self.ws, env, self.home)
        self.assertEqual((Path(found).resolve(), origin), (Path(on_path).resolve(), "detected"))
        self.assertEqual(resolve_binary(self.ws, {}, self.home), ("", "declared_default"))

    def test_wrong_version_is_unavailable_with_a_reason(self) -> None:
        env = {"AAF_CODEGRAPH_BIN": _fake_bin(self.base / "old", version="1.6.4")}
        probe = CodeGraphAdapter(environ=env, home=self.home).probe(self.ws)
        self.assertFalse(probe.available)
        self.assertEqual(probe.version, "1.6.4")
        self.assertIn("1.6.5", probe.error)

    def test_missing_binary_is_unavailable_and_nothing_is_written(self) -> None:
        env = {"AAF_CODEGRAPH_BIN": str(self.base / "absent" / "codegraph")}
        (self.ws / "main.go").write_text("package main\n", encoding="utf-8")
        result = CodeGraphAdapter(environ=env, home=self.home).index_workspace(self.ws, ["main.go"])
        self.assertFalse(result.available)
        self.assertTrue(result.error)
        self.assertFalse((self.ws / ".aaf" / "code-index").exists())
        nothing = CodeGraphAdapter(environ={}, home=self.base / "nohome").probe(None)
        self.assertFalse(nothing.available)
        self.assertIn("AAF_CODEGRAPH_BIN", nothing.error)

    def test_the_matching_version_is_available(self) -> None:
        env = {"AAF_CODEGRAPH_BIN": _fake_bin(self.base / "ok")}
        probe = CodeGraphAdapter(environ=env, home=self.home).probe(self.ws)
        self.assertEqual((probe.available, probe.version, probe.error), (True, "1.6.5", ""))
        self.assertIsInstance(CodeGraphAdapter(), CodeIndexPort)


class _Recorder:
    """Stands in for ``subprocess.run``: answers ``--version`` and records the ``init`` call."""

    def __init__(self, init: Any = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.init = init

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append({"args": list(args), **kwargs})
        if args[1:] == ["--version"]:
            return subprocess.CompletedProcess(args, 0, "1.6.5\n", "")
        if isinstance(self.init, BaseException):
            raise self.init
        return subprocess.CompletedProcess(args, 0, "", "")

    @property
    def inits(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["args"][1:2] == ["init"]]


class IsolatedMirrorTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name) / "ws"
        self.ws.mkdir()
        self.env = {"AAF_CODEGRAPH_BIN": "codegraph-under-test"}

    def _write(self, rel: str, text: str = "x\n") -> str:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return rel

    def test_the_cli_is_never_called_on_a_missing_mirror(self) -> None:
        rec = _Recorder()
        with mock.patch.object(cga.subprocess, "run", rec):
            result = CodeGraphAdapter(environ=self.env)._index("codegraph-under-test", "1.6.5", self.ws / "missing")
        self.assertEqual(rec.inits, [])
        self.assertFalse(result.available)
        self.assertIn("mirror", result.error)
        self.assertFalse((self.ws / "missing").exists())

    def test_init_runs_once_with_the_six_isolation_variables(self) -> None:
        self._write("src/main.go", "package main\n")
        rec = _Recorder()
        with mock.patch.dict(os.environ, {"CODEGRAPH_LSP": "1", "CODEGRAPH_DIR": ".codegraph"}), mock.patch.object(
            cga.subprocess, "run", rec
        ):
            result = CodeGraphAdapter(environ=self.env).index_workspace(self.ws, ["src/main.go"])
        mirror = self.ws.resolve() / ".aaf" / "code-index"
        self.assertEqual(len(rec.inits), 1)
        call = rec.inits[0]
        self.assertEqual(call["args"], ["codegraph-under-test", "init", "--yes", "--local-only", str(mirror)])
        self.assertIs(call["stdin"], subprocess.DEVNULL)
        self.assertTrue(call["timeout"])
        for name, value in ISOLATION.items():
            self.assertEqual(call["env"].get(name), value, name)
        self.assertNotIn("CODEGRAPH_LSP", call["env"])
        self.assertFalse(result.available)  # the stand-in wrote no database
        self.assertIn("database", result.error)

    def test_the_mirror_holds_only_dlang_and_host_files_up_to_4_mib(self) -> None:
        keep = ["a.py", "web/b.tsx", "c.mjs", "svc/d.go", "e.kt", "f.cs", "g.rs", "h.php", "i.rb", "j.rake", "k.c",
                "l.hpp", "m.swift", "n.lua", "ui/App.vue", "ui/App.svelte", "pages/index.astro", "o.java"]
        drop = ["p.dart", "q.scala", "r.r", "s.nix", "t.ex", "u.exs", "Counter.razor", "Index.cshtml", "notes.md",
                "x.yaml", "../outside.py", "/abs.py"]
        for rel in keep + drop[:-2]:
            self._write(rel)
        self._write("big.go", "a" * (4_194_304 + 1))
        stale = self.ws / ".aaf" / "code-index" / "stale.py"
        stale.parent.mkdir(parents=True)
        stale.write_text("old\n", encoding="utf-8")
        with mock.patch.object(cga.subprocess, "run", _Recorder()):
            CodeGraphAdapter(environ=self.env).index_workspace(self.ws, keep + drop + ["big.go", "gone.py"])
        mirror = self.ws / ".aaf" / "code-index"
        copied = sorted(p.relative_to(mirror).as_posix() for p in mirror.rglob("*") if p.is_file())
        self.assertEqual(copied, sorted(keep))

    def test_a_mirror_that_holds_the_workspace_is_refused(self) -> None:
        self._write("a.py")
        with mock.patch.object(cga.subprocess, "run", _Recorder()) as rec:
            result = CodeGraphAdapter(environ=self.env).index_workspace(self.ws, ["a.py"], self.ws)
        self.assertFalse(result.available)
        self.assertEqual(rec.inits, [])
        self.assertTrue((self.ws / "a.py").is_file())


class FailClosedTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.ws = self.base / "ws"
        (self.ws / "src").mkdir(parents=True)
        (self.ws / "src" / "main.go").write_text("package main\n\nfunc main() {}\n", encoding="utf-8")

    def _assert_unparsed(self, result: CodeIndexResult, fragment: str) -> None:
        self.assertFalse(result.available)
        self.assertIn(fragment, result.error)
        text = (self.ws / "src" / "main.go").read_text(encoding="utf-8")
        parser = ParserRegistry(code_index_result=result).for_path("src/main.go")
        assert parser is not None
        items = parser.parse("src/main.go", text)
        self.assertEqual([i.kind for i in items], ["unparsed"])
        self.assertIn(fragment, items[0].undecided_reason)

    def test_a_nonzero_exit_makes_every_code_file_unparsed(self) -> None:
        env = {"AAF_CODEGRAPH_BIN": _fake_bin(self.base / "bin", init_rc=3)}
        self._assert_unparsed(CodeGraphAdapter(environ=env).index_workspace(self.ws, ["src/main.go"]), "exited 3")

    def test_a_timeout_makes_every_code_file_unparsed(self) -> None:
        rec = _Recorder(init=subprocess.TimeoutExpired(["codegraph"], 5))
        with mock.patch.object(cga.subprocess, "run", rec):
            result = CodeGraphAdapter(environ={"AAF_CODEGRAPH_BIN": "cg"}).index_workspace(self.ws, ["src/main.go"])
        self._assert_unparsed(result, "timed out")

    def test_a_junk_database_fails_closed(self) -> None:
        junk = self.base / "junk.db"
        junk.write_bytes(b"this is not a database" * 64)
        self._assert_unparsed(read_database(junk, "cg", "1.6.5"), "database")

    def test_a_schema_or_version_mismatch_fails_closed(self) -> None:
        old = _fixture_db(self.base / "s15.db", JAVA_FILES, JAVA_NODES, schema=15)
        self._assert_unparsed(read_database(old, "cg", "1.6.5"), "schema version 15")
        other = _fixture_db(self.base / "v164.db", JAVA_FILES, JAVA_NODES, meta={"indexed_with_version": "1.6.4"})
        self._assert_unparsed(read_database(other, "cg", "1.6.5"), "indexed_with_version")
        partial = _fixture_db(self.base / "partial.db", JAVA_FILES, JAVA_NODES, meta={"index_state": "indexing"})
        self._assert_unparsed(read_database(partial, "cg", "1.6.5"), "index_state")

    def test_a_missing_binary_leaves_harvested_code_files_unparsed(self) -> None:
        for rel in ("src/Order.java", "ui/App.vue"):
            (self.ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.ws / rel).write_text("x\n", encoding="utf-8")
        inventory = [
            {"path": rel, "rel_path": rel, "tier_role": "tier2_implementation", "disposition": "included"}
            for rel in ("src/main.go", "src/Order.java", "ui/App.vue")
        ]
        with mock.patch.dict(os.environ, {"AAF_CODEGRAPH_BIN": str(self.base / "absent" / "codegraph")}):
            Stage1HarvestService(self.ws).execute_harvest(["core"], source_inventory=inventory, self_audit=False)
        units = json.loads((self.ws / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
        by_path: dict[str, list[dict[str, Any]]] = {}
        for unit in units:
            by_path.setdefault(unit["source_path"], []).extend(unit["structure"])
        self.assertEqual(sorted(by_path), ["src/Order.java", "src/main.go", "ui/App.vue"])
        for rel, items in by_path.items():
            self.assertEqual([i["kind"] for i in items], ["unparsed"], rel)
            self.assertIn("code index unavailable", items[0]["undecided_reason"], rel)


class GraphMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.result = read_database(_fixture_db(Path(tmp.name) / "cg.db", JAVA_FILES, JAVA_NODES, JAVA_EDGES), "cg", "1.6.5")

    def test_the_fixture_database_reads_as_an_immutable_result(self) -> None:
        self.assertTrue(self.result.available, self.result.error)
        self.assertEqual(len(self.result.files), 3)
        self.assertEqual(len(self.result.nodes), len(JAVA_NODES))
        for field in ("files", "nodes", "edges", "unresolved_refs"):
            self.assertIsInstance(getattr(self.result, field), tuple)
        self.assertIsInstance(self.result.files[0], CodeFile)
        self.assertIsInstance(self.result.nodes[0], CodeNode)

    def test_symbols_members_and_external_imports_become_anchored_items(self) -> None:
        lines = JAVA.split("\n")
        items = code_index_items(self.result, "src/Order.java", JAVA)
        got = [(i.kind, i.name, i.line_start, i.line_end, i.tokens, i.members) for i in items]
        self.assertEqual(
            got,
            [
                ("import", "java.util.List", 2, 2, (), ()),
                ("class", "Order", 4, 8, (), ("id", "status")),
                ("method", "pay", 7, 7, (), ()),
                ("state_set", "State", 9, 9, ("lifecycle_state",), ("NEW", "PAID")),
            ],
        )
        self.assertEqual(_i1_violations(items), [])
        for item in items:
            self.assertEqual(item.sha256, _sha(lines, item.line_start, item.line_end))
            if item.kind in ("class", "method"):
                self.assertIn("java", item.undecided_reason)
                self.assertIn(item.kind, item.undecided_reason)

    def test_a_parse_error_file_is_an_error_item_and_an_unknown_file_is_unparsed(self) -> None:
        broken = code_index_items(self.result, "broken.go", "package (\n")
        self.assertEqual([i.kind for i in broken], ["parse_error"])
        self.assertTrue(broken[0].undecided_reason)
        missing = code_index_items(self.result, "src/Other.java", "class Other {}\n")
        self.assertEqual([i.kind for i in missing], ["unparsed"])
        self.assertIn("not in the code index", missing[0].undecided_reason)

    def test_only_trusted_edges_are_kept(self) -> None:
        kinds = sorted((e.source, e.target, e.kind) for e in trusted_edges(self.result))
        self.assertIn(("m:pay", "cls:Svc", "references"), kinds)  # resolvedBy import
        self.assertIn(("cls:order", "m:pay", "calls"), kinds)  # same file
        self.assertIn(("fn:helper", "cls:Svc", "imports"), kinds)
        self.assertNotIn(("m:pay", "fn:helper", "calls"), kinds)  # exact-match across files stays a candidate
        self.assertEqual(sum(1 for k in kinds if k[2] == "contains"), 8)
        self.assertTrue(all(isinstance(e, CodeEdge) for e in trusted_edges(self.result)))


class RegistryTests(unittest.TestCase):
    def test_the_fourteen_languages_and_three_hosts_have_the_code_index_parser(self) -> None:
        bare = ParserRegistry(models=())
        registry = default_registry()
        for path in ("a.java", "a.kt", "a.cs", "a.go", "a.rs", "a.php", "a.rb", "a.rake", "a.c", "a.h", "a.cpp",
                     "a.cc", "a.cxx", "a.hpp", "a.hh", "a.hxx", "a.swift", "a.lua", "a.vue", "a.svelte", "a.astro",
                     "a.py", "a.ts", "a.tsx", "a.js", "a.jsx", "a.mjs", "a.cjs", "a.mts", "a.cts"):
            self.assertIsInstance(bare.for_path(path), CodeIndexParser, path)
            wrapped = registry.for_path(path)
            self.assertIsInstance(wrapped, FrameworkModelParser, path)
            assert isinstance(wrapped, FrameworkModelParser)
            self.assertIsInstance(wrapped.base, CodeIndexParser, path)
        for path in ("a.dart", "a.scala", "a.r", "a.nix", "a.ex", "a.exs", "a.razor", "a.cshtml"):
            self.assertIsNone(bare.for_path(path), path)
            self.assertIsNone(registry.for_path(path), path)
        self.assertIsNone(registry.for_fence("java"))  # JvmParser is retired; a fence without a parser is undecided

    def test_the_transition_layer_keeps_legacy_items_and_adds_only_new_symbols(self) -> None:
        text = "def helper():\n    return 1\nclass Svc:\n    pass\n"
        with tempfile.TemporaryDirectory() as tmp:
            absent_bin = str(Path(tmp) / "absent" / "codegraph")
            prev = app_ports.bind_ports(
                code_index=CodeGraphAdapter(environ={"AAF_CODEGRAPH_BIN": absent_bin}, home=Path(tmp) / "nohome")
            )
            try:
                absent_parser = default_registry().for_path("util.py")
                self.assertIsInstance(absent_parser, FrameworkModelParser)
                assert absent_parser is not None
                unparsed = absent_parser.parse("util.py", text)
                self.assertEqual([(i.kind, i.name) for i in unparsed], [("unparsed", "util.py")])
                self.assertTrue(unparsed[0].undecided_reason)
            finally:
                app_ports.bind_ports(code_index=prev["code_index"])
            result = read_database(_fixture_db(Path(tmp) / "cg.db", JAVA_FILES, JAVA_NODES, JAVA_EDGES), "cg", "1.6.5")
        bare_parser = ParserRegistry(code_index_result=result, models=()).for_path("util.py")
        parser = ParserRegistry(code_index_result=result).for_path("util.py")
        self.assertIsInstance(bare_parser, CodeIndexParser)
        self.assertIsInstance(parser, FrameworkModelParser)
        assert bare_parser is not None and parser is not None
        items = parser.parse("util.py", text)
        self.assertEqual([(i.kind, i.name, i.line_start) for i in items], [("function", "helper", 1), ("class", "Svc", 3)])
        self.assertEqual(
            [(i.kind, i.name, i.line_start) for i in bare_parser.parse("util.py", text)],
            [("function", "helper", 1), ("class", "Svc", 3)],
        )
        self.assertEqual(_i1_violations(items), [])


class _FakeCodeIndex:
    """A ``CodeIndexPort`` that counts calls and answers from a fixed result."""

    def __init__(self, result: CodeIndexResult) -> None:
        self.result = result
        self.workspace_calls: list[list[str]] = []
        self.text_calls = 0

    def probe(self, workspace_root: Path | str | None = None) -> CodeIndexResult:
        return CodeIndexResult(available=True, binary="fake", version="1.6.5")

    def index_workspace(
        self, workspace_root: Path | str, rel_paths: Sequence[str], mirror_dir: Path | str | None = None
    ) -> CodeIndexResult:
        self.workspace_calls.append(list(rel_paths))
        return self.result

    def index_text(self, rel_path: str, text: str) -> CodeIndexResult:
        self.text_calls += 1
        return self.result


class HarvestTests(unittest.TestCase):
    def test_one_harvest_indexes_once_and_code_items_reach_the_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            result = read_database(_fixture_db(ws / "fx" / "cg.db", JAVA_FILES, JAVA_NODES, JAVA_EDGES), "cg", "1.6.5")
            (ws / "src").mkdir()
            (ws / "src" / "Order.java").write_text(JAVA, encoding="utf-8")
            (ws / "broken.go").write_text("package (\n", encoding="utf-8")
            (ws / "util.py").write_text("def helper():\n    return 1\nclass Svc:\n    pass\n", encoding="utf-8")
            inventory = [
                {"path": rel, "rel_path": rel, "tier_role": "tier2_implementation", "disposition": "included"}
                for rel in ("src/Order.java", "broken.go", "util.py")
            ]
            fake = _FakeCodeIndex(result)
            self.assertIsInstance(fake, CodeIndexPort)
            prev = app_ports.bind_ports(code_index=fake)
            try:
                Stage1HarvestService(ws).execute_harvest(["core"], source_inventory=inventory, self_audit=False)
            finally:
                app_ports.bind_ports(code_index=prev["code_index"])
            units = json.loads((ws / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
        self.assertEqual(fake.workspace_calls, [["src/Order.java", "broken.go", "util.py"]])
        self.assertEqual(fake.text_calls, 0)
        kinds = {}
        for unit in units:
            kinds.setdefault(unit["source_path"], []).extend(s["kind"] for s in unit["structure"])
        self.assertEqual(kinds["src/Order.java"], ["import", "class", "method", "state_set"])
        self.assertEqual(kinds["broken.go"], ["parse_error"])
        self.assertEqual(kinds["util.py"], ["function", "class"])


class DoctorAndLayoutTests(unittest.TestCase):
    def test_doctor_reports_code_index_at_the_root_and_keeps_mcp_surface(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"AAF_CODEGRAPH_BIN": str(Path(tmp) / "absent" / "codegraph")}
        ):
            report = ArchitectMcpServer(Path(tmp), contracts_dir=ROOT / "contracts").architect_doctor()
        block = report["code_index"]
        self.assertTrue(
            {"tool", "binary", "expected_version", "version", "available", "error", "languages"} <= set(block)
        )
        self.assertEqual((block["tool"], block["expected_version"], block["available"]), ("codegraph", "1.6.5", False))
        self.assertTrue(block["error"])
        self.assertEqual(block["status"], "warning")
        self.assertEqual(len(block["languages"]), 17)
        self.assertNotIn("code_index", report["mcp_surface"])
        self.assertEqual(set(report["mcp_surface"]), {"tool_count", "tools"})
        self.assertEqual(code_index_report(None, {}, Path(tmp) / "nohome")["available"], False)

    def test_layout_declares_code_index_dir(self) -> None:
        layout = yaml.safe_load((ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))
        self.assertEqual(layout["paths"]["code_index_dir"], "code-index")

    def test_runtime_config_reports_the_binary_and_its_origin(self) -> None:
        from architect_framework.interfaces.runtime_config import runtime_configuration

        with tempfile.TemporaryDirectory() as tmp:
            doc = runtime_configuration(tmp, ROOT, {"AAF_CODEGRAPH_BIN": "cg-env"}, home=Path(tmp) / "h")
            none = runtime_configuration(tmp, ROOT, {}, home=Path(tmp) / "h")
        row = next(r for r in doc["settings"] if r["setting"] == "code_index.binary")
        self.assertEqual((row["value"], row["origin"]), ("cg-env", "environment"))
        row = next(r for r in none["settings"] if r["setting"] == "code_index.binary")
        self.assertEqual((row["value"], row["origin"]), ("", "declared_default"))

    def test_no_url_and_no_broad_except_in_shipped_code_index_modules(self) -> None:
        for rel in (
            "architect_framework/infrastructure/code_index/codegraph_adapter.py",
            "architect_framework/application/stages/stage1_code_index.py",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("http://", text, rel)
            self.assertNotIn("https://", text, rel)
            self.assertNotIn("except Exception", text, rel)

    def test_no_module_level_application_imports_in_codegraph_and_asset_resolver(self) -> None:
        def _is_type_checking_guard(node: ast.If) -> bool:
            test = node.test
            return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
                isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
            )

        def _scan_module_stmts(stmts: list[ast.stmt]) -> list[str]:
            found: list[str] = []
            for node in stmts:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(node, ast.If) and _is_type_checking_guard(node):
                    continue
                if isinstance(node, ast.Import):
                    found.extend(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    found.append(node.module)
                else:
                    for field in ("body", "orelse", "handlers", "finalbody"):
                        sub = getattr(node, field, None)
                        if isinstance(sub, list):
                            for item in sub:
                                if isinstance(item, ast.ExceptHandler):
                                    found.extend(_scan_module_stmts(item.body))
                                elif isinstance(item, ast.stmt):
                                    found.extend(_scan_module_stmts([item]))
            return found

        violations: list[tuple[str, str]] = []
        for rel in (
            "architect_framework/infrastructure/code_index/codegraph_adapter.py",
            "architect_framework/infrastructure/skills/asset_resolver.py",
        ):
            tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"), filename=rel)
            for mod in _scan_module_stmts(tree.body):
                if mod == "architect_framework.application" or mod.startswith("architect_framework.application."):
                    violations.append((rel, mod))
        self.assertEqual(violations, [], f"Unexpected module-level application imports: {violations}")


SAMPLES: dict[str, str] = {
    "py/app.py": "import os\n\n\ndef handler(event):\n    return os.getcwd()\n\n\nclass Store:\n    def get(self):\n        return 1\n",
    "js/util.js": "import fs from 'fs'\n\nexport function readIt(p) {\n  return fs.readFileSync(p)\n}\n",
    "ts/model.ts": "import { z } from 'zod'\n\nexport interface Order {\n  id: number\n  total: number\n}\n\nexport enum Status {\n  Open = 'open',\n  Closed = 'closed',\n}\n",
    "ts/View.tsx": "import React from 'react'\n\nexport function View() {\n  return <div />\n}\n",
    "java/Order.java": "package shop;\n\nimport java.util.List;\n\npublic class Order {\n  private int id;\n  void pay() {}\n}\n",
    "kt/Money.kt": "package shop\n\nimport java.math.BigDecimal\n\nclass Money(val amount: BigDecimal) {\n  fun add(o: Money): Money = Money(amount + o.amount)\n}\n",
    "cs/Orders.cs": "using System;\n\nnamespace Shop\n{\n    public class Orders\n    {\n        public int Count;\n        public void Add() { }\n    }\n}\n",
    "go/main.go": "package main\n\nimport \"fmt\"\n\ntype User struct {\n\tName string\n}\n\nfunc main() {\n\tfmt.Println(User{})\n}\n",
    "rs/lib.rs": "use std::fmt;\n\npub struct Point {\n    pub x: i32,\n}\n\npub fn origin() -> Point {\n    Point { x: 0 }\n}\n",
    "php/User.php": "<?php\n\nnamespace App;\n\nclass User\n{\n    public $role;\n\n    public function name() { return 'x'; }\n}\n",
    "rb/user.rb": "require 'json'\n\nclass User\n  def name\n    'x'\n  end\nend\n",
    "c/util.c": "#include <stdio.h>\n\nint add(int a, int b) {\n    return a + b;\n}\n",
    "cpp/shape.cpp": "#include <string>\n\nclass Shape {\npublic:\n    int sides;\n};\n\nint area() {\n    return 0;\n}\n",
    "swift/Order.swift": "import Foundation\n\nstruct SwiftOrder {\n    let id: Int\n}\n\nfunc total() -> Int {\n    return 0\n}\n",
    "lua/init.lua": "local M = {}\n\nfunction M.setup()\n  return true\nend\n\nreturn M\n",
    "ui/App.vue": "<template>\n  <div>{{ msg }}</div>\n</template>\n<script setup lang=\"ts\">\nimport { ref } from 'vue'\nconst msg = ref('hi')\nfunction greet() {\n  return msg.value\n}\n</script>\n",
    "ui/Counter.svelte": "<script>\n  import { onMount } from 'svelte'\n  let count = 0\n  function inc() {\n    count += 1\n  }\n</script>\n\n<button on:click={inc}>{count}</button>\n",
    "pages/index.astro": "---\nimport Layout from '../layouts/Layout.astro'\nconst title = 'Home'\nfunction helper() {\n  return title\n}\n---\n<Layout title={title} />\n",
    "dart/main.dart": "void main() {\n  print('x');\n}\n",
    "razor/Counter.razor": "@page \"/counter\"\n<h1>Counter</h1>\n@code {\n  int count;\n}\n",
}
HOST_FUNCTIONS = {"ui/App.vue": ("greet", 7, 9), "ui/Counter.svelte": ("inc", 4, 6), "pages/index.astro": ("helper", 4, 6)}


@unittest.skipUnless(REAL_BIN, "AAF_CODEGRAPH_BIN is not set; the real CodeGraph 1.6.5 binary is absent")
class RealCodeGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        probe = CodeGraphAdapter().probe(None)
        if not probe.available:
            raise unittest.SkipTest(f"AAF_CODEGRAPH_BIN does not run CodeGraph 1.6.5: {probe.error}")

    def test_two_cold_runs_are_identical_isolated_and_line_exact(self) -> None:
        home_codegraph = Path.home() / ".codegraph"
        home_had_codegraph = home_codegraph.exists()
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            for rel, text in SAMPLES.items():
                (ws / rel).parent.mkdir(parents=True, exist_ok=True)
                (ws / rel).write_bytes(text.encode("utf-8"))
            before = {p.relative_to(ws).as_posix(): p.read_bytes() for p in ws.rglob("*") if p.is_file()}
            adapter = CodeGraphAdapter()
            first = adapter.index_workspace(ws, sorted(SAMPLES))
            self.assertTrue(first.available, first.error)
            mirror = ws / ".aaf" / "code-index"
            self.assertTrue((mirror / ".cg_aaf" / "codegraph.db").is_file())
            mirrored = sorted(
                p.relative_to(mirror).as_posix() for p in mirror.rglob("*") if p.is_file() and ".cg_aaf" not in p.parts
            )
            self.assertEqual(mirrored, sorted(r for r in SAMPLES if not r.endswith((".dart", ".razor"))))
            second = adapter.index_workspace(ws, sorted(SAMPLES))
            self.assertTrue(second.available, second.error)
            self.assertEqual(first.nodes, second.nodes)
            self.assertEqual(first.edges, second.edges)
            self.assertEqual(first.files, second.files)
            after = {
                p.relative_to(ws).as_posix(): p.read_bytes()
                for p in ws.rglob("*")
                if p.is_file() and not p.relative_to(ws).as_posix().startswith(".aaf/")
            }
            self.assertEqual(after, before)
            self.assertEqual([p for p in ws.rglob(".codegraph")], [])
            indexed = {f.path for f in first.files}
            for rel, text in SAMPLES.items():
                lines = text.split("\n")
                items = code_index_items(first, rel, text)
                if rel.endswith((".dart", ".razor")):
                    self.assertNotIn(rel, indexed)
                    continue
                self.assertIn(rel, indexed)
                self.assertTrue(items, rel)
                self.assertNotIn("unparsed", [i.kind for i in items], rel)
                self.assertNotIn("parse_error", [i.kind for i in items], rel)
                self.assertEqual(_i1_violations(items), [], rel)
                for item in items:
                    self.assertLessEqual(item.line_end, len(lines), (rel, item))
                    self.assertEqual(item.sha256, _sha(lines, item.line_start, item.line_end), (rel, item))
            for rel, (name, start, end) in HOST_FUNCTIONS.items():
                spans = [(i.line_start, i.line_end) for i in code_index_items(first, rel, SAMPLES[rel]) if i.name == name]
                self.assertEqual(spans, [(start, end)], rel)
        if not home_had_codegraph:
            self.assertFalse(home_codegraph.exists(), "~/.codegraph was created")

    def test_index_text_serves_a_loose_caller(self) -> None:
        text = SAMPLES["go/main.go"]
        parser = default_registry().for_path("svc/main.go")
        assert parser is not None
        items = parser.parse("svc/main.go", text)
        self.assertEqual([(i.kind, i.name) for i in items], [("import", "fmt"), ("struct", "User"), ("function", "main")])
        self.assertEqual(_i1_violations(items), [])


if __name__ == "__main__":
    unittest.main()
