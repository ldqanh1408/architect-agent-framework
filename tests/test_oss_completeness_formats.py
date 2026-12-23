"""P06-87 (CF-73, S25.73): Pure-Python offline OSS completeness formats, XML safety, encoding, and secret patterns.

Covers all six test groups of S25.73 section 6:
1. Lock, BOM, license, and single-importer / domain-pure probes.
2. defusedxml XXE, DTD, and Billion Laughs rejection in Stage 0 XML readers.
3. Dockerfile / Containerfile / *.dockerfile Stage 0 + Stage 1 + fence + coverage (never deployable_unit).
4. Protobuf (.proto, proto2/proto3/Editions, nested types, fence, ANTLR line spans, syntax errors, demand satisfaction).
5. charset-normalizer strict decoding (UTF-16 LE/BE BOM, Windows-1252, Latin-1, binary NUL fail-closed).
6. Expanded stdlib credential_patterns detection, redaction, and zero false positives on normal strings.
"""

from __future__ import annotations

import ast
import codecs
import hashlib
import importlib.metadata
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from architect_framework.application.stages import stage1_coverage
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner, decode_source_bytes
from architect_framework.application.stages.stage1_demand_policy import (
    DEMAND_STATE_SATISFIED,
    applicable_predicates,
    classify_demand_state,
)
from architect_framework.application.stages.stage1_ledger import _structural_facts
from architect_framework.application.stages.stage1_parsers import default_registry
from architect_framework.application.stages.stage1_parsers_base import (
    DOMAIN_ENTITY,
    INBOUND_PORT,
    LIFECYCLE,
    ParsedItem,
)
from architect_framework.application.stages.stage1_units import HarvestDemand, SuPartitioner
from architect_framework.domain.utils.credential_patterns import FORBIDDEN_CONTENT_PATTERNS, redact_credentials
from architect_framework.infrastructure.security.secret_scanner import SecretScanner

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = REPO_ROOT / "architect_framework"
PARSERS_CORPUS = Path(__file__).resolve().parent / "fixtures" / "corpus" / "parsers"

_REQUIRED_OSS = {
    "defusedxml": "0.7.1",
    "dockerfile-parse": "2.0.1",
    "proto-schema-parser": "2.1.0",
    "charset-normalizer": "3.5.3",
}
_FORBIDDEN_LICENSES = ("gpl", "agpl", "lgpl")


def _sha_lines(text: str, start: int, end: int) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return hashlib.sha256("\n".join(lines[start - 1 : end]).encode("utf-8")).hexdigest()


def _imports_of(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".", 1)[0])
    return found


def _assert_i1_and_anchors(test: unittest.TestCase, items: list[ParsedItem], path: str, text: str) -> None:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for item in items:
        test.assertEqual(item.file, path)
        test.assertTrue(1 <= item.line_start <= item.line_end <= len(lines), item)
        test.assertEqual(item.sha256, _sha_lines(text, item.line_start, item.line_end), item)
        test.assertTrue(bool(item.tokens) or bool(item.undecided_reason), f"I1 violation: {item}")


