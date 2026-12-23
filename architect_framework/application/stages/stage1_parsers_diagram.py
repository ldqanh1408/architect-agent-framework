"""Stage 1 diagram parser for Mermaid and PlantUML sources and fenced blocks (P08-11, P08-12, SPEC_14 S14.2).

Parses Mermaid (``flowchart``/``graph``, ``sequenceDiagram``, ``C4Context``/``C4Container``/``C4Component``,
``classDiagram``, ``erDiagram``, ``stateDiagram``/``stateDiagram-v2``) and PlantUML (``@startuml``..``@enduml``
and raw blocks) into line-anchored ``diagram_node``, ``diagram_edge``, ``diagram_group``, and ``diagram_include`` items.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from .stage1_parsers_base import ParsedItem, make_item
from .stage1_parsers_plantuml import C4_CALL_RE as _C4_CALL_RE, extract_member_name as _member_name, is_plantuml_input, parse_plantuml

_FLOW_DIRS = frozenset("TB TD BT RL LR".split())
_FLOW_KINDS = frozenset("flowchart flowchart-v2 flowchart-elk graph".split())
_C4_KINDS = frozenset("C4Context C4Container C4Component C4Dynamic C4Deployment".split())
_C4_ELEMENTS = frozenset((
    "Person Person_Ext System System_Ext SystemDb SystemDb_Ext SystemQueue SystemQueue_Ext Container Container_Ext "
    "ContainerDb ContainerDb_Ext ContainerQueue ContainerQueue_Ext Component Component_Ext ComponentDb ComponentDb_Ext "
    "ComponentQueue ComponentQueue_Ext").split())
_C4_BOUNDARIES = frozenset("Enterprise_Boundary System_Boundary Container_Boundary Boundary Deployment_Node Node Node_L Node_R".split())
_C4_RELS = frozenset("Rel Rel_Back Rel_Neighbor Rel_D Rel_Down Rel_U Rel_Up Rel_L Rel_Left Rel_R Rel_Right BiRel BiRel_D BiRel_U BiRel_L BiRel_R".split())
_C4_SKIP = ("title ", "updatelayoutconfig(", "updateelementstyle(", "updaterelstyle(", "acctitle", "accdescr")
_FLOW_SKIP = ("classdef ", "class ", "style ", "linkstyle ", "click ", "direction ", "acctitle", "accdescr")
_SEQ_OPEN = frozenset("box alt opt loop par critical break rect".split())
_SEQ_MID = frozenset("else and option".split())
_FLOW_SHAPES: tuple[tuple[str, str, str], ...] = (
    ("(((", ")))", "double_circle"), ("((", "))", "circle"), ("([", "])", "stadium"), ("[[", "]]", "subroutine"),
    ("[(", ")]", "cylinder"), ("{{", "}}", "hexagon"), ("[/", "/]", "parallelogram"), ("[\\", "\\]", "parallelogram"),
    ("[/", "\\]", "trapezoid"), ("[\\", "/]", "trapezoid"), (">", "]", "asymmetric"), ("[", "]", "rect"), ("(", ")", "round"), ("{", "}", "diamond"),
)

_HEADER_RE = re.compile(r"^(?P<kind>[A-Za-z][A-Za-z0-9_-]*)(?:\s+(?P<rest>.*))?$")
_SUB_ID_RE = re.compile(r'^subgraph\s+[A-Za-z0-9_.-]+\s*\[\s*"?(?P<title>[^"\]]+?)"?\s*\]\s*$', re.I)
_SUB_TITLE_RE = re.compile(r'^subgraph\s+"?(?P<title>.+?)"?\s*$', re.I)
_FLOW_EDGE_RE = re.compile(
    r"(?:--\s+(?P<mid1>[^\n]+?)\s+(?:--+>|---+|--+[ox]))"
    r"|(?:-\.(?![-.])\s*(?P<mid2>[^\n]+?)\s*(?:\.->|\.-))"
    r"|(?:==\s+(?P<mid3>[^\n]+?)\s*(?:==+>|===+))"
    r"|(?:<?(?:--+>|---+|--+[ox]|-\.+->|-\.+-|==+>|===+|~~~)(?:\|(?P<pipe>[^|]*)\|)?)"
)
_FLOW_ID_RE = re.compile(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*")
_FLOW_CLS_RE = re.compile(r"^:::[A-Za-z0-9_-]+")
_SEQ_DECL_RE = re.compile(r"^(?:create\s+)?(?P<shape>participant|actor)\s+(?P<id>[A-Za-z0-9_.-]+)(?:\s+as\s+(?P<label>.+))?$", re.I)
_SEQ_MSG_RE = re.compile(
    r"^(?P<src>[A-Za-z0-9_.]+?(?:-[A-Za-z0-9_.]+)*?)\s*"
    r"(?P<arrow><<-->>|<<->>|-->>|--x|--\)|-->|->>|-x|-\)|->)(?:[+-])?\s*(?P<dst>[A-Za-z0-9_.-]+)(?:\s*:\s*(?P<label>.*))?$"
)
_CLASS_BLK_RE = re.compile(r'^class\s+(?P<name>[A-Za-z_][A-Za-z0-9_~.-]*)(?:\s*\["[^"]*"\])?\s*(?P<brace>\{)?$')
_CLASS_REL_RE = re.compile(
    r'^(?P<src>[A-Za-z_][A-Za-z0-9_~.-]*)(?:\s+"[^"]*")?\s+'
    r'(?:<\|--|--\|>|\*--|--\*|o--|--o|<--|-->|--|\.\.>|\.\.\|>|<\.\.|<\|\.\.|\.\.)\s+'
    r'(?:"[^"]*"\s+)?(?P<dst>[A-Za-z_][A-Za-z0-9_~.-]*)(?:\s*:\s*(?P<label>.*))?$'
)
_CLASS_INL_RE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_~.-]*)\s*:\s*(?P<member>.+)$")
_CLASS_ST_RE = re.compile(r"^<<(?P<st>[A-Za-z0-9_-]+)>>\s*(?P<name>[A-Za-z_][A-Za-z0-9_~.-]*)$")
_ER_BLK_RE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_-]*)\s*\{$")
_ER_REL_RE = re.compile(
    r"^(?P<src>[A-Za-z_][A-Za-z0-9_-]*(?:\[[^\]]+\])?)\s+(?:[|o}][|o}](?:--|\.\.)[|o{][|o{]|[|o}](?:--|\.\.)[|o{]|1(?:--|\.\.)[|o{][|o{]?)\s+"
    r"(?P<dst>[A-Za-z_][A-Za-z0-9_-]*(?:\[[^\]]+\])?)(?:\s*:\s*(?P<label>.+?))?\s*$"
)
_ER_SOLO_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_ST_TRANS_RE = re.compile(r"^(?P<src>\[\*\]|[A-Za-z_][A-Za-z0-9_.-]*)\s*-->\s*(?P<dst>\[\*\]|[A-Za-z_][A-Za-z0-9_.-]*)(?:\s*:\s*(?P<label>.*))?$")
_ST_AS_RE = re.compile(r'^state\s+"(?P<label>[^"]+)"\s+as\s+(?P<id>[A-Za-z_][A-Za-z0-9_.-]*)\s*(?P<brace>\{)?$')
_ST_ST_RE = re.compile(r"^state\s+(?P<id>[A-Za-z_][A-Za-z0-9_.-]*)\s*<<(?P<st>fork|join|choice)>>$")
_ST_DECL_RE = re.compile(r"^state\s+(?P<id>[A-Za-z_][A-Za-z0-9_.-]*)\s*(?P<brace>\{)?$")
_ST_DESC_RE = re.compile(r"^(?P<id>[A-Za-z_][A-Za-z0-9_.-]*)\s*:\s*(?P<desc>.+)$")


@dataclass(frozen=True)
class DiagramItem(ParsedItem):
    """Diagram structural item extending ``ParsedItem`` with ``diagram_kind``, ``shape``, and ``file#L<n>`` anchor."""

    diagram_kind: str = ""
    shape: str = ""
    anchor: str = ""


