from __future__ import annotations

import pandas as pd
import pytest

from project_earned_value.calendar import months_between


def level(evm, name):
    return evm[evm.level == name]


def test_levels_and_row_counts(ds, evm):
    assert len(level(evm, "control_account")) == len(ds.monthly)
    assert len(level(evm, "project")) == len(ds.monthly) // 5
    assert level(evm, "programme").month.nunique() == 41


def test_control_accounts_sum_to_projects_every_month(evm):
    ca = (
        level(evm, "control_account")
        .groupby(["project_id", "idx"])[["pv", "ev", "ac", "bac"]]
        .sum()
    )
    pr = level(evm, "project").set_index(["project_id", "idx"])[["pv", "ev", "ac", "bac"]]
    pd.testing.assert_frame_equal(ca.sort_index(), pr.sort_index(), check_dtype=False)


def test_status_values_are_cumulative(ds, evm):
    p3 = level(evm, "project")
    p3 = p3[p3.project_id == "P03"].sort_values("idx")
    monthly = ds.monthly[ds.monthly.project_id == "P03"].groupby("idx")[["pv", "ev", "ac"]].sum()
    assert p3.ev.tolist() == monthly.ev.cumsum().tolist()
    assert p3.iloc[-1].ev == 14_500_000
    assert p3.iloc[-1].pct_complete == 1.0


def test_index_formulas(evm):
    proj = level(evm, "project")
    assert (proj.cv == proj.ev - proj.ac).all()
    assert (proj.sv == proj.ev - proj.pv).all()
    assert proj.cpi.tolist() == pytest.approx((proj.ev / proj.ac).tolist())
    assert proj.spi.tolist() == pytest.approx((proj.ev / proj.pv).tolist())


def test_programme_matches_an_independent_pandas_rollup(ds, evm):
    proj = level(evm, "project")
    starts = ds.projects.set_index("project_id").start_month
    last = proj.groupby("project_id").idx.max()
    prog = level(evm, "programme").set_index("month")
    for month, row in prog.iterrows():
        total = {"pv": 0, "ev": 0, "ac": 0, "bac": 0}
        for pid, start in starts.items():
            idx = months_between(start, month) + 1
            if idx < 1:
                continue
            at = proj[(proj.project_id == pid) & (proj.idx == min(idx, last[pid]))].iloc[0]
            for key in total:
                total[key] += at[key]
        assert (row.pv, row.ev, row.ac, row.bac) == (
            total["pv"],
            total["ev"],
            total["ac"],
            total["bac"],
        ), month


def test_programme_cpi_is_a_ratio_of_sums_not_a_mean_of_ratios(evm):
    proj = level(evm, "project")
    final = proj.sort_values("idx").groupby("project_id").tail(1)
    prog = level(evm, "programme").sort_values("month").iloc[-1]
    assert prog.cpi == pytest.approx(final.ev.sum() / final.ac.sum())
    assert abs(prog.cpi - final.cpi.mean()) > 0.003


def test_programme_only_counts_projects_that_have_started(evm):
    first = level(evm, "programme").sort_values("month").iloc[0]
    assert first.month.isoformat() == "2022-02-01"
    assert first.bac == 6_200_000  # P01 alone


def test_finished_projects_stay_at_their_final_values(evm):
    prog = level(evm, "programme").set_index("month")
    # P01 finishes in 2023-02; the rise in programme EV after that comes from other projects.
    proj = level(evm, "project")
    p01 = proj[proj.project_id == "P01"].sort_values("idx").iloc[-1]
    assert p01.ev == 6_200_000 and p01.pct_complete == 1.0
    p01_months = proj[proj.project_id == "P01"].month
    assert p01_months.max().isoformat() == "2023-02-01"
    assert prog.loc[pd.Timestamp("2025-06-01").date(), "ev"] > 6_200_000
