from __future__ import annotations

import json
from pathlib import Path

from project_earned_value.metrics import MEASURE_NAMES, SCHEDULE_MEASURES
from project_earned_value.tmdl import parse_relationships, parse_table
from project_earned_value.validate import validate

MODEL = "ProjectEarnedValue.SemanticModel/definition"


def table_path(root: Path, name: str) -> Path:
    return root / MODEL / "tables" / f"{name}.tmdl"


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def codes(result) -> set[str]:
    return {issue.code for issue in result.issues}


def test_committed_project_validates(pbip):
    result = validate(pbip)
    assert result.ok, [str(i) for i in result.issues]
    assert result.counts["measures"] == len(MEASURE_NAMES) == 17
    assert result.counts["relationships"] == 7
    assert result.counts["visuals"] == 15


def test_measures_match_the_registry_exactly(pbip):
    defined = []
    for path in (pbip / MODEL / "tables").glob("*.tmdl"):
        defined += [m.name for m in parse_table(path.read_text(encoding="utf-8")).measures]
    assert sorted(defined) == sorted(MEASURE_NAMES)


def test_every_schedule_measure_carries_the_guard(pbip):
    table = parse_table(table_path(pbip, "FactSchedule").read_text(encoding="utf-8"))
    guarded = {
        m.name for m in table.measures if "ISINSCOPE(DimProject[project_id])" in m.expression
    }
    assert guarded == set(SCHEDULE_MEASURES) == {"ES", "SPI(t)", "IEAC(t)", "EAC ES"}


def test_removing_the_guard_from_spi_t_fails_the_lint_naming_it(pbip):
    edit(
        table_path(pbip, "FactSchedule"),
        "IF(\n\t\t\t\tISINSCOPE(DimProject[project_id]),\n\t\t\t\tDIVIDE(MAX(FactSchedule[es]), "
        "MAX(FactSchedule[idx]))\n\t\t\t)",
        "DIVIDE(MAX(FactSchedule[es]), MAX(FactSchedule[idx]))",
    )
    result = validate(pbip)
    bad = [i for i in result.issues if i.code == "unguarded-measure"]
    assert [i.where for i in bad] == ["SPI(t)"]


def test_an_unguarded_copy_of_spi_t_is_reported_by_name(pbip):
    path = table_path(pbip, "FactSchedule")
    text = path.read_text(encoding="utf-8")
    copy = (
        "\tmeasure 'SPI(t) copy' = DIVIDE(MAX(FactSchedule[es]), MAX(FactSchedule[idx]))\n"
        "\t\tformatString: 0.000\n\n"
    )
    path.write_text(text.replace("\tcolumn period_key", copy + "\tcolumn period_key", 1))
    result = validate(pbip)
    assert any(i.where == "SPI(t) copy" and i.code == "measure-extra" for i in result.issues)
    # the guard lint also covers a measure that is not in the registry
    assert any(i.where == "SPI(t) copy" and i.code == "unguarded-measure" for i in result.issues)
    assert not result.ok


def test_a_guarded_unregistered_measure_is_not_an_unguarded_measure(pbip):
    path = table_path(pbip, "FactSchedule")
    text = path.read_text(encoding="utf-8")
    copy = (
        "\tmeasure 'ES copy' = IF(ISINSCOPE(DimProject[project_id]), MAX(FactSchedule[es]))\n"
        "\t\tformatString: 0.000\n\n"
    )
    path.write_text(text.replace("\tcolumn period_key", copy + "\tcolumn period_key", 1))
    result = validate(pbip)
    assert [i.code for i in result.issues if i.where == "ES copy"] == ["measure-extra"]


def test_a_missing_column_fails(pbip):
    path = table_path(pbip, "FactSchedule")
    text = path.read_text(encoding="utf-8")
    start = text.index("\tcolumn ieac_t")
    end = text.index("\tpartition")
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    result = validate(pbip)
    assert any(
        i.code == "column-missing" and i.where == "FactSchedule.ieac_t" for i in result.issues
    )


def test_a_dax_reference_to_a_missing_column_fails(pbip):
    edit(table_path(pbip, "FactEVM"), "SUM(FactEVM[ev])", "SUM(FactEVM[earned])")
    result = validate(pbip)
    assert any(i.code == "dax-reference" and i.where == "EV" for i in result.issues)


