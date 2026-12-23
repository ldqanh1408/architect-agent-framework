"""Stage 1 PlantUML diagram parser for ``*.puml``/``*.plantuml``/``*.iuml`` and fenced blocks (P08-12, SPEC_14 S14.2).

Parses ``@startuml``..``@enduml`` blocks and raw PlantUML fragments into line-anchored ``diagram_node``,
``diagram_edge``, ``diagram_group``, and ``diagram_include`` items. Syntax forms (``actor``, ``database``,
``queue``, etc.) are recorded in ``shape`` only; ``!include`` directives are recorded and never read or followed.
"""

from __future__ import annotations

from pathlib import PurePosixPath
import re
from typing import Any, Callable

_PUML_SUFFIXES = frozenset({".puml", ".plantuml", ".iuml"})
_GROUP_WORDS = frozenset(
    "package rectangle node cloud frame folder database storage artifact component card hexagon stack queue namespace partition together".split()
)
_DECL_WORDS = frozenset(
    "actor participant component node database queue boundary control entity collections usecase cloud frame folder artifact "
    "storage card agent file interface stack hexagon person rectangle class enum struct abstract state".split()
)
_CLASS_WORDS = frozenset({"class", "interface", "enum", "struct", "annotation", "abstract", "abstract class"})
_SEQ_OPEN = frozenset("alt opt loop par break critical box group".split())
_EXACT_SKIP = frozenset("left to right direction|top to bottom direction|autonumber|return|newpage|"
                        "allowmixing|allow_mixing|detach|kill|stop|start".split("|"))
_PREFIX_SKIP = (
    "skinparam ", "hide ", "show ", "scale ", "title ", "header ", "footer ", "caption ",
    "autonumber ", "activate ", "deactivate ", "destroy ", "return ", "newpage ", "ref over ",
)
_MULTI_SKIP_END = {
    "title": ("end title", "endtitle"), "header": ("end header", "endheader"), "footer": ("end footer", "endfooter"),
    "caption": ("end caption", "endcaption"), "legend": ("end legend", "endlegend"), "<style>": ("</style>",),
}
_INCLUDE_RE = re.compile(r"^!(?P<dir>include(?:_once|_many)?|includesub)\b(?:\s+(?P<target>.+))?$", re.I)
_START_RE = re.compile(r"^@start(?P<kind>[A-Za-z0-9_-]+)(?:\s+.*)?$", re.I)
_END_RE = re.compile(r"^@end(?P<kind>[A-Za-z0-9_-]+)(?:\s+.*)?$", re.I)
_BLOCK_RE = re.compile(r"^(?P<kw>abstract\s+class|[A-Za-z_][A-Za-z0-9_-]*)(?:\s+(?P<rest>.*?))?\s*\{$", re.I)
_DECL_HEAD_RE = re.compile(r"^(?:create\s+)?(?P<kw>[A-Za-z_][A-Za-z0-9_-]*)(?:\s+(?P<rest>.+))?$", re.I)
_INLINE_DESC_RE = re.compile(r"^(?P<id>[A-Za-z_][A-Za-z0-9_.-]*)\s*:\s*(?P<desc>.+)$")
_PUML_ID_RE = re.compile(r"[A-Za-z0-9_]+(?:[.-][A-Za-z0-9_]+)*")
_ARROW_MOD = r"(?:\[[^\]]+\]|(?:up|down|left|right|u|d|l|r)(?=[-.]))*"
_PUML_ARROW_RE = re.compile(
    r"(?P<lhead><\||<<|<|[o*](?=[-.]))?"
    r"(?:(?P<dashes>-+)" + _ARROW_MOD + r"-*|(?P<dots>\.+)" + _ARROW_MOD + r"\.*)"
    r"(?P<rhead>\|>|>>|>|\\|/|[x*o])?"
    r"(?P<act>[+-]{1,2}|[*!])?"
)
_FLOAT_NOTE_RE = re.compile(r'^(?:[hr]?note)\s+"[^"]*"\s+as\s+\S+', re.I)
_LEGEND_OPEN_RE = re.compile(r"^legend(?:\s+(?:left|right|center|top|bottom))*$", re.I)
_BRACE_SKIP_RE = re.compile(r"^(?:skinparam|style|sprite)\b.*\{$", re.I)
_ST_AS_RE = re.compile(r'^state\s+"(?P<label>[^"]+)"\s+as\s+(?P<id>[A-Za-z_][A-Za-z0-9_.-]*)\s*\{$', re.I)
_DIVIDER_RE = re.compile(r"^(?:==.*==|\.\.\..*\.\.\.|\|\|\d*\|\||--|\|\|)$")
C4_CALL_RE = re.compile(r"^(?P<fn>[A-Za-z_][A-Za-z0-9_]*)\s*\((?P<args>.*)\)\s*(?P<brace>\{)?$")
# A block reads C4 macros only when it includes the C4-PlantUML library (``.../C4_Container.puml`` or ``<C4/C4_Container>``).
_C4_INCLUDE_RE = re.compile(r"(?:^|/)C4_[A-Za-z0-9_]+(?:\.puml|>)$")
# C4-PlantUML layout macros (``Lay_*``, ``LAYOUT_*``, ``SHOW_*``, ``HIDE_*``) only place or style shapes: no item.
_C4_LAYOUT_PREFIXES = ("Lay_", "LAYOUT_", "SHOW_", "HIDE_")
_ACTIVITY_REASON = "PlantUML activity diagram; not read in 1.0.0"


