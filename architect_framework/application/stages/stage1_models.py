"""Framework models as data (P06-66, SPEC_25 S25.62).

A framework model is one frozen row: which files it applies to (``Binding``), the ast-grep rule that finds its construct
(an ast-grep ``Config``: ``rule``, ``constraints``, ``utils``), how the item is derived from the literal captures
(``derivation``, a closed set) and what it emits. The engine that runs it is ``stage1_bindings``; it has no branch for
any one framework. A model names its official documentation by ``doc_key`` only: the address is kept in the tests
(``tests/framework_model_docs.py``), never in shipped code.

No inflection: a value is used as the source spells it. Nothing is pluralised, singularised or re-cased.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from string import Formatter
from typing import Any, Mapping

from architect_framework.application.evidence_vocabulary import evidence_kinds

DERIVATIONS = frozenset(
    {
        "verbatim",  # values as the source spells them
        "path_join",  # same-file prefixes joined to the path with exactly one "/"
        "verb_table",  # the verb is the model's ``verb_table`` entry for the captured word
        "file_route",  # the path is ``file_route(file, file_root)``: a documented convention or the directory below
        "token_replacement",  # ``replacements`` (regex, text) applied to the path
        "documented_default",  # an absent capture takes the documented ``defaults`` value
        "pattern_split",  # one literal split into named parts (``split``)
        "template_path",  # a template literal with a literal head; each substitution becomes ``{expr}``
    }
)
# The kind of item an ``augment`` / ``augment_remove`` model changes (the endpoints of the same file).
AUGMENT_TARGET_KIND = "endpoint"
# Placeholders a name template may use besides the captures of the rule.
NAME_FIELDS = frozenset({"verb", "path"})

# Documented file-route conventions (S25.63, reused by CF-69); ``file_root`` names one, or a plain directory. A name
# holds "/" so that it can never be mistaken for one directory.
# name ->(the directories the route starts below, the file name is a segment, private ``_x`` is not routed,
#          the dropped segment shapes: ``()`` a group, ``@`` a slot)
FILE_ROUTE_CONVENTIONS: Mapping[str, tuple[tuple[str, ...], bool, bool, tuple[str, ...]]] = {
    "next/app": (("app",), False, True, ("()", "@")),  # app/**/route.* and app/**/page.*
    "next/pages": (("pages",), True, False, ()),  # pages/api/**: the file name without its suffix
    "next/pages/page": (("pages",), True, True, ()),  # pages/** (excluding pages/api/** and _app/_document/_error)
    "sveltekit/routes": (("src", "routes"), False, False, ("()",)),  # src/routes/**/+server.* and +page.svelte
    "astro/pages": (("src", "pages"), True, True, ()),  # src/pages/**: only the last suffix dropped
}
_NEXT_INTERCEPTING = re.compile(r"^\(\.{1,3}\)")


def _anchor(parts: tuple[str, ...], root: tuple[str, ...]) -> int | None:
    """The index just after the first run of ``root`` in ``parts``, or ``None``."""
    for i in range(len(parts) - len(root) + 1):
        if parts[i : i + len(root)] == root:
            return i + len(root)
    return None


def file_route(path: str, file_root: str) -> str | None:
    """The route a file-routed framework serves ``path`` at, or ``None`` when the file is not routed (outside its root,
    or under a private ``_x`` folder of a convention that has them).

    Dynamic segments (``[id]``, ``[...slug]``, ``[[...slug]]``, ``[param=matcher]``) are kept as written; a file named
    ``index`` routes its directory. A plain ``file_root`` (not a convention) routes the file's directory below it.
    """
    parts = tuple(p for p in path.replace("\\", "/").split("/") if p)
    root, named, private, dropped = FILE_ROUTE_CONVENTIONS.get(file_root, ((file_root,), False, False, ()))
    start = _anchor(parts[:-1], root)
    if start is None:
        return None
    dir_segments = parts[start:-1]
    if file_root == "next/pages/page" and dir_segments[:1] == ("api",):
        return None
    segments = list(dir_segments)
    stem = parts[-1].rsplit(".", 1)[0]
    if named and stem != "index":
        segments.append(stem)
    if private and any(s.startswith("_") for s in segments):
        return None
    if file_root == "next/app" and any(_NEXT_INTERCEPTING.match(s) for s in segments):
        return None
    group, slot = "()" in dropped, "@" in dropped
    kept = [s for s in segments if not (group and s[:1] == "(" and s[-1:] == ")") and not (slot and s[:1] == "@")]
    return "/" + "/".join(kept)


class ModelError(ValueError):
    """A framework model outside the schema."""


def _names(values: tuple[str, ...], what: str) -> None:
    if not isinstance(values, tuple) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ModelError(f"{what} must be a tuple of non-empty strings")


def _tokens(values: tuple[str, ...], what: str) -> None:
    _names(values, what)
    unknown = sorted(set(values) - evidence_kinds())
    if unknown:
        raise ModelError(f"{what} not in EVIDENCE_KINDS: {unknown}")


@dataclass(frozen=True)
class Binding:
    """A file is bound when it meets at least one file condition; a receiver is bound by ``factories`` or ``types``.

    ``imports`` match an import exactly or as a prefix ending at an ecosystem boundary (``.``, ``/``, ``\\``, ``:``).
    ``path_globs`` match the workspace path (``fnmatch``: ``*`` crosses ``/``). ``superclasses`` bind the classes that
    extend one (their line span in the code index). ``global_functions`` bind a file that calls one. ``implicit_types``
    (C# Web SDK implicit usings only) bind a file that names one.
    """

    imports: tuple[str, ...] = ()
    path_globs: tuple[str, ...] = ()
    superclasses: tuple[str, ...] = ()
    global_functions: tuple[str, ...] = ()
    implicit_types: tuple[str, ...] = ()
    factories: tuple[str, ...] = ()
    types: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "imports",
            "path_globs",
            "superclasses",
            "global_functions",
            "implicit_types",
            "factories",
            "types",
        ):
            _names(getattr(self, name), f"binding.{name}")
        if not (self.imports or self.path_globs or self.superclasses or self.global_functions or self.implicit_types):
            raise ModelError(
                "binding needs at least one of imports, path_globs, superclasses, global_functions, implicit_types"
            )


@dataclass(frozen=True)
class Prefix:
    """Same-file prefixes. Each rule captures ``capture``; with ``receiver`` set, a match binds its prefix to that
    receiver name, otherwise the prefix applies to every match it encloses (a class, a group block). A path that starts
    with one of ``reset_markers`` drops the prefixes around it."""

    rules: tuple[Mapping[str, Any], ...] = field(default=(), hash=False)
    capture: str = "PREFIX"
    receiver: str = ""
    reset_markers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.rules or any(not isinstance(r, Mapping) or "rule" not in r for r in self.rules):
            raise ModelError("prefix.rules must be ast-grep Config mappings with a 'rule'")
        _names((self.capture,), "prefix.capture")
        _names(self.reset_markers, "prefix.reset_markers")


@dataclass(frozen=True)
class Emit:
    """What a match yields. ``name`` is a template over ``{verb}``, ``{path}`` and the rule's captures.

    ``url`` marks ``path`` as a client URL: an absolute one takes ``absolute_tokens``, a relative one
    ``relative_tokens``. ``augment`` / ``augment_remove`` make the model change the endpoints of the same file that its
    match encloses or lies in (a class, a call chain, a block) or that share its receiver; such a model emits no item.
    """

    kind: str
    name: str = ""
    tokens: tuple[str, ...] = ()
    path: str = ""
    verb: str = ""
    verb_capture: str = ""
    url: bool = False
    absolute_tokens: tuple[str, ...] = ()
    relative_tokens: tuple[str, ...] = ()
    members: tuple[str, ...] = ()
    declaration: str = ""
    augment: tuple[str, ...] = ()
    augment_remove: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _names((self.kind,), "emit.kind")
        for name in ("tokens", "absolute_tokens", "relative_tokens", "augment", "augment_remove"):
            _tokens(getattr(self, name), f"emit.{name}")
        _names(self.members, "emit.members")
        if self.url and not (self.absolute_tokens and self.relative_tokens):
            raise ModelError("a url emit needs absolute_tokens and relative_tokens")
        if not self.url and (self.absolute_tokens or self.relative_tokens):
            raise ModelError("absolute_tokens/relative_tokens need url=True")
        if not self.augments and not self.name:
            raise ModelError("emit.name is required for a model that emits items")

    @property
    def augments(self) -> bool:
        return bool(self.augment or self.augment_remove)


@dataclass(frozen=True)
class FrameworkModel:
    """One framework construct as data. ``required`` captures must be literals for the item to be decided; the
    ``receiver`` capture must be bound by ``binding.factories`` / ``binding.types`` in the same file."""

    model_id: str
    framework: str
    languages: frozenset[str]
    binding: Binding
    rule: Mapping[str, Any] = field(hash=False)
    emit: Emit
    derivation: tuple[str, ...] = ("verbatim",)
    doc_key: str = ""
    required: tuple[str, ...] = ()
    receiver: str = ""
    prefix: Prefix | None = None
    verb_table: Mapping[str, str] = field(default_factory=dict, hash=False)
    file_root: str = ""
    replacements: tuple[tuple[str, str], ...] = ()
    defaults: Mapping[str, str] = field(default_factory=dict, hash=False)
    split: tuple[str, str, tuple[str, ...]] | None = None

    def __post_init__(self) -> None:
        _names((self.model_id, self.framework, self.doc_key), "model_id/framework/doc_key")
        if "://" in self.doc_key:
            raise ModelError("doc_key is a key, not an address")
        if not isinstance(self.languages, frozenset) or not self.languages:
            raise ModelError("languages must be a non-empty frozenset of syntax names")
        if self.binding.implicit_types and self.languages != frozenset({"csharp"}):
            raise ModelError("binding.implicit_types is for C# only")
        if not isinstance(self.rule, Mapping) or "rule" not in self.rule:
            raise ModelError("rule must be an ast-grep Config mapping with a 'rule'")
        unknown = sorted(set(self.derivation) - DERIVATIONS)
        if not self.derivation or unknown:
            raise ModelError(f"derivation outside the closed set: {unknown or 'empty'}")
        _names(self.required, "required")
        has = set(self.derivation).__contains__
        if has("verb_table") != bool(self.verb_table) or (self.verb_table and not self.emit.verb_capture):
            raise ModelError("verb_table derivation, a verb_table and emit.verb_capture go together")
        if any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in self.verb_table.items()):
            raise ModelError("verb_table maps non-empty words to non-empty verbs")
        if has("file_route") != bool(self.file_root):
            raise ModelError("file_route derivation and file_root go together")
        if has("token_replacement") != bool(self.replacements):
            raise ModelError("token_replacement derivation and replacements go together")
        if has("documented_default") != bool(self.defaults):
            raise ModelError("documented_default derivation and defaults go together")
        if has("pattern_split") != (self.split is not None):
            raise ModelError("pattern_split derivation and split go together")
        if self.prefix is not None and not has("path_join"):
            raise ModelError("a prefix needs the path_join derivation")
        if (self.binding.factories or self.binding.types) and not self.receiver:
            raise ModelError("binding.factories/types need a receiver capture")
        split_names = set(self.split[2]) if self.split is not None else set()
        if self.emit.path and self.emit.path not in set(self.required) | split_names:
            raise ModelError("emit.path must be a required (literal) capture or a split part")
        if self.split is not None and self.split[0] not in self.required:
            raise ModelError("the split capture must be a required (literal) capture")
        fields = {f for _, f, _, _ in Formatter().parse(self.emit.name) if f}
        captures = (
            set(self.required) | set(self.defaults) | {self.emit.declaration, self.emit.verb_capture, self.receiver}
        )
        captures |= set(self.emit.members)
        captures |= split_names
        stray = sorted(fields - NAME_FIELDS - captures)
        if stray:
            raise ModelError(f"emit.name uses placeholders that are neither verb/path nor named captures: {stray}")


__all__ = [
    "AUGMENT_TARGET_KIND",
    "DERIVATIONS",
    "FILE_ROUTE_CONVENTIONS",
    "Binding",
    "Emit",
    "FrameworkModel",
    "ModelError",
    "NAME_FIELDS",
    "Prefix",
    "file_route",
]
