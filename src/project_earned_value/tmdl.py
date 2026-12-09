"""A small reader for the subset of TMDL this project writes (tables, columns, measures,
relationships, partitions)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TmdlColumn:
    name: str
    data_type: str = ""
    source_column: str = ""


@dataclass
class TmdlMeasure:
    name: str
    expression: str


@dataclass
class TmdlTable:
    name: str
    columns: list[TmdlColumn] = field(default_factory=list)
    measures: list[TmdlMeasure] = field(default_factory=list)
    csv_name: str = ""


@dataclass
class TmdlRelationship:
    from_table: str
    from_column: str
    to_table: str
    to_column: str


def unquote(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] == "'" and name[-1] == "'":
        return name[1:-1].replace("''", "'")
    return name


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip("\t"))


def parse_table(text: str) -> TmdlTable:
    lines = text.splitlines()
    table: TmdlTable | None = None
    column: TmdlColumn | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        depth = _indent(line)
        if depth == 0 and stripped.startswith("table "):
            table = TmdlTable(unquote(stripped[len("table ") :]))
        elif table is not None and depth == 1:
            column = None
            if stripped.startswith("column "):
                column = TmdlColumn(unquote(stripped[len("column ") :]))
                table.columns.append(column)
            elif stripped.startswith("measure "):
                head, _, rest = stripped[len("measure ") :].partition(" =")
                body = [rest.strip()] if rest.strip() else []
                while i + 1 < len(lines) and (
                    _indent(lines[i + 1]) >= 3 or not lines[i + 1].strip()
                ):
                    i += 1
                    if lines[i].strip() and _indent(lines[i]) >= 3:
                        body.append(lines[i].strip())
                table.measures.append(TmdlMeasure(unquote(head), "\n".join(body)))
            elif stripped.startswith("partition "):
                pass
        elif table is not None and depth == 2 and column is not None:
            key, _, value = stripped.partition(":")
            if key == "dataType":
                column.data_type = value.strip()
            elif key == "sourceColumn":
                column.source_column = value.strip()
        elif table is not None and depth >= 3:
            match = re.search(r'File\.Contents\(DataFolder & "/([^"]+)"\)', stripped)
            if match:
                table.csv_name = match.group(1)
        i += 1
    if table is None:
        raise ValueError("no table declaration found")
    return table


def parse_relationships(text: str) -> list[TmdlRelationship]:
    out: list[TmdlRelationship] = []
    current: dict[str, str] = {}
    for line in text.splitlines() + ["relationship end"]:
        stripped = line.strip()
        if stripped.startswith("relationship "):
            if current:
                out.append(_relationship(current))
            current = {}
        elif ":" in stripped:
            key, _, value = stripped.partition(":")
            current[key.strip()] = value.strip()
    return out


def _relationship(props: dict[str, str]) -> TmdlRelationship:
    from_table, _, from_column = props["fromColumn"].partition(".")
    to_table, _, to_column = props["toColumn"].partition(".")
    return TmdlRelationship(unquote(from_table), unquote(from_column), unquote(to_table), to_column)


def load_model(model_dir: Path) -> tuple[dict[str, TmdlTable], list[TmdlRelationship]]:
    definition = model_dir / "definition"
    tables: dict[str, TmdlTable] = {}
    for path in sorted((definition / "tables").glob("*.tmdl")):
        table = parse_table(path.read_text(encoding="utf-8"))
        tables[table.name] = table
    rels = parse_relationships((definition / "relationships.tmdl").read_text(encoding="utf-8"))
    return tables, rels
