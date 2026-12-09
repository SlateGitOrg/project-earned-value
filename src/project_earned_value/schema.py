"""Table layouts shared by the exporter, the validator and the TMDL model.

Each column is (name, kind) with kind one of string, int, float, date. The Power BI semantic model
declares the same columns; `validate-pbi` checks the two agree.
"""

from __future__ import annotations

TABLES: dict[str, list[tuple[str, str]]] = {
    "DimProject": [
        ("project_id", "string"),
        ("project_name", "string"),
        ("start_month", "date"),
        ("planned_duration", "int"),
        ("actual_duration", "int"),
        ("status", "string"),
        ("bac", "int"),
    ],
    "DimControlAccount": [
        ("ca_key", "string"),
        ("project_id", "string"),
        ("ca_id", "string"),
        ("ca_name", "string"),
        ("bac", "int"),
    ],
    "DimPeriod": [
        ("period_key", "string"),
        ("project_id", "string"),
        ("index", "int"),
        ("calendar_month", "date"),
    ],
    "DimDate": [
        ("date", "date"),
        ("year", "int"),
        ("month_number", "int"),
        ("month_label", "string"),
    ],
    "FactEVM": [
        ("ca_key", "string"),
        ("period_key", "string"),
        ("month", "date"),
        ("pv", "int"),
        ("ev", "int"),
        ("ac", "int"),
    ],
    "FactSchedule": [
        ("period_key", "string"),
        ("project_id", "string"),
        ("idx", "int"),
        ("es", "float"),
        ("spi_t", "float"),
        ("ieac_t", "float"),
    ],
    "FactBacktest": [
        ("backtest_key", "string"),
        ("project_id", "string"),
        ("checkpoint", "int"),
        ("status_index", "int"),
        ("kind", "string"),
        ("method", "string"),
        ("forecast", "float"),
        ("actual", "float"),
        ("abs_pct_error", "float"),
    ],
}

# TMDL data types per column kind.
TMDL_TYPES = {"string": "string", "int": "int64", "float": "double", "date": "dateTime"}