_DIAGRAM_KIND_TOKENS: dict[str, tuple[str, ...]] = {
    "C4Context": ("c4_context",),
    "C4Component": ("c4_component",),
    "C4Deployment": ("deployment_diagram",),
    "sequenceDiagram": ("sequence_diagram",),
    "stateDiagram": ("state_diagram", "state_machine"),
    "stateDiagram-v2": ("state_diagram", "state_machine"),
    "flowchart": ("dataflow_diagram",),
    "flowchart-v2": ("dataflow_diagram",),
    "flowchart-elk": ("dataflow_diagram",),
    "graph": ("dataflow_diagram",),
}


class _Builder:
    """Collects anchored ``DiagramItem`` records and tracks open group/block scopes."""

    def __init__(self, file: str, lines: list[str], offset: int, diagram_kind: str) -> None:
        self.file, self.lines, self.offset, self.diagram_kind = file, lines, offset, diagram_kind
        self.items: list[DiagramItem] = []
        self._nodes: dict[str, tuple[int, bool]] = {}
        self.groups: list[tuple[str, str, int, list[str]]] = []

    def make(self, start: int, end: int, kind: str, name: str, *, shape: str = "", members: tuple[str, ...] = (), undecided: str = "") -> DiagramItem:
        tokens = () if (undecided or kind == "parse_error") else _DIAGRAM_KIND_TOKENS.get(self.diagram_kind, ())
        b = make_item(self.file, self.lines, start, end, kind, name, tokens=tokens, members=members, undecided=undecided, offset=self.offset)
        return DiagramItem(b.kind, b.name, b.file, b.line_start, b.line_end, b.sha256, b.tokens, b.members, b.undecided_reason, self.diagram_kind, shape, f"{self.file}#L{b.line_start}")

    def error(self, line_no: int, reason: str) -> list[DiagramItem]:
        err_line = max(1, min(line_no, len(self.lines)))
        return [self.make(err_line, err_line, "parse_error", self.file, undecided=f"line {err_line + self.offset}: {reason}")]

    def undecided(self, line_no: int, reason: str, stmt: str) -> None:
        """Record one statement that cannot be read as an undecided item at its own line; parsing goes on."""
        self.items.extend(self.error(line_no, f"{reason}: `{stmt}`"))

    def span_error(self, start: int, end: int, reason: str) -> None:
        """Record a structural error from ``start`` to ``end``; the items already read stay."""
        self.items.append(self.make(start, end, "parse_error", self.file, undecided=f"line {start + self.offset}: {reason}"))

    def finish(self, end_line: int, reason: str) -> list[DiagramItem]:
        """Turn each group still open into a ``parse_error`` from its opening line to ``end_line`` and return the items."""
        for name, shape, start_line, _ in self.groups:
            self.span_error(start_line, end_line, reason.format(name=name, shape=shape))
        self.groups.clear()
        return self.items

    def add_node(self, line_no: int, node_id: str, *, shape: str = "", members: tuple[str, ...] = (), end_line: int | None = None, explicit: bool = True) -> None:
        for _, _, _, g_members in self.groups:
            g_members.append(node_id)
        existing = self._nodes.get(node_id)
        item = self.make(line_no, end_line or line_no, "diagram_node", node_id, shape=shape, members=members)
        if existing is None:
            self._nodes[node_id] = (len(self.items), explicit)
            self.items.append(item)
        elif explicit and (not existing[1] or (members and not self.items[existing[0]].members)):
            self._nodes[node_id] = (existing[0], True)
            self.items[existing[0]] = item

    def add_edge(self, line_no: int, src: str, dst: str, label: str = "") -> None:
        lbl = label.strip().strip('"')
        self.items.append(self.make(line_no, line_no, "diagram_edge", f"{src} -> {dst}: {lbl}" if lbl else f"{src} -> {dst}", members=(src, dst, lbl) if lbl else (src, dst)))

    def connect(self, line_no: int, src: str, dst: str, label: str = "", *, shape: str = "", skip_pseudo: bool = False) -> None:
        if not skip_pseudo or src != "[*]":
            self.add_node(line_no, src, shape=shape, explicit=False)
        if not skip_pseudo or dst != "[*]":
            self.add_node(line_no, dst, shape=shape, explicit=False)
        self.add_edge(line_no, src, dst, label)

    def open_group(self, line_no: int, name: str, shape: str) -> None:
        self.groups.append((name, shape, line_no, []))

    def close_group(self, line_no: int) -> bool:
        if not self.groups:
            return False
        name, shape, start_line, members = self.groups.pop()
        if name:
            self.items.append(self.make(start_line, line_no, "diagram_group", name, shape=shape, members=tuple(dict.fromkeys(members))))
        return True