def extract_member_name(line: str) -> str:
    """Extract normalized field or method name from a class/entity member declaration line."""
    body = re.sub(r"^[+\-#~]\s*", "", line).strip()
    parts = (body.split("(", 1)[0] if "(" in body else body.split(":", 1)[0]).strip().split()
    return parts[-1] if parts else ""


def _preprocess_puml(lines: list[str]) -> tuple[list[tuple[int, str]], tuple[int, str] | None]:
    entries: list[tuple[int, str]] = []
    in_block, block_line = False, 0
    for line_no, raw in enumerate(lines, start=1):
        out: list[str] = []
        in_q, i = False, 0
        while i < len(raw):
            if in_block:
                if raw.startswith("'/", i):
                    in_block = False
                    if out and not out[-1].isspace():
                        out.append(" ")
                    i += 2
                else:
                    i += 1
                continue
            ch = raw[i]
            if in_q:
                out.append(ch)
                if ch == "\\" and i + 1 < len(raw):
                    out.append(raw[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    in_q = False
                i += 1
                continue
            if raw.startswith("/'", i):
                in_block, block_line, i = True, line_no, i + 2
                continue
            if ch == "'" and all(c.isspace() for c in out):
                break
            if ch == '"':
                in_q = True
            out.append(ch)
            i += 1
        if in_q:
            return [], (line_no, "unclosed quote")
        if clean := "".join(out).strip():
            entries.append((line_no, clean))
    return ([], (block_line, "unclosed block comment")) if in_block else (entries, None)


def is_plantuml_input(file: str, lines: list[str]) -> bool:
    """Return True when path suffix or first non-comment directive identifies PlantUML syntax."""
    if PurePosixPath(file.replace("\\", "/")).suffix.lower() in _PUML_SUFFIXES:
        return True
    entries, _ = _preprocess_puml(lines)
    if not entries:
        return False
    first = entries[0][1]
    return bool(_START_RE.match(first) or _END_RE.match(first))


def _scan_unquoted(text: str) -> tuple[bool, int]:
    """Return ``(has_unquoted_colon, brace_depth_delta)`` scanning outside double-quoted spans."""
    has_colon, delta, in_q, i = False, 0, False, 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and in_q:
            i += 2
            continue
        if ch == '"':
            in_q = not in_q
        elif not in_q:
            has_colon = has_colon or ch == ":"
            delta += 1 if ch == "{" else -1 if ch == "}" else 0
        i += 1
    return has_colon, delta


def _strip_skip_blocks(entries: list[tuple[int, str]]) -> tuple[list[tuple[int, str]], tuple[int, str] | None]:
    kept: list[tuple[int, str]] = []
    mode: str | None = None
    start_line, brace_depth = 0, 0
    for line_no, clean in entries:
        low = clean.lower()
        if mode == "note":
            if low in ("end note", "endnote", "end hnote", "end rnote"):
                mode = None
            continue
        if mode == "braces":
            brace_depth += _scan_unquoted(clean)[1]
            if brace_depth <= 0:
                mode = None
            continue
        if mode is not None:
            if low in _MULTI_SKIP_END[mode]:
                mode = None
            continue
        if low in ("note", "hnote", "rnote") or low.startswith(("note ", "hnote ", "rnote ")):
            if _scan_unquoted(clean)[0] or _FLOAT_NOTE_RE.match(clean):
                continue
            mode, start_line = "note", line_no
            continue
        if _LEGEND_OPEN_RE.match(clean):
            mode, start_line = "legend", line_no
            continue
        if low in _MULTI_SKIP_END:
            mode, start_line = low, line_no
            continue
        if _BRACE_SKIP_RE.match(clean):
            brace_depth = _scan_unquoted(clean)[1]
            if brace_depth > 0:
                mode, start_line = "braces", line_no
            continue
        kept.append((line_no, clean))
    return kept, ((start_line, f"unclosed {mode} block") if mode is not None else None)


def _split_blocks(
    entries: list[tuple[int, str]], total_lines: int
) -> tuple[list[tuple[str, int, int, list[tuple[int, str]]]], list[tuple[int, str]], tuple[int, str] | None]:
    if not any(_START_RE.match(c) or _END_RE.match(c) for _, c in entries):
        return [("uml", 1, max(1, total_lines), entries)], [], None
    blocks: list[tuple[str, int, int, list[tuple[int, str]]]] = []
    pre_includes: list[tuple[int, str]] = []
    cur_kind: str | None = None
    cur_start = 0
    cur_entries: list[tuple[int, str]] = []
    for line_no, clean in entries:
        if sm := _START_RE.match(clean):
            if cur_kind is not None:
                return [], [], (cur_start, f"unclosed @start{cur_kind} block")
            k = sm.group("kind").lower()
            cur_kind, cur_start, cur_entries = ("uml" if k == "uml" else k), line_no, []
        elif em := _END_RE.match(clean):
            if cur_kind is None:
                return [], [], (line_no, f"unexpected {clean.split()[0]} outside diagram block")
            ek = em.group("kind").lower()
            if (cur_kind == "uml" and ek != "uml") or (cur_kind != "uml" and ek not in (cur_kind, "uml")):
                return [], [], (line_no, f"mismatched @end{ek} inside @start{cur_kind}")
            blocks.append((cur_kind, cur_start, line_no, cur_entries))
            cur_kind = None
        elif cur_kind is not None:
            cur_entries.append((line_no, clean))
        elif _INCLUDE_RE.match(clean):
            pre_includes.append((line_no, clean))
        elif clean.startswith("!"):
            continue
        else:
            return [], [], (line_no, "statement outside @startuml block")
    if cur_kind is not None:
        return [], [], (cur_start, f"unclosed @start{cur_kind} block")
    return blocks, pre_includes, None


def _read_delimited(text: str, pos: int) -> tuple[str, str, int] | None:
    """Read ``"..."``, ``[...]``, or ``(...)`` starting at ``pos``; return ``(kind, inner, next_pos)``."""
    ch = text[pos]
    close = '"' if ch == '"' else "]" if ch == "[" else ")"
    j, n, buf = pos + 1, len(text), []
    while j < n and text[j] != close:
        if close == '"' and text[j] == "\\" and j + 1 < n:
            nxt = text[j + 1]
            buf.append(nxt if nxt in ('"', "\\") else " " if nxt == "n" else text[j : j + 2])
            j += 2
        else:
            buf.append(text[j])
            j += 1
    if j >= n:
        return None
    kind = "quote" if close == '"' else ("component" if close == "]" else "usecase")
    return kind, "".join(buf).strip(), j + 1


def _tokenize_decl_rest(rest: str) -> list[tuple[str, str]] | None:
    tokens: list[tuple[str, str]] = []
    i, n = 0, len(rest)
    while i < n:
        if rest[i].isspace():
            i += 1
            continue
        if rest.startswith("<<", i):
            if (end := rest.find(">>", i + 2)) < 0:
                return None
            i = end + 2
            continue
        if rest[i] == "#":
            while i < n and not rest[i].isspace():
                i += 1
            continue
        if rest[i] in ('"', "[", "("):
            if (parsed := _read_delimited(rest, i)) is None:
                return None
            tokens.append(("quote" if parsed[0] == "quote" else "bracket", parsed[1]))
            i = parsed[2]
            continue
        j = i
        while j < n and not rest[j].isspace() and rest[j] not in ('"', "[", "(", "#") and not rest.startswith("<<", j):
            j += 1
        tokens.append(("word", rest[i:j]))
        i = j
    if len(tokens) >= 2 and tokens[-2] == ("word", "order") and tokens[-1][0] == "word" and tokens[-1][1].lstrip("+-").isdigit():
        tokens = tokens[:-2]
    return tokens


def _parse_decl_target(rest: str, *, for_group: bool = False) -> tuple[str, str] | None:
    tokens = _tokenize_decl_rest(rest)
    if not tokens:
        return None
    as_idx = [idx for idx, (k, v) in enumerate(tokens) if k == "word" and v.lower() == "as"]
    if not as_idx:
        return (tokens[0][1], "") if len(tokens) == 1 and tokens[0][1] else None
    if len(as_idx) != 1 or as_idx[0] != 1 or len(tokens) != 3:
        return None
    (lk, lv), (rk, rv) = tokens[0], tokens[2]
    if not lv or not rv:
        return None
    if for_group:
        return lv, ""
    if lk == "word" and rk == "quote":
        return lv, rv
    return rv, (lv if lv != rv else "")


def _parse_endpoint(stmt: str, pos: int) -> tuple[str, str, int] | None:
    n = len(stmt)
    while pos < n and stmt[pos].isspace():
        pos += 1
    if pos >= n:
        return None
    if stmt.startswith("[*]", pos):
        return "[*]", "", pos + 3
    if stmt[pos] in ('"', "[", "("):
        if (parsed := _read_delimited(stmt, pos)) is None or not parsed[1]:
            return None
        return parsed[1], ("" if parsed[0] == "quote" else parsed[0]), parsed[2]
    if m := _PUML_ID_RE.match(stmt, pos):
        return m.group(0), "", m.end()
    return None


def _skip_quoted_mult(stmt: str, pos: int) -> int:
    while pos < len(stmt) and stmt[pos].isspace():
        pos += 1
    if pos < len(stmt) and stmt[pos] == '"':
        j = pos + 1
        while j < len(stmt) and stmt[j] != '"':
            j += 2 if stmt[j] == "\\" else 1
        if j < len(stmt):
            return j + 1
    return pos


def _parse_edge(stmt: str) -> tuple[str, str, str, str, str, str] | None:
    if (lhs := _parse_endpoint(stmt, 0)) is None:
        return None
    l_id, l_shape, pos = lhs
    pos = _skip_quoted_mult(stmt, pos)
    while pos < len(stmt) and stmt[pos].isspace():
        pos += 1
    am = _PUML_ARROW_RE.match(stmt, pos)
    if not am:
        return None
    lhead, rhead = am.group("lhead") or "", am.group("rhead") or ""
    dashes, dots = am.group("dashes") or "", am.group("dots") or ""
    if not lhead and not rhead and len(dashes) + len(dots) < 2:
        return None
    if dots == "." and not lhead and not rhead and "[" not in am.group(0) and len(am.group(0)) <= 2:
        return None
    pos = _skip_quoted_mult(stmt, am.end())
    if (rhs := _parse_endpoint(stmt, pos)) is None:
        return None
    r_id, r_shape, pos = rhs
    while pos < len(stmt) and stmt[pos].isspace():
        pos += 1
    if stmt[pos : pos + 2] in ("++", "--", "**", "!!"):
        pos += 2
        while pos < len(stmt) and stmt[pos].isspace():
            pos += 1
    if pos < len(stmt):
        if stmt[pos] != ":":
            return None
        label = stmt[pos + 1 :].strip()
    else:
        label = ""
    if "<" in lhead and not rhead:
        return r_id, r_shape, l_id, l_shape, label, am.group(0)
    return l_id, l_shape, r_id, r_shape, label, am.group(0)


def _record_include(b: Any, line_no: int, clean: str) -> str | None:
    m = _INCLUDE_RE.match(clean)
    if not m:
        return None
    target = (m.group("target") or "").strip()
    if not target:
        return f"missing path in !{m.group('dir').lower()}"
    if len(target) >= 2 and target[0] == '"' and target[-1] == '"':
        target = target[1:-1].strip()
    if not target:
        return f"empty path in !{m.group('dir').lower()}"
    b.items.append(b.make(line_no, line_no, "diagram_include", target, shape=f"!{m.group('dir').lower()}"))
    return None


def _includes_c4(entries: list[tuple[int, str]]) -> bool:
    for _, clean in entries:
        if (m := _INCLUDE_RE.match(clean)) and _C4_INCLUDE_RE.search((m.group("target") or "").strip().strip('"').strip()):
            return True
    return False


def _parse_uml_stmt(
    b: Any, line_no: int, clean: str, closers: list[str], c4_statement: Callable[[Any, int, str], str | None] | None
) -> tuple[str, int, list[str], str] | str | None:
    """Parse one non-class PlantUML statement; returns new ``cls_ctx``, an error string, or ``None``."""
    low = clean.lower()
    if _INCLUDE_RE.match(clean):
        return _record_include(b, line_no, clean)
    if clean.startswith("!") or _DIVIDER_RE.match(clean) or low in _EXACT_SKIP:
        return None
    if low.startswith(_PREFIX_SKIP) and _parse_edge(clean) is None:
        return None
    if c4_statement is not None and (c4m := C4_CALL_RE.match(clean)):
        if c4m.group("fn").startswith(_C4_LAYOUT_PREFIXES):
            return None
        depth = len(b.groups)
        if err := c4_statement(b, line_no, clean):
            return err
        if len(b.groups) > depth:
            closers.append("}")
        return None
    if clean == "}":
        if not closers or closers[-1] != "}" or not b.close_group(line_no):
            return "unexpected '}' outside block"
        closers.pop()
        return None
    if low in ("end", "end box", "endbox", "end group", "end ref", "endref"):
        if not closers or closers[-1] == "}" or not b.close_group(line_no):
            return f"unexpected {clean!r} outside block"
        closers.pop()
        return None
    if low == "else" or low.startswith("else "):
        return None if (closers and closers[-1] != "}") else "unexpected 'else' outside block"
    if st_blk := _ST_AS_RE.match(clean):
        b.open_group(line_no, st_blk.group("id"), "state")
        closers.append("}")
        return None
    if bm := _BLOCK_RE.match(clean):
        kw, rest = " ".join(bm.group("kw").lower().split()), (bm.group("rest") or "").strip()
        if kw in _CLASS_WORDS:
            parsed = _parse_decl_target(rest)
            return (parsed[0], line_no, [], "class" if kw == "abstract class" else kw) if parsed else f"malformed {kw} block header"
        if kw in _GROUP_WORDS or kw == "state":
            gname = "" if (kw == "together" and not rest) else (p[0] if (kw != "together" and (p := _parse_decl_target(rest, for_group=True))) else None)
            if gname is None:
                return f"malformed {kw} block header"
            b.open_group(line_no, gname, kw)
            closers.append("}")
            return None
        return f"unknown block keyword {kw!r}"
    head = low.split(None, 1)[0]
    if head in _SEQ_OPEN and (len(low) == len(head) or clean[len(head)].isspace()):
        tail = clean[len(head) :].strip().strip('"')
        b.open_group(line_no, tail if head in ("box", "group") else "", head)
        closers.append("end box" if head == "box" else "end")
        return None
    if dm := _DECL_HEAD_RE.match(clean):
        kw, rest = dm.group("kw").lower(), (dm.group("rest") or "").strip()
        if kw == "abstract" and rest.lower().startswith("class "):
            kw, rest = "class", rest[6:].strip()
        if kw in _DECL_WORDS and not _PUML_ARROW_RE.match(rest):
            if not rest:
                return f"missing name in {kw} declaration"
            if parsed := _parse_decl_target(rest):
                b.add_node(line_no, parsed[0], shape=kw, members=(parsed[1],) if parsed[1] else (), explicit=True)
                return None
    if em := _parse_edge(clean):
        src, s_shape, dst, d_shape, label, _ = em
        if src != "[*]":
            b.add_node(line_no, src, shape=s_shape, explicit=bool(s_shape))
        if dst != "[*]":
            b.add_node(line_no, dst, shape=d_shape, explicit=bool(d_shape))
        b.add_edge(line_no, src, dst, label)
        return None
    if clean.startswith(("[", "(")) and (ep := _parse_endpoint(clean, 0)) is not None:
        nid, shp, pos = ep
        rest_ep = clean[pos:].strip()
        if rest_ep.lower().startswith("as "):
            alias_toks = _tokenize_decl_rest(rest_ep[3:].strip())
            if alias_toks and len(alias_toks) == 1 and alias_toks[0][1]:
                b.add_node(line_no, alias_toks[0][1], shape=shp, members=(nid,) if nid != alias_toks[0][1] else (), explicit=True)
                return None
        elif not rest_ep or _tokenize_decl_rest(rest_ep) == []:
            b.add_node(line_no, nid, shape=shp, explicit=True)
            return None
    if im := _INLINE_DESC_RE.match(clean):
        b.add_node(line_no, im.group("id"), members=(im.group("desc").strip(),), explicit=True)
        return None
    return "unrecognized PlantUML syntax"


def _parse_uml_block(
    b: Any, raw_entries: list[tuple[int, str]], start_line: int, end_line: int, c4_statement: Callable[[Any, int, str], str | None]
) -> list[Any]:
    entries, block_err = _strip_skip_blocks(raw_entries)
    first = next((c for _, c in entries if not c.startswith("!") and not c.lower().startswith(_PREFIX_SKIP)), "")
    if first.lower() == "start" or (first.startswith(":") and first.endswith(";")):
        return [b.make(start_line, end_line, "diagram", "activity", undecided=_ACTIVITY_REASON)]
    c4 = c4_statement if _includes_c4(entries) else None
    closers: list[str] = []
    cls_ctx: tuple[str, int, list[str], str] | None = None
    for line_no, clean in entries:
        if cls_ctx is not None:
            cname, cstart, cmembers, cshape = cls_ctx
            if clean == "}":
                b.add_node(cstart, cname, shape=cshape, members=tuple(cmembers), end_line=line_no, explicit=True)
                cls_ctx = None
            elif not (_DIVIDER_RE.match(clean) or re.match(r"^<<[A-Za-z0-9_-]+>>$", clean)):
                if mname := extract_member_name(clean):
                    cmembers.append(mname)
            continue
        res = _parse_uml_stmt(b, line_no, clean, closers, c4)
        if isinstance(res, str):
            b.undecided(line_no, res, clean)
        elif isinstance(res, tuple):
            cls_ctx = res
    if cls_ctx is not None:
        b.span_error(cls_ctx[1], end_line, f"unclosed class block {cls_ctx[0]!r}")
    if block_err is not None:
        b.span_error(block_err[0], end_line, block_err[1])
    b.finish(end_line, "unclosed {shape} block")
    return [b.make(start_line, end_line, "diagram", "plantuml", undecided="empty PlantUML diagram")] if not b.items else b.items


def parse_plantuml(
    file: str,
    lines: list[str],
    line_offset: int,
    builder_cls: Callable[[str, list[str], int, str], Any],
    c4_statement: Callable[[Any, int, str], str | None],
) -> list[Any]:
    """Parse PlantUML ``lines`` into anchored ``DiagramItem`` records without reading external files.

    Each ``@startuml`` block stands alone: a broken block yields its own errors and never discards another block.
    ``c4_statement`` reads C4 macros in a block that includes the C4-PlantUML library (the Mermaid C4 reader).
    """
    entries, prep_err = _preprocess_puml(lines)
    if prep_err is not None:
        return builder_cls(file, lines, line_offset, "plantuml").error(prep_err[0], prep_err[1])
    if not entries:
        return builder_cls(file, lines, line_offset, "plantuml").error(1, "empty diagram")
    blocks, pre_includes, split_err = _split_blocks(entries, len(lines))
    if split_err is not None:
        return builder_cls(file, lines, line_offset, "plantuml").error(split_err[0], split_err[1])
    items: list[Any] = []
    if pre_includes:
        pre_b = builder_cls(file, lines, line_offset, "plantuml")
        for line_no, inc_line in pre_includes:
            if err := _record_include(pre_b, line_no, inc_line):
                pre_b.undecided(line_no, err, inc_line)
        items.extend(pre_b.items)
    for kind, start_line, end_line, blk_entries in blocks:
        if kind != "uml":
            kb = builder_cls(file, lines, line_offset, kind)
            items.append(kb.make(start_line, end_line, "diagram", kind, undecided=f"unknown diagram type: {kind}"))
            continue
        ub = builder_cls(file, lines, line_offset, "plantuml")
        items.extend(_parse_uml_block(ub, blk_entries, start_line, end_line, c4_statement))
    return items


__all__ = ["C4_CALL_RE", "extract_member_name", "is_plantuml_input", "parse_plantuml"]