# -- Group 1: Lock, BOM, license, and module boundary probes ---------------------------------------------------------
class LockLicenseAndBoundaryTests(unittest.TestCase):
    def test_four_new_packages_pinned_with_permissive_licenses_and_bounded_transitives(self) -> None:
        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        deps = pyproject["project"]["dependencies"]
        for pkg, ver in _REQUIRED_OSS.items():
            self.assertIn(f"{pkg}=={ver}", deps)
            dist = importlib.metadata.distribution(pkg)
            self.assertEqual(dist.version, ver)
            reqs = [r.split(";")[0].strip() for r in (dist.requires or []) if "extra ==" not in r]
            if pkg == "proto-schema-parser":
                self.assertEqual([r.split()[0].split(">")[0].split("=")[0].split("<")[0].lower() for r in reqs], ["antlr4-python3-runtime"])
            else:
                self.assertEqual(reqs, [], pkg)

        bom = json.loads((REPO_ROOT / "BOM.json").read_text(encoding="utf-8"))
        by_name = {c["name"]: c for c in bom["components"]}
        for pkg, ver in _REQUIRED_OSS.items():
            self.assertIn(pkg, by_name)
            self.assertEqual(by_name[pkg]["version"], ver)
            lic = str(by_name[pkg]["license"]).lower()
            self.assertTrue(lic and not any(bad in lic for bad in _FORBIDDEN_LICENSES), (pkg, lic))
        self.assertIn("antlr4-python3-runtime", by_name)
        for comp in bom["components"]:
            lic = str(comp["license"]).lower()
            self.assertFalse(any(bad in lic for bad in _FORBIDDEN_LICENSES), comp)

    def test_pin_dependencies_offline_check_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "pin_dependencies.py"), "--check", "--offline"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_single_importer_boundaries_and_domain_pure_credential_patterns(self) -> None:
        proto_importers: list[str] = []
        docker_importers: list[str] = []
        raw_et_callers: list[str] = []
        for py_file in sorted(PACKAGE_DIR.rglob("*.py")):
            rel = py_file.relative_to(PACKAGE_DIR).as_posix()
            mods = _imports_of(py_file)
            if "proto_schema_parser" in mods or "antlr4" in mods:
                proto_importers.append(rel)
            if "dockerfile_parse" in mods:
                docker_importers.append(rel)
            source = py_file.read_text(encoding="utf-8")
            if "xml.etree.ElementTree" in source and "fromstring" in source:
                raw_et_callers.append(rel)
        self.assertEqual(proto_importers, ["application/stages/stage1_parsers_proto.py"])
        self.assertEqual(docker_importers, ["application/stages/stage1_parsers_dockerfile.py"])
        self.assertEqual(raw_et_callers, [])

        cred_imports = _imports_of(PACKAGE_DIR / "domain" / "utils" / "credential_patterns.py")
        self.assertLessEqual(cred_imports, set(sys.stdlib_module_names) | {"__future__"})


# -- Group 2: defusedxml XML safety ----------------------------------------------------------------------------------
class DefusedXmlSafetyTests(unittest.TestCase):
    def _extract_single(self, filename: str, content: str) -> tuple[set[str], set[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / filename).write_text(content, encoding="utf-8")
            facts = FactExtractor(tmp).extract([filename])
        roles = {f.value for f in facts if f.kind == "file_role"}
        deps = {f.value for f in facts if f.kind == "dependency"}
        return roles, deps

    def test_xxe_billion_laughs_and_doctype_are_refused_cleanly(self) -> None:
        xxe_pom = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE project [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            "<project><dependencies><dependency><artifactId>&xxe;</artifactId></dependency></dependencies></project>"
        )
        billion_laughs_pom = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
            "<project><dependencies><dependency><artifactId>&lol2;</artifactId></dependency></dependencies></project>"
        )
        doctype_csproj = '<!DOCTYPE Project><Project><ItemGroup><PackageReference Include="Dapper" /></ItemGroup></Project>'
        doctype_pkg = '<!DOCTYPE packages><packages><package id="EntityFramework" /></packages>'

        for filename, payload in (
            ("pom.xml", xxe_pom),
            ("pom.xml", billion_laughs_pom),
            ("app.csproj", doctype_csproj),
            ("packages.config", doctype_pkg),
        ):
            with self.subTest(filename=filename, head=payload[:40]):
                roles, deps = self._extract_single(filename, payload)
                self.assertIn("unparsed:ValueError", roles)
                self.assertEqual(deps, set())

    def test_valid_xml_with_bom_still_extracts_dependencies(self) -> None:
        pom = (
            "\ufeff<?xml version='1.0' encoding='UTF-8'?>\n"
            "<project><packaging>jar</packaging><dependencies>"
            "<dependency><artifactId>spring-boot-starter-web</artifactId></dependency>"
            "</dependencies></project>\n"
        )
        roles, deps = self._extract_single("pom.xml", pom)
        self.assertNotIn("unparsed:ValueError", roles)
        self.assertEqual(deps, {"spring-boot-starter-web"})