def _strip_comment(raw: str) -> tuple[str, bool]:
    in_q, i = False, 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and in_q:
            i += 2
            continue
        if ch == '"':
            in_q = not in_q
        elif not in_q and raw.startswith("%%", i):
            return raw[:i].strip(), True
        i += 1
    return raw.strip(), not in_q


def _preprocess(lines: list[str]) -> tuple[list[tuple[int, str]], tuple[int, str] | None]:
    out, idx, in_dir, dir_line = [], 0, False, 0
    if lines and lines[0].strip() == "---":
        idx = next((j for j in range(1, len(lines)) if lines[j].strip() == "---"), -1)
        if idx < 0:
            return [], (1, "unclosed YAML frontmatter")
        idx += 1
    for line_no in range(idx + 1, len(lines) + 1):
        stripped = lines[line_no - 1].strip()
        if in_dir:
            in_dir = "}%%" not in stripped
            continue
        if stripped.startswith("%%{"):
            if "}%%" not in stripped[3:]:
                in_dir, dir_line = True, line_no
            continue
        clean, balanced = _strip_comment(stripped)
        if not balanced:
            return [], (line_no, "unclosed quote")
        if clean:
            out.append((line_no, clean))
    return ([], (dir_line, "unclosed %%{...}%% directive")) if in_dir else (out, None)


