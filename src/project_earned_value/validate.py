"""Static validation of the PBIP project against the exported data and the measure registry.

Power BI cannot run in CI, so these checks stand in for opening the report: every reference in the
model and the report must resolve, the CSVs must match the declared columns and types, and the
measures must be exactly the registry's, with the scope guard on every non-additive one.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from project_earned_value.metrics import (
    CUMULATIVE_MEASURES,
    GUARD,
    MEASURE_NAMES,
    MEASURES,
    SCHEDULE_MEASURES,
)
from project_earned_value.schema import TABLES, TMDL_TYPES
from project_earned_value.tmdl import TmdlTable, load_model

NULLABLE = {("DimProject", "actual_duration"), ("FactSchedule", "ieac_t")}
QUALIFIED = re.compile(r"(?:'([^']+)'|\b([A-Za-z_]\w*))\[([^\]]+)\]")
BARE = re.compile(r"\[([^\]]+)\]")
SCOPE_ROLES = ("Values", "Category", "Series")


@dataclass(frozen=True)
class Issue:
    code: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.code}] {self.where}: {self.message}"


@dataclass
class Result:
    issues: list[Issue] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.issues

    def add(self, code: str, where: str, message: str) -> None:
        self.issues.append(Issue(code, where, message))


def _flat(expression: str) -> str:
    return re.sub(r"\s+", "", expression)


def _parses(kind: str, value: str) -> bool:
    try:
        if kind == "int":
            int(value)
        elif kind == "float":
            float(value)
        elif kind == "date":
            date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def check_data(res: Result, tables: dict[str, TmdlTable], data_dir: Path):
    loaded: dict[str, list[dict[str, str]]] = {}
    for name, cols in TABLES.items():
        path = data_dir / f"{name}.csv"
        if not path.exists():
            res.add("csv-missing", name, f"{path.name} not found")
            continue
        header, rows = _read_csv(path)
        want = [c for c, _ in cols]
        if header != want:
            res.add("csv-header", name, f"header {header} does not match schema {want}")
            continue
        loaded[name] = rows
        for col, kind in cols:
            bad = next(
                (
                    r[col]
                    for r in rows
                    if not (r[col] == "" and (name, col) in NULLABLE) and not _parses(kind, r[col])
                ),
                None,
            )
            if bad is not None:
                res.add("csv-type", f"{name}.{col}", f"value {bad!r} is not a valid {kind}")
        table = tables.get(name)
        if table is not None and table.csv_name != f"{name}.csv":
            res.add("partition", name, f"partition reads {table.csv_name!r}, expected {name}.csv")
    return loaded


def check_columns(res: Result, tables: dict[str, TmdlTable]) -> None:
    for name in tables:
        if name not in TABLES:
            res.add("table-extra", name, "table is not in the export schema")
    for name, cols in TABLES.items():
        table = tables.get(name)
        if table is None:
            res.add("table-missing", name, "no TMDL table for exported CSV")
            continue
        declared = [c.name for c in table.columns]
        want = [c for c, _ in cols]
        for col in want:
            if col not in declared:
                res.add("column-missing", f"{name}.{col}", "column in the CSV is not in the model")
        for col in declared:
            if col not in want:
                res.add("column-extra", f"{name}.{col}", "model column is not in the CSV")
        kinds = dict(cols)
        for column in table.columns:
            if column.name in kinds and column.data_type != TMDL_TYPES[kinds[column.name]]:
                res.add(
                    "column-type",
                    f"{name}.{column.name}",
                    f"dataType {column.data_type!r}, expected {TMDL_TYPES[kinds[column.name]]!r}",
                )
            if column.source_column != column.name:
                res.add("column-source", f"{name}.{column.name}", "sourceColumn differs from name")


def check_relationships(res: Result, rels, tables, loaded) -> None:
    for rel in rels:
        label = f"{rel.from_table}.{rel.from_column} -> {rel.to_table}.{rel.to_column}"
        ok = True
        for table, column in ((rel.from_table, rel.from_column), (rel.to_table, rel.to_column)):
            names = [c.name for c in tables[table].columns] if table in tables else []
            if column not in names:
                res.add("relationship", label, f"{table}[{column}] does not exist")
                ok = False
        if not ok or rel.from_table not in loaded or rel.to_table not in loaded:
            continue
        one = [r[rel.to_column] for r in loaded[rel.to_table]]
        if len(set(one)) != len(one):
            res.add("relationship", label, f"{rel.to_table}[{rel.to_column}] is not unique")
        missing = {r[rel.from_column] for r in loaded[rel.from_table]} - set(one)
        if missing:
            res.add("relationship", label, f"{len(missing)} keys have no match on the one side")


def _refs(expression: str) -> tuple[list[tuple[str, str]], list[str]]:
    qualified = [(m.group(1) or m.group(2), m.group(3)) for m in QUALIFIED.finditer(expression)]
    bare = BARE.findall(QUALIFIED.sub("", expression))
    return qualified, bare


# FactSchedule columns that are per-project values and meaningless when summed or maxed
# across projects; a measure reading one of them directly needs the scope guard.
SCHEDULE_COLUMNS = ("es", "spi_t", "ieac_t")


def _check_unregistered_schedule_use(res: Result, name: str, expression: str) -> None:
    """Lint a measure that is not a registered schedule measure.

    It must not read a per-project FactSchedule column without the ISINSCOPE guard, and it must
    not build on a schedule measure without being registered as one.
    """
    qualified, _ = _refs(expression)
    columns = sorted(
        {col for tbl, col in qualified if tbl == "FactSchedule"} & set(SCHEDULE_COLUMNS)
    )
    if columns and _flat(GUARD) not in _flat(expression):
        res.add(
            "unguarded-measure",
            name,
            f"reads FactSchedule[{columns[0]}] without {GUARD}; it would aggregate across projects",
        )
    if any(f"[{s}]" in expression for s in SCHEDULE_MEASURES):
        res.add("schedule-derived", name, "uses a schedule measure but is not registered as one")


def check_measures(res: Result, tables: dict[str, TmdlTable]) -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for table in tables.values():
        for measure in table.measures:
            if measure.name in found:
                res.add("measure-duplicate", measure.name, "defined twice")
            found[measure.name] = (table.name, measure.expression)
    registry = {m.name: m for m in MEASURES}
    for name in MEASURE_NAMES:
        if name not in found:
            res.add("measure-missing", name, "registry measure is not defined in the model")
    for name, (table, expression) in found.items():
        if name not in SCHEDULE_MEASURES:
            _check_unregistered_schedule_use(res, name, expression)
        if name not in registry:
            res.add(
                "measure-extra", name, "model measure is not in project_earned_value/metrics.py"
            )
            continue
        if registry[name].table != table:
            res.add(
                "measure-table", name, f"defined on {table}, registry says {registry[name].table}"
            )
        qualified, bare = _refs(expression)
        for tbl, col in qualified:
            target = tables.get(tbl)
            known = (
                {c.name for c in target.columns} | {m.name for m in target.measures}
                if target
                else set()
            )
            if col not in known:
                res.add("dax-reference", name, f"{tbl}[{col}] does not resolve")
        for ref in bare:
            if ref not in found:
                res.add("dax-reference", name, f"[{ref}] is not a measure")
        flat = _flat(expression)
        if name in SCHEDULE_MEASURES and _flat(GUARD) not in flat:
            res.add(
                "unguarded-measure",
                name,
                f"earned schedule measure {name} lacks {GUARD}; it would sum across projects",
            )
        if name in CUMULATIVE_MEASURES:
            for needle in ("ALL(DimPeriod)", "REMOVEFILTERS(DimDate)"):
                if needle not in flat:
                    res.add("cumulative-measure", name, f"cumulative measure lacks {needle}")
    return found


def _field_refs(node):
    """Yield (kind, entity, property) for every field in a visual's query."""
    if isinstance(node, dict):
        for kind in ("Column", "Measure"):
            if kind in node and "Property" in node[kind]:
                inner = node[kind]
                yield kind, inner["Expression"]["SourceRef"]["Entity"], inner["Property"]
        for value in node.values():
            yield from _field_refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _field_refs(value)