# -- Group 3: Dockerfile Stage 0 + Stage 1 + coverage + fence --------------------------------------------------------
class DockerfileParsingTests(unittest.TestCase):
    DOCKERFILE = (
        "# Multi-stage build\n"
        "FROM --platform=$BUILDPLATFORM python:3.12-slim AS builder\n"
        "WORKDIR /app\n"
        "RUN pip install .\n"
        "\n"
        "FROM alpine:3.20\n"
        "COPY --from=builder /app /app\n"
        "EXPOSE 8080 8443/tcp\n"
    )

    def test_stage0_dockerfile_facts_and_variants(self) -> None:
        for rel in ("Dockerfile", "Containerfile", "deploy/api.dockerfile", "Dockerfile.prod"):
            with self.subTest(rel=rel):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(self.DOCKERFILE, encoding="utf-8")
                    facts = FactExtractor(tmp).extract([rel])
                infra = {f.value for f in facts if f.kind == "infra_resource"}
                self.assertEqual(
                    infra,
                    {
                        "docker:base:python",
                        "docker:stage:builder",
                        "docker:base:alpine",
                        "docker:port:8080",
                        "docker:port:8443/tcp",
                    },
                )

    def test_stage1_dockerfile_items_spans_i1_and_no_deployable_unit(self) -> None:
        registry = default_registry()
        for rel in ("Dockerfile", "Containerfile", "svc/Dockerfile.prod", "svc/app.dockerfile"):
            parser = registry.for_path(rel)
            self.assertIsNotNone(parser, rel)
            assert parser is not None
            items = parser.parse(rel, self.DOCKERFILE)
            _assert_i1_and_anchors(self, items, rel, self.DOCKERFILE)
            summary = [(i.kind, i.name, i.line_start, i.line_end, i.tokens, bool(i.undecided_reason)) for i in items]
            self.assertEqual(
                summary,
                [
                    ("build_stage", "builder", 2, 2, (), True),
                    ("build_stage", "base:alpine", 6, 6, (), True),
                    ("exposed_port", "8080", 8, 8, (), True),
                    ("exposed_port", "8443/tcp", 8, 8, (), True),
                ],
                rel,
            )
            for item in items:
                self.assertNotIn("deployable_unit", item.tokens)

    def test_dockerfile_is_not_unparsed_in_partitioner_and_coverage_counts_it(self) -> None:
        self.assertTrue(stage1_coverage._could_carry_structure("Dockerfile"))
        self.assertTrue(stage1_coverage._could_carry_structure("Dockerfile.prod"))
        with tempfile.TemporaryDirectory() as tmp:
            units = SuPartitioner(tmp).partition_document("Dockerfile", self.DOCKERFILE, "tier2_implementation")
        self.assertTrue(units)
        kinds = [s["kind"] for u in units for s in u.structure]
        self.assertNotIn("unparsed", kinds)
        self.assertIn("build_stage", kinds)
        self.assertIn("exposed_port", kinds)

    def test_dockerfile_fences_and_malformed_and_empty_never_touch_disk(self) -> None:
        md = "# Build\n\n```dockerfile\nFROM python:3.12-slim AS builder\nEXPOSE 8080\n```\n"
        registry = default_registry()
        md_parser = registry.for_path("README.md")
        assert md_parser is not None
        md_items = md_parser.parse("README.md", md)
        stages = [i for i in md_items if i.kind == "build_stage"]
        ports = [i for i in md_items if i.kind == "exposed_port"]
        self.assertEqual([(s.name, s.line_start, s.line_end) for s in stages], [("builder", 4, 4)])
        self.assertEqual([(p.name, p.line_start, p.line_end) for p in ports], [("8080", 5, 5)])

        parser = registry.for_path("Dockerfile")
        assert parser is not None
        self.assertEqual(parser.parse("Dockerfile", ""), [])
        bad_items = parser.parse("Dockerfile", "FROM\nEXPOSE\n")
        self.assertEqual([i.kind for i in bad_items], ["parse_error", "parse_error"])