def _strip_notes(entries: list[tuple[int, str]]) -> list[tuple[int, str]]:
    kept, in_note = [], False
    for line_no, clean in entries:
        low = clean.lower()
        if in_note:
            in_note = low != "end note"
            continue
        if low.startswith("note "):
            in_note = ":" not in clean
            continue
        kept.append((line_no, clean))
    return kept


def _find_closing(text: str, start: int, cl: str) -> int:
    in_q, i = False, start
    while i < len(text):
        if text[i] == "\\" and in_q:
            i += 2
            continue
        if text[i] == '"':
            in_q = not in_q
        elif not in_q and text.startswith(cl, i):
            return i
        i += 1
    return -1


def _parse_flow_node(stmt: str, pos: int) -> tuple[str, str, str, int] | None:
    m = _FLOW_ID_RE.match(stmt, pos)
    if not m:
        return None
    nid, pos, shape, label = m.group(0), m.end(), "", ""
    if stmt.startswith("@{", pos):
        if (end := _find_closing(stmt, pos + 2, "}")) < 0:
            return None
        body = stmt[pos + 2 : end]
        sm, lm = re.search(r"\bshape\s*:\s*([A-Za-z0-9_-]+)", body), re.search(r'\blabel\s*:\s*"([^"]*)"', body)
        shape, label, pos = (sm.group(1) if sm else "node"), (lm.group(1) if lm else ""), end + 1
    elif matched := [s for s in _FLOW_SHAPES if stmt.startswith(s[0], pos)]:
        max_op = max(len(op) for op, _, _ in matched)
        cands = [(end, op, cl, sh) for op, cl, sh in matched if len(op) == max_op and (end := _find_closing(stmt, pos + len(op), cl)) >= 0]
        if not cands:
            return None
        end, op, cl, shape = min(cands, key=lambda c: c[0])
        label, pos = stmt[pos + len(op) : end].strip().strip('"'), end + len(cl)
    if cm := _FLOW_CLS_RE.match(stmt, pos):
        pos = cm.end()
    return nid, shape, label, pos


def _parse_flow_group(stmt: str, pos: int) -> tuple[list[tuple[str, str, str]], int] | None:
    nodes: list[tuple[str, str, str]] = []
    while True:
        while pos < len(stmt) and stmt[pos].isspace():
            pos += 1
        if (parsed := _parse_flow_node(stmt, pos)) is None:
            return None
        nodes.append(parsed[:3])
        pos = parsed[3]
        while pos < len(stmt) and stmt[pos].isspace():
            pos += 1
        if pos >= len(stmt) or stmt[pos] != "&":
            return nodes, pos
        pos += 1


def _add_flow_nodes(b: _Builder, line_no: int, group: list[tuple[str, str, str]]) -> None:
    for nid, sh, lbl in group:
        b.add_node(line_no, nid, shape=sh, members=(lbl,) if lbl and lbl != nid else (), explicit=bool(sh))


