"""Imports read from a code index through ``CodeIndexPort`` by one shared module (P06-56, SPEC_25 S25.23).

The index results are built here the way CodeGraph 1.6.5 reports them (measured against the real binary): one
``import`` node per static import, and an unresolved ``calls`` reference, without its argument, for ``require(...)``,
``import(...)`` and ``importlib.import_module(...)``.
"""

from __future__ import annotations

import unittest

from architect_framework.application.ports import (
    CODE_INDEX_LANGUAGE_BY_SUFFIX,
    CodeFile,
    CodeIndexResult,
    CodeNode,
    CodeRef,
)
from architect_framework.application.stages import source_imports
from architect_framework.application.stages.source_imports import (
    IMPORT_NAMES_MATCH_MANIFEST,
    IMPORT_SYNTAXES,
    read_import_lines,
    read_imports,
)


def index(
    files: dict[str, tuple[str, list[str]]], calls: dict[str, list[str]] | None = None, errors: dict[str, str] | None = None
) -> CodeIndexResult:
    """A result with ``files[path] = (language, import names)``; ``calls[path]`` are unresolved call names."""
    code_files, nodes, refs = [], [], []
    for path, (language, names) in files.items():
        code_files.append(CodeFile(path, language, len(names) + 1, (errors or {}).get(path, "")))
        for line, name in enumerate(names, 1):
            nodes.append(CodeNode(f"import:{path}:{line}", "import", name, name, path, language, line, line))
    for path, names in (calls or {}).items():
        refs.extend(CodeRef(f"function:{path}", name, "calls", 1, path) for name in names)
    return CodeIndexResult(True, "", "codegraph", "1.6.5", tuple(code_files), tuple(nodes), (), tuple(refs))


class ImportSyntaxTests(unittest.TestCase):
    def test_python_keeps_the_first_segment_and_drops_relative_imports(self) -> None:
        result = index({"app/a.py": ("python", ["a.b", "c.d", ".", ".x", "MySQLdb", "confluent_kafka"])})
        self.assertEqual(read_imports(result, "app/a.py"), ["a", "c", "mysqldb", "confluent_kafka"])

    def test_a_python_2_file_still_yields_its_imports(self) -> None:
        # `print 'x'` does not stop CodeGraph: the file is indexed with no parse error and its import node is there.
        result = index({"legacy.py": ("python", ["httpx"])})
        self.assertEqual(read_imports(result, "legacy.py"), ["httpx"])

    def test_latin_1_bytes_still_yield_imports(self) -> None:
        result = index({"latin.py": ("python", ["httpx"])})
        self.assertEqual(read_import_lines(result, ["latin.py", "other.py"]), {"latin.py": [("httpx", 1)], "other.py": None})

    def test_script_specifiers_keep_the_package_and_its_scope(self) -> None:
        names = ["express", "side-effect", "@Scope/Pkg/sub", "rxjs/operators", "node:fs", "./local", "/abs", "http://x/y.js"]
        for language in ("javascript", "typescript", "tsx", "vue", "svelte", "astro"):
            result = index({"src/a.x": (language, names)})
            self.assertEqual(
                read_imports(result, "src/a.x"), ["express", "side-effect", "@scope/pkg", "rxjs"], language
            )

    def test_require_or_a_dynamic_import_leaves_the_file_unread(self) -> None:
        # CodeGraph records `require('lodash')` and `import('pg')` only as calls with no specifier.
        for call in ("require", "import"):
            result = index({"src/db.ts": ("typescript", ["express"])}, calls={"src/db.ts": [call]})
            self.assertIsNone(read_imports(result, "src/db.ts"), call)
        other = index({"src/db.ts": ("typescript", ["express"])}, calls={"src/db.ts": ["requireAuth"]})
        self.assertEqual(read_imports(other, "src/db.ts"), ["express"])
        dynamic_py = index({"a.py": ("python", ["importlib"])}, calls={"a.py": ["importlib.import_module"]})
        self.assertIsNone(read_imports(dynamic_py, "a.py"))

    def test_jvm_keeps_two_segments(self) -> None:
        result = index(
            {
                "A.java": ("java", ["org.springframework.boot.SpringApplication", "java.util"]),
                "A.kt": ("kotlin", ["kotlinx.coroutines.flow.Flow"]),
            }
        )
        self.assertEqual(read_imports(result, "A.java"), ["org.springframework", "java.util"])
        self.assertEqual(read_imports(result, "A.kt"), ["kotlinx.coroutines"])

    def test_go_keeps_the_whole_import_path(self) -> None:
        # A single import, then a block with an alias, a `.` import, a `_` import and a comment line.
        names = ["fmt", "github.com/gin-gonic/gin/binding", "strings", "github.com/lib/pq", "example.com/app/internal/gin"]
        result = index({"main.go": ("go", names)})
        self.assertEqual(read_imports(result, "main.go"), [n.lower() for n in names])

    def test_an_absent_index_an_unindexed_file_or_a_parse_error_reads_nothing(self) -> None:
        self.assertIsNone(read_imports(CodeIndexResult(available=False, error="codegraph binary not found"), "a.py"))
        result = index({"a.py": ("python", ["httpx"])}, errors={"a.py": '[{"code": "parse_error", "message": "x"}]'})
        self.assertIsNone(read_imports(result, "big.py"))  # over 4 MiB or outside the workspace: never mirrored
        self.assertIsNone(read_imports(result, "a.py"))

    def test_a_language_without_a_syntax_is_unread_not_empty(self) -> None:
        result = index({"init.lua": ("lua", [])})
        self.assertIsNone(read_imports(result, "init.lua"))

    def test_the_filter_languages_are_read_by_the_code_index(self) -> None:
        self.assertEqual(IMPORT_NAMES_MATCH_MANIFEST, frozenset({"python", "typescript", "javascript", "go"}))
        self.assertLessEqual(IMPORT_NAMES_MATCH_MANIFEST, set(CODE_INDEX_LANGUAGE_BY_SUFFIX.values()))
        self.assertLessEqual(IMPORT_NAMES_MATCH_MANIFEST, set(IMPORT_SYNTAXES))

    def test_the_module_reads_no_source_text(self) -> None:
        text = open(source_imports.__file__, encoding="utf-8").read()
        for banned in ("import ast", "import re", "subprocess", "read_text", "open("):
            self.assertNotIn(banned, text)


if __name__ == "__main__":
    unittest.main()