# -- Group 4: Protobuf (.proto, proto2/proto3/Editions, fence, error, demand) ----------------------------------------
class ProtobufParsingTests(unittest.TestCase):
    ORDERS_PROTO = (
        'syntax = "proto3";\n'
        "package orders.v1;\n"
        "\n"
        "enum OrderState {\n"
        "  ORDER_STATE_UNSPECIFIED = 0;\n"
        "  CREATED = 1;\n"
        "  PAID = 2;\n"
        "}\n"
        "\n"
        "message CreateReq {\n"
        "  string order_id = 1;\n"
        "  repeated string item_skus = 2;\n"
        "  map<string, int32> labels = 3;\n"
        "  oneof payment {\n"
        "    string card_id = 4;\n"
        "    string iban = 5;\n"
        "  }\n"
        "  message NestedLine {\n"
        "    string sku = 1;\n"
        "  }\n"
        "  enum NestedPriority {\n"
        "    NORMAL = 0;\n"
        "    RUSH = 1;\n"
        "  }\n"
        "}\n"
        "\n"
        "service OrderService {\n"
        "  rpc CreateOrder(CreateReq) returns (OrderReply);\n"
        "}\n"
    )

    def test_proto3_rpc_messages_enums_nested_and_exact_antlr_spans(self) -> None:
        parser = default_registry().for_path("orders.proto")
        self.assertIsNotNone(parser)
        assert parser is not None
        items = parser.parse("orders.proto", self.ORDERS_PROTO)
        _assert_i1_and_anchors(self, items, "orders.proto", self.ORDERS_PROTO)
        by_name = {i.name: i for i in items}
        self.assertEqual(
            set(by_name),
            {"OrderState", "CreateReq", "CreateReq.NestedLine", "CreateReq.NestedPriority", "RPC OrderService.CreateOrder"},
        )
        rpc = by_name["RPC OrderService.CreateOrder"]
        self.assertEqual((rpc.kind, rpc.tokens, rpc.line_start, rpc.line_end), ("endpoint", (INBOUND_PORT, "grpc_proto"), 28, 28))
        msg = by_name["CreateReq"]
        self.assertEqual((msg.kind, msg.tokens, msg.line_start, msg.line_end), ("entity", (DOMAIN_ENTITY, "grpc_proto"), 10, 25))
        self.assertEqual(msg.members, ("order_id", "item_skus", "labels", "card_id", "iban"))
        nested_msg = by_name["CreateReq.NestedLine"]
        self.assertEqual((nested_msg.kind, nested_msg.members, nested_msg.line_start, nested_msg.line_end), ("entity", ("sku",), 18, 20))
        nested_enum = by_name["CreateReq.NestedPriority"]
        self.assertEqual((nested_enum.kind, nested_enum.members, nested_enum.line_start, nested_enum.line_end), ("state_set", ("NORMAL", "RUSH"), 21, 24))
        state = by_name["OrderState"]
        self.assertEqual((state.kind, state.tokens, state.line_start, state.line_end), ("state_set", (LIFECYCLE,), 4, 8))
        self.assertEqual(state.members, ("ORDER_STATE_UNSPECIFIED", "CREATED", "PAID"))

    def test_proto2_and_editions_parse_cleanly(self) -> None:
        parser = default_registry().for_path("schema.proto")
        assert parser is not None
        proto2 = (
            'syntax = "proto2";\n'
            "message Legacy {\n"
            "  required string id = 1;\n"
            "  optional int32 count = 2;\n"
            "}\n"
        )
        edition = (
            'edition = "2023";\n'
            "message Invoice {\n"
            "  string invoice_id = 1;\n"
            "}\n"
            "service Billing {\n"
            "  rpc Issue(Invoice) returns (Invoice);\n"
            "}\n"
        )
        p2_items = parser.parse("legacy.proto", proto2)
        _assert_i1_and_anchors(self, p2_items, "legacy.proto", proto2)
        self.assertEqual([(i.kind, i.name, i.members) for i in p2_items], [("entity", "Legacy", ("id", "count"))])

        ed_items = parser.parse("billing.proto", edition)
        _assert_i1_and_anchors(self, ed_items, "billing.proto", edition)
        self.assertEqual(
            [(i.kind, i.name, i.line_start, i.line_end) for i in ed_items],
            [("entity", "Invoice", 2, 4), ("endpoint", "RPC Billing.Issue", 6, 6)],
        )

    def test_proto_fence_and_syntax_error_line_reporting(self) -> None:
        md = "# RPC\n\n```proto\nsyntax = \"proto3\";\nservice S {\n  rpc Ping(Req) returns (Res);\n}\n```\n"
        md_parser = default_registry().for_path("api.md")
        assert md_parser is not None
        md_items = md_parser.parse("api.md", md)
        rpcs = [i for i in md_items if i.kind == "endpoint"]
        self.assertEqual([(r.name, r.line_start, r.line_end) for r in rpcs], [("RPC S.Ping", 6, 6)])

        broken = 'syntax = "proto3";\n\nmessage Broken {\n  string id = ;\n}\n'
        proto_parser = default_registry().for_path("broken.proto")
        assert proto_parser is not None
        broken_items = proto_parser.parse("broken.proto", broken)
        _assert_i1_and_anchors(self, broken_items, "broken.proto", broken)
        self.assertEqual([(i.kind, i.line_start, i.line_end) for i in broken_items], [("parse_error", 4, 4)])
        self.assertIn("line 4", broken_items[0].undecided_reason)

    def test_proto_only_project_satisfies_inbound_api_surface_demand(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "orders.proto").write_text(self.ORDERS_PROTO, encoding="utf-8")
            facts = [f.to_dict() for f in FactExtractor(root).extract(["orders.proto"])]
            units = SuPartitioner(root).partition_document("orders.proto", self.ORDERS_PROTO, "tier2_implementation")
            _tables, endpoints, states, tokens = _structural_facts(units)
            modules = {"orders": {"endpoints": endpoints, "states": states, "evidence_tokens": tokens}}
            basis = applicable_predicates(units, facts)["inbound_api_surface"]
            demand = HarvestDemand("DEM-0001", "orders", "modules.orders.inbound_api_surface", "inbound_api_surface")
            state = classify_demand_state(demand, modules, False, basis=basis)
        self.assertEqual(endpoints, ["RPC OrderService.CreateOrder"])
        self.assertEqual(basis, "structure:endpoint")
        self.assertEqual(state, DEMAND_STATE_SATISFIED)