def _parse_flow_stmt(b: _Builder, line_no: int, stmt: str) -> str | None:
    low = stmt.lower()
    if low.startswith(_FLOW_SKIP) or low == "}":
        return None
    if low == "end":
        return None if b.close_group(line_no) else "unexpected 'end' outside subgraph"
    if low.startswith("subgraph"):
        m = _SUB_ID_RE.match(stmt) or _SUB_TITLE_RE.match(stmt)
        if not (m and m.group("title").strip()):
            return "malformed subgraph declaration"
        b.open_group(line_no, m.group("title").strip(), "subgraph")
        return None
    if (grp := _parse_flow_group(stmt, 0)) is None:
        return "unrecognized flowchart syntax"
    groups, labels, pos = [grp[0]], [], grp[1]
    while pos < len(stmt):
        em = _FLOW_EDGE_RE.match(stmt, pos)
        if not em:
            return "unexpected token after node"
        labels.append(next((g for g in (em.group("pipe"), em.group("mid1"), em.group("mid2"), em.group("mid3")) if g is not None), ""))
        if (rhs_grp := _parse_flow_group(stmt, em.end())) is None:
            return "expected target node after edge"
        groups.append(rhs_grp[0])
        pos = rhs_grp[1]
    for idx, group in enumerate(groups):
        _add_flow_nodes(b, line_no, group)
        if idx:
            for src, _, _ in groups[idx - 1]:
                for dst, _, _ in group:
                    b.add_edge(line_no, src, dst, labels[idx - 1])
    return None


def _parse_flowchart(b: _Builder, entries: list[tuple[int, str]]) -> list[DiagramItem]:
    for line_no, clean in entries:
        for part in (p.strip() for p in clean.split(";") if p.strip()):
            if err := _parse_flow_stmt(b, line_no, part):
                b.undecided(line_no, err, part)
    return b.finish(len(b.lines), "unclosed subgraph {name!r}")


def _parse_sequence(b: _Builder, entries: list[tuple[int, str]]) -> list[DiagramItem]:
    skip = ("autonumber ", "title ", "activate ", "deactivate ", "destroy ", "link ", "links ", "properties ", "details ", "acctitle", "accdescr")
    for line_no, clean in _strip_notes(entries):
        low = clean.lower()
        if low == "autonumber" or low.startswith(skip):
            continue
        head = low.split(None, 1)[0]
        if head in _SEQ_OPEN:
            b.open_group(line_no, clean[len(head) :].strip().strip('"') if head == "box" else "", head)
        elif head in _SEQ_MID:
            if not b.groups:
                b.undecided(line_no, f"unexpected {head!r} outside block", clean)
        elif low == "end":
            if not b.close_group(line_no):
                b.undecided(line_no, "unexpected 'end' outside block", clean)
        elif dm := _SEQ_DECL_RE.match(clean):
            lbl, nid = (dm.group("label") or "").strip().strip('"'), dm.group("id")
            b.add_node(line_no, nid, shape=dm.group("shape").lower(), members=(lbl,) if lbl and lbl != nid else (), explicit=True)
        elif mm := _SEQ_MSG_RE.match(clean):
            b.connect(line_no, mm.group("src"), mm.group("dst"), mm.group("label") or "")
        else:
            b.undecided(line_no, "unrecognized sequenceDiagram syntax", clean)
    return b.finish(len(b.lines), "unclosed {shape} block")


def _split_c4_args(arg_text: str) -> list[str] | None:
    args, cur, in_q, depth, i = [], [], False, 0, 0
    while i < len(arg_text):
        ch = arg_text[i]
        if ch == "\\" and in_q:
            i += 2
            continue
        if ch == '"':
            in_q = not in_q
        elif not in_q:
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    return None
                depth -= 1
            elif ch == "," and depth == 0:
                args.append("".join(cur).strip().strip('"'))
                cur, i = [], i + 1
                continue
        cur.append(ch)
        i += 1
    if in_q or depth != 0:
        return None
    tail = "".join(cur).strip().strip('"')
    return [*args, tail] if tail else args


