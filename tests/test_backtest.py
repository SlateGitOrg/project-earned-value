from __future__ import annotations

import pandas as pd
import pytest

from project_earned_value.backtest import CHECKPOINTS, run_backtest, summarise
from project_earned_value.generate import Dataset


def tiny_dataset() -> Dataset:
    """One project: PD 4, AD 5, BAC 1000, one account, numbers small enough to check by hand."""
    plan = [100, 300, 400, 200]
    ev = [50, 150, 200, 300, 300]
    ac = [60, 170, 240, 330, 300]
    projects = pd.DataFrame(
        [
            {
                "project_id": "T1",
                "project_name": "Tiny",
                "start_month": pd.Timestamp("2024-01-01").date(),
                "planned_months": 4,
                "actual_months": 5,
                "status": "completed",
                "bac": 1000,
                "last_status": 5,
            }
        ]
    )
    pv = plan + [0]
    monthly = pd.DataFrame(
        {"project_id": "T1", "ca_id": "X", "idx": range(1, 6), "pv": pv, "ev": ev, "ac": ac}
    )
    baseline = pd.DataFrame({"project_id": "T1", "ca_id": "X", "idx": range(1, 5), "pv": plan})
    cas = pd.DataFrame([{"project_id": "T1", "ca_id": "X", "ca_name": "X", "bac": 1000}])
    return Dataset(projects, cas, monthly, baseline, {}, "2024-05")


def test_formulas_against_a_hand_worked_project():
    table = run_backtest(tiny_dataset())
    at25 = table[table.checkpoint == 25].set_index("method")
    # Cumulative EV passes 250 in month 3: EV 400, AC 470, PV 800. ES = 2 (PV_2 = 400).
    cpi, spi, spi_time = 400 / 470, 400 / 800, 2 / 3
    assert at25.loc["EAC_CPI", "forecast"] == pytest.approx(1000 / cpi)
    assert at25.loc["EAC_comp", "forecast"] == pytest.approx(470 + 600 / (cpi * spi))
    assert at25.loc["EAC_ES", "forecast"] == pytest.approx(470 + 600 / (cpi * spi_time))
    assert at25.loc["PD/SPI", "forecast"] == pytest.approx(4 / spi)
    assert at25.loc["PD/SPI(t)", "forecast"] == pytest.approx(6.0)
    assert (at25.loc[["EAC_CPI", "EAC_comp", "EAC_ES"], "actual"] == 1100).all()
    assert (at25.loc[["PD/SPI", "PD/SPI(t)"], "actual"] == 5).all()
    assert at25.loc["PD/SPI(t)", "abs_pct_error"] == pytest.approx(20.0)
    assert at25.loc["EAC_CPI", "abs_pct_error"] == pytest.approx(abs(1000 / cpi - 1100) / 11)
    assert at25.status_index.unique().tolist() == [3]


def test_checkpoint_is_the_first_month_that_reaches_it(ds, backtest, status):
    for row in backtest.drop_duplicates(["project_id", "checkpoint"]).itertuples():
        sub = status[status.project_id == row.project_id].set_index("idx")
        pct = sub.ev / sub.bac
        assert pct[row.status_index] >= row.checkpoint / 100
        if row.status_index > 1:
            assert pct[row.status_index - 1] < row.checkpoint / 100


def test_only_completed_projects_are_replayed(ds, backtest):
    assert set(backtest.project_id) == set(
        ds.projects[ds.projects.status == "completed"].project_id
    )
    assert len(backtest) == 9 * len(CHECKPOINTS) * 5


def test_errors_are_absolute_percentages_of_the_actual(backtest):
    recomputed = (backtest.forecast - backtest.actual).abs() / backtest.actual * 100
    assert backtest.abs_pct_error.tolist() == pytest.approx(recomputed.tolist())


def test_time_based_duration_forecast_beats_dollar_spi_on_late_jobs_at_90_percent(backtest):
    late = backtest[
        (backtest.checkpoint == 90)
        & (backtest.kind == "duration")
        & backtest.project_id.isin(["P03", "P05"])
    ]
    by_method = late.groupby("method").abs_pct_error.mean()
    assert by_method["PD/SPI(t)"] < by_method["PD/SPI"] / 2
    dollars = late[late.method == "PD/SPI"]
    assert (dollars.forecast < dollars.actual).all()  # SPI($) forecasts fall short
    assert summarise(backtest, ["P03", "P05"]).query(
        "kind == 'duration' and checkpoint == 90 and lowest"
    ).method.tolist() == ["PD/SPI(t)"]


def test_cost_overrun_job_is_forecast_well_by_cpi_at_half_way(backtest):
    row = backtest[
        (backtest.project_id == "P07")
        & (backtest.checkpoint == 50)
        & (backtest.method == "EAC_CPI")
    ].iloc[0]
    assert row.abs_pct_error < 5.0


def test_composite_and_es_forecasts_exceed_cpi_forecast_when_behind_schedule(backtest, status):
    at = backtest[(backtest.project_id == "P03") & (backtest.checkpoint == 50)]
    idx = int(at.status_index.iloc[0])
    state = status[(status.project_id == "P03") & (status.idx == idx)].iloc[0]
    assert state.ev / state.pv < 1 and state.spi_t < 1
    cost = at[at.kind == "cost"].set_index("method").forecast
    assert cost["EAC_comp"] > cost["EAC_CPI"]
    assert cost["EAC_ES"] > cost["EAC_CPI"]


def test_summary_names_one_lowest_method_per_checkpoint(backtest):
    summary = summarise(backtest)
    assert len(summary) == 4 * (3 + 2)
    best = summary[summary.lowest].groupby(["kind", "checkpoint"]).size()
    assert (best == 1).all() and len(best) == 8
    cell = summary[(summary.kind == "cost") & (summary.checkpoint == 90)]
    assert cell.loc[cell.mape.idxmin(), "lowest"]


def test_backtest_is_reproducible(ds, backtest):
    pd.testing.assert_frame_equal(run_backtest(ds), backtest)


def test_a_completed_project_that_never_reaches_a_checkpoint_is_named():
    ds = tiny_dataset()
    ds.projects.loc[:, "bac"] = 10_000  # peak EV is 300, so 3 percent complete
    with pytest.raises(ValueError, match="T1 never reaches the 25% checkpoint"):
        run_backtest(ds)