# -- Group 5: strict encoding & binary rejection (SPEC_03 S03.0 / P06-42) --------------------------------------------
class CharsetNormalizerEncodingTests(unittest.TestCase):
    def test_decode_utf16_bom_win1252_latin1_and_reject_binary_nul(self) -> None:
        utf16_le = "hello world\r\nsecond line\r\n".encode("utf-16")
        utf16_be = codecs.BOM_UTF16_BE + "hello world\nsecond line\n".encode("utf-16-be")
        utf8_bom = codecs.BOM_UTF8 + "hello world\r\nsecond line\r\n".encode("utf-8")
        win1252 = "# caf\xe9 notes\r\nprint('ok')\r\n".encode("cp1252")
        binary_nul = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01"

        decoded_le = decode_source_bytes(utf16_le)
        decoded_be = decode_source_bytes(utf16_be)
        decoded_bom = decode_source_bytes(utf8_bom)
        self.assertEqual(decoded_le, "hello world\nsecond line\n")
        self.assertEqual(decoded_be, "hello world\nsecond line\n")
        self.assertEqual(decoded_bom, "hello world\nsecond line\n")
        self.assertNotIn("\r", decoded_le or "")
        self.assertNotIn("\ufeff", decoded_bom or "")
        self.assertEqual(decode_source_bytes(b"line1\rline2\r"), "line1\nline2\n")
        self.assertIsNone(decode_source_bytes(win1252))
        self.assertIsNone(decode_source_bytes(binary_nul))

    def test_stage0_scanner_preserves_raw_sha256_reads_non_utf8_and_skips_binary(self) -> None:
        utf16_raw = "# Orders Spec\r\nShall persist orders.\r\n".encode("utf-16")
        win1252_raw = "# caf\xe9\r\ndef run():\r\n    return 1\r\n".encode("cp1252")
        binary_raw = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "src").mkdir()
            (root / "docs" / "spec.md").write_bytes(utf16_raw)
            (root / "src" / "app.py").write_bytes(win1252_raw)
            (root / "src" / "blob.dat").write_bytes(binary_raw)

            scanner = SourceInventoryScanner(root)
            inv = scanner.scan()

        by_rel = {f["rel_path"]: f for f in inv["files"]}
        self.assertEqual(inv["source_count"], 1)
        self.assertIn("docs/spec.md", by_rel)
        self.assertNotIn("src/app.py", by_rel)
        self.assertNotIn("src/blob.dat", by_rel)
        self.assertEqual(by_rel["docs/spec.md"]["sha256"], hashlib.sha256(utf16_raw).hexdigest())
        self.assertEqual(by_rel["docs/spec.md"]["size_bytes"], len(utf16_raw))
        self.assertEqual(by_rel["docs/spec.md"]["line_count"], 2)
        self.assertNotIn("\x00", scanner._classification_corpus)
        self.assertIn("Shall persist orders.", scanner._classification_corpus)
        skipped_paths = {s["path"]: s["reason"] for s in inv["skipped"]}
        self.assertEqual(skipped_paths.get("src/app.py"), "encoding not supported; save it as UTF-8")
        self.assertEqual(skipped_paths.get("src/blob.dat"), "binary")

    def test_stage0_facts_reads_utf16_manifest_and_flags_binary_manifest(self) -> None:
        utf16_req = "fastapi==0.115.6\r\n".encode("utf-16")
        binary_json = b'{"name": "\x00\x01\x02"}'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_bytes(utf16_req)
            (root / "package.json").write_bytes(binary_json)
            facts = FactExtractor(root).extract(["requirements.txt", "package.json"])
        self.assertIn("fastapi", {f.value for f in facts if f.kind == "dependency"})
        self.assertIn("unparsed:encoding", {f.value for f in facts if f.kind == "file_role"})