def _c4_statement(b: _Builder, line_no: int, stmt: str) -> str | None:
    """Read one C4 statement (Mermaid C4 or a C4-PlantUML macro) into ``b``; return why it cannot be read, or ``None``."""
    if stmt.lower().startswith(_C4_SKIP):
        return None
    if stmt == "}":
        return None if b.close_group(line_no) else "unexpected '}' outside C4 boundary"
    m = _C4_CALL_RE.match(stmt)
    args = _split_c4_args(m.group("args")) if m else None
    if not m or args is None:
        return "unrecognized or malformed C4 statement"
    fn, pos_args = m.group("fn"), [a for a in args if not a.startswith("$")]
    if fn in _C4_BOUNDARIES and m.group("brace") and pos_args and pos_args[0]:
        b.open_group(line_no, pos_args[0], fn)
    elif fn in _C4_ELEMENTS and not m.group("brace") and pos_args and pos_args[0]:
        lbl = pos_args[1] if len(pos_args) > 1 and pos_args[1] else ""
        b.add_node(line_no, pos_args[0], shape=fn, members=(lbl,) if lbl and lbl != pos_args[0] else (), explicit=True)
    elif fn in _C4_RELS and not m.group("brace") and len(pos_args) >= 2 and pos_args[0] and pos_args[1]:
        b.connect(line_no, pos_args[0], pos_args[1], pos_args[2] if len(pos_args) > 2 else "")
    else:
        return f"invalid C4 call {fn!r}"
    return None


def _parse_c4(b: _Builder, entries: list[tuple[int, str]]) -> list[DiagramItem]:
    for line_no, clean in entries:
        if err := _c4_statement(b, line_no, clean):
            b.undecided(line_no, err, clean)
    return b.finish(len(b.lines), "unclosed C4 boundary {name!r}")


def _parse_class(b: _Builder, entries: list[tuple[int, str]]) -> list[DiagramItem]:
    cls_ctx: tuple[str, int, list[str], str] | None = None
    skip = ("direction ", "note ", "link ", "callback ", "style ", "classdef ", "cssclass ", "title ", "acctitle", "accdescr")
    for line_no, clean in entries:
        low = clean.lower()
        if cls_ctx is not None:
            cname, cstart, cmembers, cshape = cls_ctx
            if clean == "}":
                b.add_node(cstart, cname, shape=cshape, members=tuple(cmembers), end_line=line_no, explicit=True)
                cls_ctx = None
            elif sm := re.match(r"^<<([A-Za-z0-9_-]+)>>$", clean):
                cls_ctx = (cname, cstart, cmembers, f"class:{sm.group(1)}")
            elif mname := _member_name(clean):
                cmembers.append(mname)
            continue
        if low.startswith(skip):
            continue
        if low.startswith("namespace ") and clean.endswith("{"):
            if ns := clean[10:-1].strip():
                b.open_group(line_no, ns, "namespace")
            else:
                b.undecided(line_no, "empty namespace name", clean)
        elif clean == "}":
            if not b.close_group(line_no):
                b.undecided(line_no, "unexpected '}' in classDiagram", clean)
        elif cm := _CLASS_BLK_RE.match(clean):
            if cm.group("brace"):
                cls_ctx = (cm.group("name"), line_no, [], "class")
            else:
                b.add_node(line_no, cm.group("name"), shape="class", explicit=True)
        elif st := _CLASS_ST_RE.match(clean):
            b.add_node(line_no, st.group("name"), shape=f"class:{st.group('st')}", explicit=True)
        elif rm := _CLASS_REL_RE.match(clean):
            b.connect(line_no, rm.group("src"), rm.group("dst"), rm.group("label") or "", shape="class")
        elif im := _CLASS_INL_RE.match(clean):
            mname = _member_name(im.group("member"))
            b.add_node(line_no, im.group("name"), shape="class", members=(mname,) if mname else (), explicit=False)
        else:
            b.undecided(line_no, "unrecognized classDiagram syntax", clean)
    if cls_ctx is not None:
        b.span_error(cls_ctx[1], len(b.lines), f"unclosed class block {cls_ctx[0]!r}")
    return b.finish(len(b.lines), "unclosed namespace {name!r}")


def _parse_er(b: _Builder, entries: list[tuple[int, str]]) -> list[DiagramItem]:
    ent_ctx: tuple[str, int, list[str]] | None = None
    for line_no, clean in entries:
        if ent_ctx is not None:
            ename, estart, emembers = ent_ctx
            if clean == "}":
                b.add_node(estart, ename, shape="entity", members=tuple(emembers), end_line=line_no, explicit=True)
                ent_ctx = None
            elif len(parts := clean.split()) >= 2:
                emembers.append(parts[1])
            else:
                b.undecided(line_no, "erDiagram attribute requires type and name", clean)
            continue
        if clean.lower().startswith(("title ", "direction ", "acctitle", "accdescr")):
            continue
        if bm := _ER_BLK_RE.match(clean):
            ent_ctx = (bm.group("name"), line_no, [])
        elif rm := _ER_REL_RE.match(clean):
            b.connect(line_no, rm.group("src").split("[", 1)[0], rm.group("dst").split("[", 1)[0], rm.group("label") or "", shape="entity")
        elif _ER_SOLO_RE.match(clean):
            b.add_node(line_no, clean, shape="entity", explicit=True)
        else:
            b.undecided(line_no, "unrecognized erDiagram syntax", clean)
    if ent_ctx is not None:
        b.span_error(ent_ctx[1], len(b.lines), f"unclosed entity block {ent_ctx[0]!r}")
    return b.items


