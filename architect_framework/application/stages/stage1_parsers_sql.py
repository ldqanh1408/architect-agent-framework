"""SQL DDL parser: tables, CHECK ... IN and ENUM state sets, foreign keys and views from parsed statements."""

from __future__ import annotations

from pathlib import PurePosixPath

from .sql_statements import statements
from .stage1_parsers_base import LIFECYCLE, PERSISTENCE, ParsedItem, make_item

DERIVED_DATASET = "derived_dataset"
SQL_SCHEMA = "sql_schema"
# Evidence tokens of each SQL structure kind; views derive datasets from underlying tables.
_TOKENS: dict[str, tuple[str, ...]] = {
    "table": (PERSISTENCE, SQL_SCHEMA),
    "relation": (PERSISTENCE, SQL_SCHEMA),
    "view": (PERSISTENCE, DERIVED_DATASET, SQL_SCHEMA),
    "state_set": (LIFECYCLE,),
}


class SqlDdlParser:
    """Maps the statements ``sql_statements`` read to items; a statement that does not parse is a ``parse_error``."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.split("\n")
        sql = statements(text)
        items: list[ParsedItem] = []
        for statement in sql.statements:
            if not statement.parsed:
                first, last = statement.line_start + line_offset, statement.line_end + line_offset
                items.append(
                    make_item(
                        file,
                        lines,
                        statement.line_start,
                        statement.line_end,
                        "parse_error",
                        statement.name or PurePosixPath(file).name,
                        undecided=f"SQL statement does not parse at lines {first}-{last} ({sql.dialect})",
                        offset=line_offset,
                    )
                )
                continue
            for obj in statement.objects:
                items.append(
                    make_item(
                        file,
                        lines,
                        obj.line_start,
                        obj.line_end,
                        obj.kind,
                        obj.name,
                        tokens=_TOKENS[obj.kind],
                        members=obj.members,
                        offset=line_offset,
                    )
                )
        return sorted(items, key=lambda i: (i.line_start, i.line_end))