# -- Group 6: credential_patterns detection, redaction, and no false positives ---------------------------------------
class CredentialPatternTests(unittest.TestCase):
    def test_new_secret_patterns_detected_and_redacted(self) -> None:
        # Constructed dynamically so this test module never contains a literal secret match.
        samples = {
            "aws_access_key": "AKIA" + "IOSFODNN7EXAMPLE",
            "github_token": "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
            "github_pat": "github_pat_" + "11ABCDEF0123456789abcdef",
            "anthropic_api_key": "sk-ant-" + "api03-1234567890abcdefghij",
            "openai_api_key": "sk-proj-" + "1234567890abcdefghijklmnop",
            "slack_token": "xoxb-" + "1234567890-abcdef1234",
            "stripe_live_key": "sk_live_" + "1234567890abcdef12345678",
            "google_api_key": "AIza" + "SyDaGmWKa4JsXZ-HjGw7ISLn_3namBGewQe",
            "jwt_token": "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
        }
        scanner = SecretScanner()
        pattern_names = {name for name, _ in FORBIDDEN_CONTENT_PATTERNS}
        for name, token in samples.items():
            with self.subTest(pattern=name):
                self.assertIn(name, pattern_names)
                findings = scanner.scan_text(f"value = {token}\n", "synthetic.txt")
                self.assertTrue(any(name in f for f in findings), findings)
                redacted = redact_credentials(f"value = {token}\n", "[REDACTED]")
                self.assertNotIn(token, redacted)
                self.assertIn("[REDACTED]", redacted)

    def test_benign_strings_do_not_trigger_false_positives(self) -> None:
        benign = "\n".join(
            [
                "sha256: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                "commit: 41937dea8f1a2b3c4d5e6f708192a3b4c5d6e7f8",
                "uuid: 550e8400-e29b-41d4-a716-446655440000",
                "identifier: order_service_create_request_v1",
                "placeholder: API_KEY=replace_me",
                "short_b64: eyJ.abc.def",
            ]
        )
        self.assertEqual(SecretScanner().scan_text(benign, "benign.txt"), [])


if __name__ == "__main__":
    unittest.main()
