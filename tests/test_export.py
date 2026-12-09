from __future__ import annotations

import pandas as pd

from project_earned_value.calendar import add_months
from project_earned_value.export import build_tables, write_export
from project_earned_value.schema import TABLES
from tests.conftest import ROOT


def test_committed_csvs_equal_a_fresh_export(ds, tmp_path):
    write_export(ds, tmp_path)
    committed = sorted(p.name for p in (ROOT / "powerbi" / "data").glob("*.csv"))
    assert committed == sorted(f"{name}.csv" for name in TABLES)
    for name in committed:
        assert (tmp_path / name).read_bytes() == (ROOT / "powerbi" / "data" / name).read_bytes()


def test_columns_follow_the_schema(ds):
    tables = build_tables(ds)
    for name, cols in TABLES.items():
        assert list(tables[name].columns) == [c for c, _ in cols]


def test_keys_are_unique_where_the_model_needs_them(ds):
    tables = build_tables(ds)
    for name, key in [
        ("DimProject", "project_id"),
        ("DimControlAccount", "ca_key"),
        ("DimPeriod", "period_key"),
        ("DimDate", "date"),
        ("FactBacktest", "backtest_key"),
        ("FactSchedule", "period_key"),
    ]:
        assert tables[name][key].is_unique, name


def test_counts(ds):
    tables = build_tables(ds)
    assert len(tables["DimProject"]) == 14
    assert len(tables["DimControlAccount"]) == 70
    assert len(tables["FactEVM"]) == len(ds.monthly)
    assert len(tables["FactBacktest"]) == 9 * 4 * 5


def test_fact_totals_match_the_generated_data(ds):
    evm = build_tables(ds)["FactEVM"]
    assert evm.pv.sum() == ds.monthly.pv.sum()
    assert evm.ev.sum() == ds.monthly.ev.sum()
    assert evm.ac.sum() == ds.monthly.ac.sum()
    assert set(evm.period_key) <= set(build_tables(ds)["DimPeriod"].period_key)


def test_period_dimension_maps_project_months_to_calendar_months(ds):
    period = build_tables(ds)["DimPeriod"].set_index("period_key")
    start = ds.projects.set_index("project_id").start_month
    assert period.loc["P03-05", "calendar_month"] == add_months(start["P03"], 4)
    assert period.loc["P03-05", "calendar_month"].isoformat() == "2023-01-01"
    assert period.loc["P03-05", "index"] == 5


def test_schedule_fact_carries_earned_schedule(ds, status):
    fact = build_tables(ds)["FactSchedule"].set_index("period_key")
    row = status[(status.project_id == "P05") & (status.idx == 9)].iloc[0]
    assert fact.loc["P05-09", "es"] == round(row.es, 6)
    assert fact.loc["P05-09", "spi_t"] == round(row.spi_t, 6)
    assert fact.loc["P03-20", "spi_t"] == 0.8


def test_date_dimension_is_contiguous_months(ds):
    dates = pd.to_datetime(build_tables(ds)["DimDate"].date)
    steps = dates.diff().dropna().dt.days
    assert steps.between(28, 31).all()
    assert dates.iloc[0].strftime("%Y-%m") == "2022-02"
    assert dates.iloc[-1].strftime("%Y-%m") == "2025-06"


def test_exported_months_stop_at_the_status_month(ds):
    evm = build_tables(ds)["FactEVM"]
    last = ds.projects.set_index("project_id").last_status
    got = evm.period_key.str[-2:].astype(int).groupby(evm.period_key.str[:3]).max()
    assert (got == last.loc[got.index]).all()


def test_cumulative_ratio_over_exported_rows_equals_the_python_spi(ds, status):
    """The Programme projects table sums every exported period, with no period filter."""
    evm = build_tables(ds)["FactEVM"]
    sums = evm.groupby(evm.period_key.str[:3])[["ev", "pv"]].sum()
    got = (sums.ev / sums.pv).round(3)
    last = status[status.idx == status.last_status].set_index("project_id")
    want = (last.ev / last.pv).round(3)
    assert (got == want.loc[got.index]).all()
    assert got["P08"] == 1.045