def test_a_dax_reference_to_a_missing_measure_fails(pbip):
    edit(table_path(pbip, "FactEVM"), "[Cum EV] - [Cum AC]", "[Cum EV] - [Cum Cost]")
    assert any(i.code == "dax-reference" for i in validate(pbip).issues)


def test_csv_header_and_type_mutations_fail(pbip):
    path = pbip / "data" / "DimProject.csv"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("project_name", "name", 1), encoding="utf-8")
    assert "csv-header" in codes(validate(pbip))
    path.write_text(text.replace(",6200000", ",lots", 1), encoding="utf-8")
    assert "csv-type" in codes(validate(pbip))


def test_duplicate_dimension_key_fails_the_relationship_check(pbip):
    path = pbip / "data" / "DimProject.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[2] = lines[1]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert any("not unique" in i.message for i in validate(pbip).issues)


def test_orphan_fact_key_fails_the_relationship_check(pbip):
    path = pbip / "data" / "FactSchedule.csv"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(",P01,", ",P99,", 1), encoding="utf-8")
    assert any(i.code == "relationship" and "no match" in i.message for i in validate(pbip).issues)


def test_relationship_to_a_missing_column_fails(pbip):
    path = pbip / MODEL / "relationships.tmdl"
    edit(path, "toColumn: DimDate.date", "toColumn: DimDate.day")
    assert any(i.code == "relationship" for i in validate(pbip).issues)


def test_cumulative_measure_must_clear_the_date_filter(pbip):
    edit(
        table_path(pbip, "FactEVM"),
        "REMOVEFILTERS(DimDate),\n\t\t\t\t",
        "",
    )
    result = validate(pbip)
    assert any(i.code == "cumulative-measure" and i.where == "Cum PV" for i in result.issues)


def test_derived_measure_using_a_schedule_measure_must_be_registered_as_one(pbip):
    edit(table_path(pbip, "FactEVM"), "[Cum EV] - [Cum AC]", "[Cum EV] - [ES]")
    assert any(i.code == "schedule-derived" and i.where == "CV" for i in validate(pbip).issues)


def test_report_binding_to_a_missing_field_fails(pbip):
    path = pbip / "ProjectEarnedValue.Report/definition/pages/scurves/visuals/scurve/visual.json"
    doc = path.read_text(encoding="utf-8").replace('"Cum EV"', '"Cum Earned"', 1)
    path.write_text(doc, encoding="utf-8")
    assert any(i.code == "binding" for i in validate(pbip).issues)


def test_schedule_measure_in_a_card_is_flagged_as_always_blank(pbip):
    path = (
        pbip / "ProjectEarnedValue.Report/definition/pages/programme/visuals/card_cpi/visual.json"
    )
    doc = json.loads(path.read_text(encoding="utf-8"))
    field = doc["visual"]["query"]["queryState"]["Values"]["projections"][0]
    field["field"]["Measure"]["Property"] = "SPI(t)"
    field["field"]["Measure"]["Expression"]["SourceRef"]["Entity"] = "FactSchedule"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "binding-scope" in codes(validate(pbip))


def test_missing_page_file_fails(pbip):
    (pbip / "ProjectEarnedValue.Report/definition/pages/backtest/page.json").unlink()
    assert "report-page" in codes(validate(pbip))


def test_missing_project_file_fails(tmp_path):
    assert codes(validate(tmp_path)) == {"pbip-missing"}


def test_tmdl_reader_handles_quoted_names_and_multiline_measures():
    text = (
        "table T\n\tlineageTag: x\n\n\tmeasure 'A (b)' =\n"
        "\t\t\tIF(\n\t\t\t\t[X],\n\t\t\t\t1\n\t\t\t)\n"
        "\t\tformatString: 0\n\n\tcolumn c\n\t\tdataType: string\n\t\tsourceColumn: c\n"
    )
    table = parse_table(text)
    assert [m.name for m in table.measures] == ["A (b)"]
    assert table.measures[0].expression.replace("\n", "") == "IF([X],1)"
    assert [(c.name, c.data_type) for c in table.columns] == [("c", "string")]
    rels = parse_relationships("relationship r1\n\tfromColumn: A.x\n\ttoColumn: B.y\n")
    assert (rels[0].from_table, rels[0].from_column, rels[0].to_table, rels[0].to_column) == (
        "A",
        "x",
        "B",
        "y",
    )