def _parse_state(b: _Builder, entries: list[tuple[int, str]]) -> list[DiagramItem]:
    skip = ("direction ", "title ", "classdef ", "class ", "style ", "acctitle", "accdescr")
    for line_no, clean in _strip_notes(entries):
        if clean == "--" or clean.lower().startswith(skip):
            continue
        if clean == "}":
            if not b.close_group(line_no):
                b.undecided(line_no, "unexpected '}' in stateDiagram", clean)
        elif am := _ST_AS_RE.match(clean):
            if am.group("brace"):
                b.open_group(line_no, am.group("id"), "state")
            else:
                b.add_node(line_no, am.group("id"), shape="state", members=(am.group("label"),), explicit=True)
        elif sm := _ST_ST_RE.match(clean):
            b.add_node(line_no, sm.group("id"), shape=sm.group("st"), explicit=True)
        elif dm := _ST_DECL_RE.match(clean):
            if dm.group("brace"):
                b.open_group(line_no, dm.group("id"), "state")
            else:
                b.add_node(line_no, dm.group("id"), shape="state", explicit=True)
        elif tm := _ST_TRANS_RE.match(clean):
            b.connect(line_no, tm.group("src"), tm.group("dst"), tm.group("label") or "", shape="state", skip_pseudo=True)
        elif dsc := _ST_DESC_RE.match(clean):
            b.add_node(line_no, dsc.group("id"), shape="state", members=(dsc.group("desc").strip(),), explicit=True)
        else:
            b.undecided(line_no, "unrecognized stateDiagram syntax", clean)
    return b.finish(len(b.lines), "unclosed state block {name!r}")


class DiagramParser:
    """Stage 1 parser for Mermaid and PlantUML diagrams (``*.mmd``, ``*.mermaid``, ``*.puml``, ``*.plantuml``, ``*.iuml``, and fences)."""

    def __init__(self, syntax: str = "") -> None:
        self._syntax = syntax

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.splitlines()
        if self._syntax == "plantuml" or (not self._syntax and is_plantuml_input(file, lines)):
            return parse_plantuml(file, lines, line_offset, _Builder, _c4_statement)  # type: ignore[return-value]
        entries, prep_err = _preprocess(lines)
        if prep_err is not None:
            return _Builder(file, lines, line_offset, "").error(prep_err[0], prep_err[1])  # type: ignore[return-value]
        if not entries:
            return _Builder(file, lines, line_offset, "").error(1, "empty diagram")  # type: ignore[return-value]
        head_line, head_text = entries[0]
        if not (hm := _HEADER_RE.match(head_text)):
            return _Builder(file, lines, line_offset, "").error(head_line, "expected Mermaid diagram header")  # type: ignore[return-value]
        kind, rest = hm.group("kind"), (hm.group("rest") or "").strip()
        builder, body = _Builder(file, lines, line_offset, kind), entries[1:]
        if kind in _FLOW_KINDS:
            if rest and rest.rstrip(";").upper() not in _FLOW_DIRS:
                return builder.error(head_line, f"invalid {kind} direction {rest!r}")  # type: ignore[return-value]
            return _parse_flowchart(builder, body)  # type: ignore[return-value]
        dispatch = {
            "sequenceDiagram": _parse_sequence, "classDiagram": _parse_class, "classDiagram-v2": _parse_class,
            "erDiagram": _parse_er, "stateDiagram": _parse_state, "stateDiagram-v2": _parse_state,
            **{k: _parse_c4 for k in _C4_KINDS},
        }
        handler = dispatch.get(kind)
        if handler is None:
            return [builder.make(head_line, len(lines), "diagram", kind, undecided=f"unknown diagram type: {kind}")]
        return builder.error(head_line, "unexpected header tail") if rest else handler(builder, body)  # type: ignore[return-value]


__all__ = ["DiagramItem", "DiagramParser"]
