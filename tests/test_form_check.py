"""Tests for form check in page validation (SPEC_21 S21.1, SPEC_09 S09.5, SPEC_11 S11.5).

Verifies that page validation checks the contract section holds a fenced code block
of the page's form language, that wrong or missing fences fail with ERR-PAGE-STRUCTURE
naming the form and section, and that content correctness is never judged by this check.
"""

from __future__ import annotations

from pathlib import Path
import unittest

from architect_framework.application.stages.stage3_page_validation import (
    check_page_form_fence,
    load_page_classes_catalog,
    validate_page_form,
)
from architect_framework.domain.errors import SchemaError

ROOT = Path(__file__).resolve().parent.parent
PAGE_CLASSES_PATH = ROOT / "contracts" / "page-classes.yml"
FORMS_GUIDANCE_DIR = ROOT / "exported_skills" / "_shared" / "assets" / "forms"


class TestFormCheck(unittest.TestCase):
    """Test suite for form checking in page validation."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = load_page_classes_catalog()
        cls.page_classes = cls.catalog.get("page_classes", {})

    def _sample_page(self, contract_section: str, fence: str, body: str, page_class: str = "api_contract") -> str:
        return (
            f"# Test Page for {page_class}\n\n"
            f"## 1. Overview\nSome intro text.\n\n"
            f"## 2. Requirements\nSome requirements.\n\n"
            f"{contract_section}\n"
            f"```{fence}\n"
            f"{body}\n"
            f"```\n\n"
            f"## 4. Next Steps\nFollow up actions.\n"
        )

    def test_ac1_each_form_has_pass_and_fail_case(self) -> None:
        """AC1: Each form has a pass and a fail case."""
        form_count = 0

        # Mapping of sample passing and failing bodies/fences for each form
        for cid, cdata in self.page_classes.items():
            forms = cdata.get("forms", {})
            if not forms:
                continue
            contract_sec = cdata.get("contract_section", "## 3. Executable Boilerplate")
            for fid, fdata in forms.items():
                form_count += 1
                fence = fdata["fence"]

                # 1. PASS CASE: valid fence and required indicator
                pass_fence = fence
                pass_body = "sample content"
                if fid == "rest_openapi":
                    pass_fence = "yaml"
                    pass_body = "openapi: 3.1.0\ninfo:\n  title: API"
                elif fid == "async_event":
                    pass_fence = "yaml"
                    pass_body = "asyncapi: 3.0.0\ninfo:\n  title: Events"
                elif fid in ("state_machine", "state"):
                    pass_fence = "mermaid"
                    pass_body = "stateDiagram-v2\n[*] --> Active"
                elif fid == "document_schema":
                    pass_fence = "json"
                    pass_body = '{\n  "$schema": "http://json-schema.org/draft-07/schema#",\n  "type": "object"\n}'
                elif fid == "grpc_proto":
                    pass_fence = "protobuf"
                    pass_body = 'syntax = "proto3";\nservice UserApi {}'
                elif fid == "iac_modules":
                    pass_fence = "terraform"
                    pass_body = 'resource "aws_vpc" "main" {}'

                page_pass = self._sample_page(contract_sec, pass_fence, pass_body, page_class=cid)
                result_pass = validate_page_form(
                    page_path=f"docs/{cid}_{fid}.md",
                    content=page_pass,
                    page_class=cid,
                    form=fid,
                    catalog=self.catalog,
                )
                self.assertTrue(
                    result_pass.valid,
                    f"Form '{fid}' in class '{cid}' should pass with fence '{pass_fence}', violations: {result_pass.violations}",
                )
                # check_page_form_fence should not raise for passing case
                check_page_form_fence(
                    page_path=f"docs/{cid}_{fid}.md",
                    content=page_pass,
                    page_class=cid,
                    form=fid,
                    catalog=self.catalog,
                )

                # 2. FAIL CASE: wrong fence language
                fail_fence = "diff" if fence != "diff" else "python"
                fail_body = "some body without correct fence"
                page_fail = self._sample_page(contract_sec, fail_fence, fail_body, page_class=cid)
                result_fail = validate_page_form(
                    page_path=f"docs/{cid}_{fid}_fail.md",
                    content=page_fail,
                    page_class=cid,
                    form=fid,
                    catalog=self.catalog,
                )
                self.assertFalse(result_fail.valid, f"Form '{fid}' in class '{cid}' should fail with fence '{fail_fence}'")
                self.assertGreater(len(result_fail.violations), 0)
                v = result_fail.violations[0]
                self.assertEqual(v.code, "ERR-PAGE-STRUCTURE")
                self.assertEqual(v.form, fid)
                self.assertIn(fid, v.message)
                self.assertIn(contract_sec, v.message)

                # check_page_form_fence must raise SchemaError with ERR-PAGE-STRUCTURE
                with self.assertRaises(SchemaError) as cm:
                    check_page_form_fence(
                        page_path=f"docs/{cid}_{fid}_fail.md",
                        content=page_fail,
                        page_class=cid,
                        form=fid,
                        catalog=self.catalog,
                    )
                self.assertEqual(cm.exception.code, "ERR-PAGE-STRUCTURE")
                self.assertIn(fid, str(cm.exception))

        self.assertEqual(form_count, 37, f"Must have tested exactly 37 forms, found {form_count}")

    def test_special_indicator_fail_cases(self) -> None:
        """Forms requiring specific dialects/headers fail when header is missing despite matching fence."""
        contract_sec = "## 3. Executable Boilerplate"

        # 1. rest_openapi with yaml but no openapi:
        page_no_openapi = self._sample_page(contract_sec, "yaml", "foo: bar\nbaz: 123", page_class="api_contract")
        res = validate_page_form("test.md", page_no_openapi, "api_contract", form="rest_openapi", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertIn("rest_openapi", res.violations[0].message)
        self.assertIn("openapi:", res.violations[0].message)

        # 2. async_event with yaml but no asyncapi:
        page_no_asyncapi = self._sample_page(contract_sec, "yaml", "foo: bar\nbaz: 123", page_class="api_contract")
        res = validate_page_form("test.md", page_no_asyncapi, "api_contract", form="async_event", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertIn("async_event", res.violations[0].message)
        self.assertIn("asyncapi:", res.violations[0].message)

        # 3. state_machine with mermaid but no stateDiagram
        page_no_sd = self._sample_page(contract_sec, "mermaid", "graph TD\n  A --> B", page_class="mechanism")
        res = validate_page_form("test.md", page_no_sd, "mechanism", form="state_machine", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertIn("state_machine", res.violations[0].message)
        self.assertIn("stateDiagram", res.violations[0].message)

        # 4. document_schema with json but no schema
        page_no_schema = self._sample_page(contract_sec, "json", '{"name": "test", "items": [1, 2]}', page_class="data_entity")
        res = validate_page_form("test.md", page_no_schema, "data_entity", form="document_schema", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertIn("document_schema", res.violations[0].message)
        self.assertIn("schema", res.violations[0].message.lower())

    def test_missing_contract_section_fails(self) -> None:
        """Missing contract section fails with ERR-PAGE-STRUCTURE naming the form."""
        page_missing_sec = (
            "# Page Missing Boilerplate\n\n"
            "## 1. Overview\nOverview text\n\n"
            "## 2. Details\nDetails text\n"
        )
        res = validate_page_form("test.md", page_missing_sec, "data_entity", form="relational_ddl", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertEqual(res.violations[0].code, "ERR-PAGE-STRUCTURE")
        self.assertIn("relational_ddl", res.violations[0].message)
        self.assertIn("## 3. Executable Boilerplate", res.violations[0].message)

    def test_missing_fence_in_contract_section_fails(self) -> None:
        """Contract section without any fenced code block fails with ERR-PAGE-STRUCTURE naming the form."""
        page_no_fence = (
            "# Page Without Code Fence\n\n"
            "## 3. Executable Boilerplate\n"
            "There is prose here but no code fence at all.\n"
        )
        res = validate_page_form("test.md", page_no_fence, "data_entity", form="relational_ddl", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertEqual(res.violations[0].code, "ERR-PAGE-STRUCTURE")
        self.assertIn("relational_ddl", res.violations[0].message)

    def test_ac2_content_correctness_never_judged(self) -> None:
        """AC2: Content correctness is never judged by this check."""
        contract_sec = "## 3. Executable Boilerplate"

        # 1. Broken / unparseable SQL still passes
        broken_sql = "THIS IS NOT VALID SQL AT ALL !!! SELECT WHERE FROM ;;; !!!"
        page = self._sample_page(contract_sec, "sql", broken_sql, page_class="data_entity")
        res = validate_page_form("test.md", page, "data_entity", form="relational_ddl", catalog=self.catalog)
        self.assertTrue(res.valid, f"Broken SQL should pass structural check: {res.violations}")

        # 2. Broken YAML with openapi: still passes
        broken_yaml = "openapi: 3.1.0\n  bad indentation:\n[unbalanced brackets {"
        page = self._sample_page(contract_sec, "yaml", broken_yaml, page_class="api_contract")
        res = validate_page_form("test.md", page, "api_contract", form="rest_openapi", catalog=self.catalog)
        self.assertTrue(res.valid, f"Broken YAML with openapi: should pass: {res.violations}")

        # 3. Malformed JSON with $schema still passes
        broken_json = '{"$schema": "http://json-schema.org/draft-07/schema#", broken json: [[{'
        page = self._sample_page(contract_sec, "json", broken_json, page_class="data_entity")
        res = validate_page_form("test.md", page, "data_entity", form="document_schema", catalog=self.catalog)
        self.assertTrue(res.valid, f"Malformed JSON with $schema should pass: {res.violations}")

        # 4. Broken mermaid stateDiagram syntax still passes
        broken_mermaid = "stateDiagram-v2\n broken arrow >>> ??? !!!"
        page = self._sample_page(contract_sec, "mermaid", broken_mermaid, page_class="mechanism")
        res = validate_page_form("test.md", page, "mechanism", form="state_machine", catalog=self.catalog)
        self.assertTrue(res.valid, f"Broken Mermaid stateDiagram should pass: {res.violations}")

        # 5. Broken TypeScript syntax still passes
        broken_ts = "interface Foo { syntax error !!! function() => "
        page = self._sample_page(contract_sec, "typescript", broken_ts, page_class="mechanism")
        res = validate_page_form("test.md", page, "mechanism", form="ui_state_store", catalog=self.catalog)
        self.assertTrue(res.valid, f"Broken TypeScript should pass: {res.violations}")

    def test_fence_language_aliases(self) -> None:
        """Recognizes common language aliases (proto for protobuf, hcl for terraform, etc.)."""
        contract_sec = "## 3. Executable Boilerplate"

        # proto for grpc_proto
        page_proto = self._sample_page(contract_sec, "proto", 'syntax = "proto3";', page_class="api_contract")
        res = validate_page_form("test.md", page_proto, "api_contract", form="grpc_proto", catalog=self.catalog)
        self.assertTrue(res.valid, f"proto alias should be accepted: {res.violations}")

        # hcl for iac_modules
        page_hcl = self._sample_page(contract_sec, "hcl", 'variable "region" {}', page_class="infrastructure_topology")
        res = validate_page_form("test.md", page_hcl, "infrastructure_topology", form="iac_modules", catalog=self.catalog)
        self.assertTrue(res.valid, f"hcl alias should be accepted: {res.violations}")

        # yml for yaml
        page_yml = self._sample_page(contract_sec, "yml", "openapi: 3.1.0\ninfo: title", page_class="api_contract")
        res = validate_page_form("test.md", page_yml, "api_contract", form="rest_openapi", catalog=self.catalog)
        self.assertTrue(res.valid, f"yml alias should be accepted: {res.violations}")

        # gql for graphql
        page_gql = self._sample_page(contract_sec, "gql", "type Query { ping: String }", page_class="api_contract")
        res = validate_page_form("test.md", page_gql, "api_contract", form="graphql_schema", catalog=self.catalog)
        self.assertTrue(res.valid, f"gql alias should be accepted: {res.violations}")

    def test_default_form_used_when_unspecified(self) -> None:
        """When form is None, the class's form_default is used."""
        contract_sec = "## 3. Executable Boilerplate"
        # data_entity default form is aggregate_invariants (fence: text)
        page = self._sample_page(contract_sec, "text", "Order.total > 0", page_class="data_entity")
        res = validate_page_form("test.md", page, "data_entity", form=None, catalog=self.catalog)
        self.assertTrue(res.valid)
        self.assertEqual(res.form, "aggregate_invariants")

    def test_page_class_without_forms_passes(self) -> None:
        """Page classes with no forms declared pass form validation without errors."""
        page = "# Overview\n\n## 1. Executive Summary\nText\n"
        res = validate_page_form("test.md", page, "overview", catalog=self.catalog)
        self.assertTrue(res.valid)
        self.assertIsNone(res.form)

    def test_ac3_gj_forms_01_journey_contract(self) -> None:
        """AC3: Form check contract for GJ-FORMS-01 (SPEC_11 S11.5, SPEC_21 S21.1).

        All 37 guidance file examples from exported_skills/_shared/assets/forms/ pass
        structural validation, and form check guarantees ERR-PAGE-STRUCTURE targets
        the contract section for section-scoped rework (green from G-P06 on).
        """
        for cid, cdata in self.page_classes.items():
            forms = cdata.get("forms", {})
            for fid, fdata in forms.items():
                guidance_file = FORMS_GUIDANCE_DIR / f"{fid}.md"
                self.assertTrue(guidance_file.is_file(), f"Guidance file missing: {guidance_file}")
                content = guidance_file.read_text(encoding="utf-8")

                # Extract example block from guidance file
                contract_sec = cdata.get("contract_section", "## 3. Executable Boilerplate")
                ex_idx = content.find("## Example")
                self.assertNotEqual(ex_idx, -1, f"Guidance file {fid}.md must have ## Example")
                example_block = content[ex_idx + len("## Example"):].strip()
                synthetic_page = (
                    f"# Page for {fid}\n\n"
                    f"{contract_sec}\n"
                    f"{example_block}\n"
                )
                res = validate_page_form(
                    page_path=f"guidance/{fid}.md",
                    content=synthetic_page,
                    page_class=cid,
                    form=fid,
                    catalog=self.catalog,
                )
                self.assertTrue(
                    res.valid,
                    f"Guidance example for form '{fid}' in class '{cid}' must satisfy form check, got violations: {res.violations}",
                )

    def test_form_from_frontmatter(self) -> None:
        """Form can be declared in page frontmatter."""
        contract_sec = "## 3. Executable Boilerplate"
        page = (
            "---\n"
            "form: relational_ddl\n"
            "---\n"
            f"{self._sample_page(contract_sec, 'sql', 'CREATE TABLE t (id INT);', page_class='data_entity')}"
        )
        res = validate_page_form("test.md", page, "data_entity", form=None, catalog=self.catalog)
        self.assertTrue(res.valid)
        self.assertEqual(res.form, "relational_ddl")

    def test_frontmatter_unclosed_or_malformed_fails(self) -> None:
        """Unclosed or malformed frontmatter fails with ERR-PAGE-STRUCTURE."""
        # Unclosed
        unclosed = "---\nform: relational_ddl\n# Heading without closing fence\n"
        with self.assertRaises(SchemaError) as cm:
            validate_page_form("test.md", unclosed, "data_entity", catalog=self.catalog)
        self.assertEqual(cm.exception.code, "ERR-PAGE-STRUCTURE")

        # Malformed YAML
        malformed = "---\n: : bad yaml\n---\n# Heading\n"
        with self.assertRaises(SchemaError) as cm:
            validate_page_form("test.md", malformed, "data_entity", catalog=self.catalog)
        self.assertEqual(cm.exception.code, "ERR-PAGE-STRUCTURE")

    def test_unknown_page_class_fails(self) -> None:
        """Unknown page class fails with ERR-PAGE-STRUCTURE."""
        res = validate_page_form("test.md", "content", "nonexistent_class", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertEqual(res.violations[0].code, "ERR-PAGE-STRUCTURE")
        self.assertEqual(res.violations[0].rule, "unknown_page_class")

    def test_unsupported_form_for_class_without_forms_fails(self) -> None:
        """Passing a form to a class that defines no forms fails with ERR-PAGE-STRUCTURE."""
        res = validate_page_form("test.md", "content", "overview", form="relational_ddl", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertEqual(res.violations[0].code, "ERR-PAGE-STRUCTURE")
        self.assertEqual(res.violations[0].rule, "form_not_supported")

    def test_invalid_form_for_form_bearing_class_fails(self) -> None:
        """Passing a form not belonging to the form-bearing class fails with ERR-PAGE-STRUCTURE."""
        res = validate_page_form("test.md", "content", "api_contract", form="relational_ddl", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertEqual(res.violations[0].code, "ERR-PAGE-STRUCTURE")
        self.assertEqual(res.violations[0].rule, "invalid_form")

    def test_open_questions_fails_missing_contract_section(self) -> None:
        """AC1, AC4: A page with ## 3. Open Questions fails missing_contract_section naming declared heading."""
        content = (
            "# Page with Wrong Section 3\n\n"
            "## 1. Overview\nOverview text\n\n"
            "## 2. Requirements\nRequirements text\n\n"
            "## 3. Open Questions\n"
            "```yaml\n"
            "openapi: 3.1.0\n"
            "info:\n"
            "  title: Sample\n"
            "```\n\n"
            "## 4. Next Steps\nFollow up\n"
        )
        res = validate_page_form("test.md", content, "api_contract", form="rest_openapi", catalog=self.catalog)
        self.assertFalse(res.valid)
        self.assertEqual(len(res.violations), 1)
        v = res.violations[0]
        self.assertEqual(v.rule, "missing_contract_section")
        self.assertIn("## 3. Executable Boilerplate", v.message)

    def test_executable_boilerplate_passes(self) -> None:
        """AC5: A page with ## 3. Executable Boilerplate holding the same block passes."""
        content = (
            "# Page with Correct Section 3\n\n"
            "## 1. Overview\nOverview text\n\n"
            "## 2. Requirements\nRequirements text\n\n"
            "## 3. Executable Boilerplate\n"
            "```yaml\n"
            "openapi: 3.1.0\n"
            "info:\n"
            "  title: Sample\n"
            "```\n\n"
            "## 4. Next Steps\nFollow up\n"
        )
        res = validate_page_form("test.md", content, "api_contract", form="rest_openapi", catalog=self.catalog)
        self.assertTrue(res.valid, f"Expected valid page, got violations: {res.violations}")

    def test_working_folder_page_classes_does_not_override_catalog(self) -> None:
        """AC2, AC6: Changing cwd to a folder with one-class contracts/page-classes.yml gives same result."""
        import os
        import tempfile

        content = (
            "# Page with OpenAPI\n\n"
            "## 1. Overview\nOverview text\n\n"
            "## 2. Requirements\nRequirements text\n\n"
            "## 3. Executable Boilerplate\n"
            "```yaml\n"
            "openapi: 3.1.0\n"
            "info:\n"
            "  title: Sample\n"
            "```\n\n"
            "## 4. Next Steps\nFollow up\n"
        )
        res_before = validate_page_form("test.md", content, "api_contract", form="rest_openapi")
        self.assertTrue(res_before.valid)

        with tempfile.TemporaryDirectory() as tmp_dir:
            contracts_dir = Path(tmp_dir) / "contracts"
            contracts_dir.mkdir(parents=True, exist_ok=True)
            dummy_yaml = contracts_dir / "page-classes.yml"
            dummy_yaml.write_text(
                "schema_version: '1.0.0'\npage_classes:\n  overview:\n    template: output-template-overview.md\n",
                encoding="utf-8",
            )
            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_dir)
                res_after = validate_page_form("test.md", content, "api_contract", form="rest_openapi")
                self.assertEqual(res_after.valid, res_before.valid)
                self.assertEqual(res_after.violations, res_before.violations)
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
