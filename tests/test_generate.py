from __future__ import annotations

import json

import pandas as pd
import pytest

from project_earned_value.generate import DEFAULT_SEED, generate, read_dataset, write_dataset
from tests.conftest import ROOT


def test_same_seed_gives_identical_data(ds):
    again = generate(DEFAULT_SEED)
    pd.testing.assert_frame_equal(ds.monthly, again.monthly)
    pd.testing.assert_frame_equal(ds.baseline, again.baseline)
    assert ds.truth == again.truth


def test_other_seed_changes_progress_but_not_the_plan():
    other = generate(12)
    base = generate(DEFAULT_SEED)
    assert not other.monthly.ev.equals(base.monthly.ev)
    pd.testing.assert_frame_equal(other.baseline, base.baseline)


def test_programme_shape(ds):
    projects = ds.projects
    assert len(projects) == 14
    assert (projects.status == "completed").sum() == 9
    assert (projects.status == "in_progress").sum() == 5
    assert projects.planned_months.between(10, 20).all()
    assert projects.bac.between(4_000_000, 28_000_000).all()
    assert ds.control_accounts.groupby("project_id").size().eq(5).all()
    assert set(ds.control_accounts.ca_id) == {"ENG", "PRC", "CIV", "ELE", "TNC"}


def test_accounts_add_up_to_project_bac(ds):
    sums = ds.control_accounts.groupby("project_id").bac.sum()
    assert (sums == ds.projects.set_index("project_id").bac).all()


def test_full_plan_reaches_bac_and_matches_monthly_pv(ds):
    plan = ds.baseline.groupby("project_id").pv.sum()
    assert (plan == ds.projects.set_index("project_id").bac).all()
    merged = ds.baseline.merge(ds.monthly, on=["project_id", "ca_id", "idx"], suffixes=("_b", "_m"))
    assert len(merged) > 600
    assert (merged.pv_b == merged.pv_m).all()


def test_procurement_is_front_loaded_and_commissioning_late(ds):
    plan = ds.baseline[ds.baseline.project_id == "P03"]
    half = plan[plan.idx <= 8].groupby("ca_id").pv.sum() / plan.groupby("ca_id").pv.sum()
    assert half["PRC"] > 0.65
    assert half["TNC"] < 0.02
    assert half["PRC"] > half["ELE"] > half["TNC"]


def test_completed_jobs_finish_exactly_once_and_stop(ds):
    for proj in ds.projects[ds.projects.status == "completed"].itertuples():
        sub = ds.monthly[ds.monthly.project_id == proj.project_id]
        cum = sub.groupby("idx").ev.sum().cumsum()
        assert cum[proj.actual_months] == proj.bac
        if proj.actual_months > 1:
            assert cum[proj.actual_months - 1] < proj.bac
        assert sub[sub.idx > proj.actual_months][["ev", "ac"]].to_numpy().sum() == 0


def test_in_progress_jobs_are_unfinished_at_the_cutoff(ds):
    for proj in ds.projects[ds.projects.status == "in_progress"].itertuples():
        sub = ds.monthly[ds.monthly.project_id == proj.project_id]
        assert sub.idx.max() == proj.last_status
        assert sub.ev.sum() < proj.bac
    assert ds.cutoff == "2025-06"


def test_monthly_values_are_non_negative(ds):
    assert (ds.monthly[["pv", "ev", "ac"]] >= 0).all().all()


def test_truth_records_planted_outcomes(ds):
    done = ds.truth["completed"]
    assert (done["P03"]["planned_months"], done["P03"]["actual_months"]) == (16, 20)
    assert (done["P05"]["planned_months"], done["P05"]["actual_months"]) == (14, 17)
    assert done["P08"]["actual_months"] == done["P08"]["planned_months"] - 2
    assert done["P07"]["actual_months"] == done["P07"]["planned_months"]
    for pid, entry in done.items():
        spent = ds.monthly[ds.monthly.project_id == pid].ac.sum()
        assert entry["final_cost"] == spent
    assert ds.truth["in_progress"]["P12"]["planted"] == "slow_running"


def test_planted_cost_performance(ds):
    done = ds.truth["completed"]
    assert done["P03"]["final_cpi"] == pytest.approx(0.92, abs=0.003)
    assert done["P07"]["final_cpi"] == pytest.approx(0.85, abs=0.003)


def test_transformer_slip_freezes_procurement_and_holds_back_installation(ds):
    sub = ds.monthly[ds.monthly.project_id == "P05"]
    by = {ca: g.set_index("idx") for ca, g in sub.groupby("ca_id")}
    assert (by["PRC"].loc[6:9, "ev"] == 0).all()
    assert by["PRC"].loc[5, "ev"] > 0 and by["PRC"].loc[10, "ev"] > 0
    for held in ("ELE", "TNC"):
        assert by[held].loc[1:9, "ev"].sum() == 0
        assert by[held].loc[10, "ev"] > 0
    assert by["ENG"].loc[6:9, "ev"].sum() > 0  # other accounts keep working


def test_late_jobs_overrun_through_time_related_cost(ds):
    # Same project, same earned value: overhead keeps accruing, so cost per EV dollar rises.
    sub = ds.monthly[ds.monthly.project_id == "P03"].groupby("idx")[["ev", "ac"]].sum()
    assert sub.loc[17:20, "ac"].sum() > 0
    early = sub.loc[1:5].ac.sum() / sub.loc[1:5].ev.sum()
    late = sub.loc[16:20].ac.sum() / sub.loc[16:20].ev.sum()
    assert late > early


def test_write_and_read_round_trip(ds, tmp_path):
    write_dataset(ds, tmp_path)
    back = read_dataset(tmp_path)
    pd.testing.assert_frame_equal(back.monthly, ds.monthly)
    pd.testing.assert_frame_equal(back.projects, ds.projects)
    assert back.truth == ds.truth
    assert json.loads((tmp_path / "truth.json").read_text())["seed"] == DEFAULT_SEED


def test_committed_sample_data_matches_a_fresh_run(ds, tmp_path):
    write_dataset(ds, tmp_path)
    for name in (
        "projects.csv",
        "control_accounts.csv",
        "evm_monthly.csv",
        "baseline.csv",
        "truth.json",
    ):
        assert (tmp_path / name).read_bytes() == (ROOT / "data" / name).read_bytes(), name
