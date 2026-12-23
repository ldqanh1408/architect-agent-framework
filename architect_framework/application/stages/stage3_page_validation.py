"""Page validation form check (SPEC_21 S21.1, SPEC_09 S09.5, SPEC_11 S11.5).

Checks that the class's contract section holds a fenced block of the page's form language
(sql, yaml with openapi:/asyncapi:, proto, graphql, mermaid stateDiagram, json schema, hcl).
A wrong or missing fence results in ERR-PAGE-STRUCTURE naming the form and targets the
contract section for section-scoped rework (SPEC_14 S14.4).
Content correctness is never judged by this check.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

from architect_framework.application import markdown_meta, ports as app_ports
from architect_framework.application.stages.stage1_parsers_md import markdown_blocks
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.ports.contract_port import load_contract

DEFAULT_CONTRACT_SECTION = "## 3. Executable Boilerplate"
# markdown-it-py reads "\r\n", "\r" and "\n" as one line break each; block line numbers follow it.
_NEWLINE = re.compile(r"\r\n?|\n")

def _derive_language_aliases(catalog: dict[str, Any] | None = None) -> dict[str, set[str]]:
    raw = catalog if catalog is not None else dict(load_contract("page-classes"))
    aliases: dict[str, set[str]] = {}
    for cspec in ((raw or {}).get("page_classes") or {}).values():
        if not isinstance(cspec, dict):
            continue
        for fspec in (cspec.get("forms") or {}).values():
            if not isinstance(fspec, dict):
                continue
            fence = str(fspec.get("fence") or "").strip()
            vals = fspec.get("fence_aliases")
            if fence and isinstance(vals, list):
                aliases.setdefault(fence, set()).update(str(v) for v in vals)
    return aliases


def language_aliases(catalog: dict[str, Any] | None = None) -> dict[str, set[str]]:
    return _derive_language_aliases(catalog)


@dataclass(frozen=True)
class FormValidationViolation:
    """A structural form violation targeting a specific section."""

    rule: str
    message: str
    section: str
    form: str
    line: int | None = None
    expected_fence: str = ""
    code: str = "ERR-PAGE-STRUCTURE"

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "rule": self.rule,
            "message": self.message,
            "section": self.section,
            "form": self.form,
            "line": self.line,
            "expected_fence": self.expected_fence,
        }


@dataclass(frozen=True)
class FormValidationResult:
    """Outcome of validating a page's contract section form fence."""

    valid: bool
    page_path: str
    page_class: str
    form: str | None
    contract_section: str | None
    violations: tuple[FormValidationViolation, ...] = field(default_factory=tuple)

    def raise_for_status(self) -> None:
        """Raise SchemaError('ERR-PAGE-STRUCTURE', ...) if validation failed."""
        if not self.valid:
            first = self.violations[0] if self.violations else None
            msg = first.message if first else f"Page '{self.page_path}' failed form check for '{self.form}'"
            details = {
                "path": self.page_path,
                "page_class": self.page_class,
                "form": self.form,
                "section": self.contract_section,
                "rule": first.rule if first else "form_fence",
                "violations": [v.to_dict() for v in self.violations],
            }
            raise SchemaError("ERR-PAGE-STRUCTURE", msg, details=details)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "path": self.page_path,
            "page_class": self.page_class,
            "form": self.form,
            "contract_section": self.contract_section,
            "violations": [v.to_dict() for v in self.violations],
        }

    def __getitem__(self, item: str) -> Any:
        return self.to_dict()[item]


def load_page_classes_catalog(path: Path | str | None = None) -> dict[str, Any]:
    """Load the declarative page class catalog (SPEC_21 S21.1)."""
    if path:
        return app_ports.get_yaml_parser().safe_load(Path(path).read_text(encoding="utf-8"))
    return dict(load_contract("page-classes"))


def _extract_frontmatter_form(content: str, page_path: str = "") -> str | None:
    """Extract optional form declaration from YAML frontmatter."""
    try:
        meta = markdown_meta.front_matter(content)
    except markdown_meta.FrontMatterError as exc:
        raise SchemaError("ERR-PAGE-STRUCTURE", f"Page '{page_path}' has {exc}") from exc
    form_val = meta.data.get("form") if meta is not None else None
    return str(form_val).strip() if form_val else None