def check_report(res: Result, root: Path, tables: dict[str, TmdlTable]) -> int:
    report = root / "ProjectEarnedValue.Report"
    pbir = report / "definition.pbir"
    if not pbir.exists():
        res.add("report-missing", "definition.pbir", "not found")
        return 0
    ref = json.loads(pbir.read_text(encoding="utf-8"))["datasetReference"]["byPath"]["path"]
    if not (report / ref / "definition" / "model.tmdl").exists():
        res.add("report-dataset", "definition.pbir", f"dataset path {ref!r} does not resolve")
    pages_dir = report / "definition" / "pages"
    order = json.loads((pages_dir / "pages.json").read_text(encoding="utf-8"))["pageOrder"]
    schedule = set(SCHEDULE_MEASURES)
    visuals = 0
    for page in order:
        if not (pages_dir / page / "page.json").exists():
            res.add("report-page", page, "listed in pages.json but page.json is missing")
            continue
        for path in sorted((pages_dir / page / "visuals").glob("*/visual.json")):
            visuals += 1
            where = f"{page}/{path.parent.name}"
            doc = json.loads(path.read_text(encoding="utf-8"))
            for kind, entity, prop in _field_refs(doc):
                table = tables.get(entity)
                if table is None:
                    res.add("binding", where, f"{entity} is not a table")
                elif kind == "Column" and prop not in {c.name for c in table.columns}:
                    res.add("binding", where, f"{entity}[{prop}] is not a column")
                elif kind == "Measure" and prop not in {m.name for m in table.measures}:
                    res.add("binding", where, f"{entity}[{prop}] is not a measure")
            state = doc["visual"]["query"]["queryState"]
            used = {p for _, _, p in _field_refs(state)}
            grouped = {
                (e, p)
                for role in SCOPE_ROLES
                for e, p in [
                    (e, p) for _, e, p in _field_refs(state.get(role, {}).get("projections", []))
                ]
            }
            if used & schedule and ("DimProject", "project_id") not in grouped:
                res.add(
                    "binding-scope",
                    where,
                    "uses an earned schedule measure without DimProject[project_id] as a "
                    "row, axis or legend field, so it would always be blank",
                )
    return visuals


def validate(root: Path) -> Result:
    res = Result()
    model_dir = root / "ProjectEarnedValue.SemanticModel"
    if not (root / "ProjectEarnedValue.pbip").exists():
        res.add("pbip-missing", "ProjectEarnedValue.pbip", "not found")
        return res
    tables, rels = load_model(model_dir)
    check_columns(res, tables)
    loaded = check_data(res, tables, root / "data")
    check_relationships(res, rels, tables, loaded)
    measures = check_measures(res, tables)
    visuals = check_report(res, root, tables)
    res.counts = {
        "tables": len(tables),
        "columns": sum(len(t.columns) for t in tables.values()),
        "relationships": len(rels),
        "measures": len(measures),
        "visuals": visuals,
        "csv rows": sum(len(r) for r in loaded.values()),
    }
    return res