def _section_fences(content: str, span: tuple[int, int]) -> list[tuple[str, str, int]]:
    """Fenced code blocks of the section on lines ``span`` as (language, body, line_number), read by markdown-it-py."""
    lines = _NEWLINE.split(content)
    first, last = span
    return [
        (block.lang, "\n".join(lines[block.start : block.body_end]), block.start)
        for block in markdown_blocks(content)
        if block.kind == "fence" and first < block.start <= last
    ]


def _block_satisfies_form(
    lang: str,
    body: str,
    form_id: str,
    declared_fence: str,
    form_spec: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Check if a fenced block satisfies the form's structural language contract (SPEC_21 S21.1)."""
    spec = form_spec or {}
    raw_aliases = spec.get("fence_aliases")
    if isinstance(raw_aliases, list) and raw_aliases:
        allowed_langs = {str(a) for a in raw_aliases}
    else:
        allowed_langs = language_aliases().get(declared_fence, {declared_fence})
    if lang not in allowed_langs:
        return False, f"language '{lang}' does not match expected '{declared_fence}'"

    req_pattern = spec.get("required_pattern")
    if isinstance(req_pattern, str) and req_pattern:
        # jsonschema fence explicitly satisfies schema indicator without requiring '$schema:' inside body.
        if not (form_id == "document_schema" and lang == "jsonschema") and not re.search(req_pattern, body):
            msg = str(spec.get("required_message") or f"block must match {req_pattern!r}")
            return False, msg

    return True, ""


def _locate_contract_section(
    content: str,
    class_def: dict[str, Any],
) -> tuple[tuple[int, int] | None, str]:
    """Locate the contract section by exact heading first, then by declared SPYS-1.0 anchors."""
    contract_sec = str(class_def.get("contract_section") or DEFAULT_CONTRACT_SECTION)
    span = markdown_meta.section(content, contract_sec.lstrip("#"), level=2)
    if span is not None:
        return span, contract_sec
    anchors: list[str] = []
    raw_anchors = class_def.get("contract_section_anchors")
    if isinstance(raw_anchors, list):
        anchors.extend(str(a).strip() for a in raw_anchors if str(a).strip())
    embedded = re.search(r"\{#[a-z0-9-]+\}", contract_sec)
    if embedded and embedded.group(0) not in anchors:
        anchors.insert(0, embedded.group(0))
    for anchor in anchors:
        matched = markdown_meta.section_by_anchor(content, anchor, level=2)
        if matched is not None:
            matched_span, heading = matched
            return matched_span, f"## {heading.title}"
    return None, contract_sec


def validate_page_form(
    page_path: str | Path,
    content: str,
    page_class: str,
    form: str | None = None,
    *,
    catalog: dict[str, Any] | None = None,
    catalog_path: Path | str | None = None,
) -> FormValidationResult:
    """Validate that the contract section holds the fenced block required by the page's form (SPEC_21 S21.1, S09.5).
    
    Content correctness is never judged by this check (AC2).
    """
    path_str = str(page_path)
    cat = catalog or load_page_classes_catalog(catalog_path)
    page_classes = cat.get("page_classes", {})
    class_def = page_classes.get(page_class)

    if class_def is None:
        violation = FormValidationViolation(
            rule="unknown_page_class",
            message=f"Page '{path_str}' declares unknown page class '{page_class}'",
            section="",
            form=form or "",
        )
        return FormValidationResult(
            valid=False,
            page_path=path_str,
            page_class=page_class,
            form=form,
            contract_section=None,
            violations=(violation,),
        )

    forms_dict = class_def.get("forms", {})
    resolved_form = form or _extract_frontmatter_form(content, page_path=path_str) or class_def.get("form_default")

    # If the page class defines no forms and none requested, form validation passes trivially
    if not forms_dict:
        if form is not None:
            violation = FormValidationViolation(
                rule="form_not_supported",
                message=f"Page class '{page_class}' defines no executable contract forms (got form '{form}')",
                section="",
                form=form,
            )
            return FormValidationResult(
                valid=False,
                page_path=path_str,
                page_class=page_class,
                form=form,
                contract_section=None,
                violations=(violation,),
            )
        return FormValidationResult(
            valid=True,
            page_path=path_str,
            page_class=page_class,
            form=None,
            contract_section=None,
            violations=(),
        )

    # Form-bearing class must resolve to a valid form in its catalog
    if resolved_form not in forms_dict:
        violation = FormValidationViolation(
            rule="invalid_form",
            message=f"Form '{resolved_form}' is not a valid form for page class '{page_class}'",
            section="",
            form=str(resolved_form),
        )
        return FormValidationResult(
            valid=False,
            page_path=path_str,
            page_class=page_class,
            form=resolved_form,
            contract_section=None,
            violations=(violation,),
        )

    form_spec = forms_dict[resolved_form]
    declared_fence = form_spec.get("fence", "text")

    # Extract contract section (exact heading or SPYS-1.0 anchor fallback)
    span, contract_sec = _locate_contract_section(content, class_def)
    sec_line = span[0] if span is not None else None
    if span is None:
        violation = FormValidationViolation(
            rule="missing_contract_section",
            message=f"Page '{path_str}' missing required contract section '{contract_sec}' for form '{resolved_form}'",
            section=contract_sec,
            form=resolved_form,
            line=1,
            expected_fence=declared_fence,
        )
        return FormValidationResult(
            valid=False,
            page_path=path_str,
            page_class=page_class,
            form=resolved_form,
            contract_section=contract_sec,
            violations=(violation,),
        )

    # Extract fenced code blocks in contract section
    blocks = _section_fences(content, span)
    if not blocks:
        violation = FormValidationViolation(
            rule="missing_code_fence",
            message=(
                f"Page '{path_str}' contract section '{contract_sec}' missing fenced code block "
                f"for form '{resolved_form}' (expected '{declared_fence}')"
            ),
            section=contract_sec,
            form=resolved_form,
            line=sec_line,
            expected_fence=declared_fence,
        )
        return FormValidationResult(
            valid=False,
            page_path=path_str,
            page_class=page_class,
            form=resolved_form,
            contract_section=contract_sec,
            violations=(violation,),
        )

    # Check each block: if any block satisfies the form, pass!
    failure_reasons: list[str] = []
    for lang, body, block_line in blocks:
        ok, reason = _block_satisfies_form(lang, body, resolved_form, declared_fence, form_spec=form_spec)
        if ok:
            return FormValidationResult(
                valid=True,
                page_path=path_str,
                page_class=page_class,
                form=resolved_form,
                contract_section=contract_sec,
                violations=(),
            )
        failure_reasons.append(reason)

    # None satisfied
    primary_reason = failure_reasons[0] if failure_reasons else f"wrong fence (expected '{declared_fence}')"
    violation = FormValidationViolation(
        rule="form_fence_mismatch",
        message=(
            f"Page '{path_str}' contract section '{contract_sec}' for form '{resolved_form}' "
            f"failed structural check: {primary_reason}"
        ),
        section=contract_sec,
        form=resolved_form,
        line=blocks[0][2] if blocks else sec_line,
        expected_fence=declared_fence,
    )
    return FormValidationResult(
        valid=False,
        page_path=path_str,
        page_class=page_class,
        form=resolved_form,
        contract_section=contract_sec,
        violations=(violation,),
    )


def check_page_form_fence(
    page_path: str | Path,
    content: str,
    page_class: str,
    form: str | None = None,
    *,
    catalog: dict[str, Any] | None = None,
    catalog_path: Path | str | None = None,
) -> FormValidationResult:
    """Validate page form fence and raise SchemaError('ERR-PAGE-STRUCTURE') if invalid."""
    res = validate_page_form(
        page_path=page_path,
        content=content,
        page_class=page_class,
        form=form,
        catalog=catalog,
        catalog_path=catalog_path,
    )
    res.raise_for_status()
    return res


if False:  # pragma: no cover
    LANGUAGE_ALIASES: dict[str, set[str]]


def __getattr__(name: str) -> object:
    if name == "LANGUAGE_ALIASES":
        return language_aliases()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DEFAULT_CONTRACT_SECTION",
    "LANGUAGE_ALIASES",
    "FormValidationResult",
    "FormValidationViolation",
    "check_page_form_fence",
    "language_aliases",
    "load_page_classes_catalog",
    "validate_page_form",
]
