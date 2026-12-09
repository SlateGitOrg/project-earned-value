from __future__ import annotations

import numpy as np
import pytest

from project_earned_value.calendar import add_months, months_between, parse_month
from project_earned_value.schedule import (
    cumulative_pv_curve,
    earned_schedule,
    forecast_finish_index,
    ieac_t,
    spi_t,
)

CURVE = np.array([0, 10, 30, 60, 100, 140, 170, 190, 200], dtype=float)


def brute_force(curve: np.ndarray, ev: float) -> float:
    planned = len(curve) - 1
    if ev >= curve[planned]:
        return float(planned)
    for k in range(planned):
        if curve[k] <= ev < curve[k + 1]:
            return k + (ev - curve[k]) / (curve[k + 1] - curve[k])
    raise AssertionError("unreachable")


def test_worked_example():
    es = earned_schedule(CURVE, 85)[0]
    assert es == pytest.approx(3.625)
    assert spi_t(es, 5) == pytest.approx(0.725)
    assert 85 / CURVE[5] == pytest.approx(0.6071, abs=1e-4)
    assert ieac_t(8, spi_t(es, 5)) == pytest.approx(11.03, abs=0.005)
    assert np.searchsorted(CURVE, 85, side="right") - 1 == 3  # C = 3


def test_boundaries_and_cap():
    es = earned_schedule(CURVE, np.array([0, 60, 199, 200, 250]))
    assert es[0] == 0.0
    assert es[1] == 3.0
    assert es[2] == pytest.approx(7 + 9 / 10)
    assert es[3] == 8.0
    assert es[4] == 8.0  # EV above BAC cannot push ES past PD


def test_flat_stretch_in_the_curve():
    flat = np.array([0, 10, 10, 20], dtype=float)
    assert earned_schedule(flat, 10)[0] == 2.0
    assert earned_schedule(flat, 15)[0] == pytest.approx(2.5)


def test_rejects_bad_curves():
    with pytest.raises(ValueError):
        earned_schedule(np.array([0, 10, 5]), 1)
    with pytest.raises(ValueError):
        earned_schedule(np.array([5, 10]), 1)


def test_cumulative_curve_requires_full_plan():
    assert cumulative_pv_curve(np.array([10, 20, 30]), 3).tolist() == [0, 10, 30, 60]
    with pytest.raises(ValueError):
        cumulative_pv_curve(np.array([10, 20]), 3)


def test_forecast_finish_rounds_up():
    assert forecast_finish_index(16, 0.8) == 20
    assert forecast_finish_index(16, 0.79) == 21
    assert forecast_finish_index(10, 1.0) == 10


def test_month_arithmetic():
    assert add_months(parse_month("2022-11"), 3).isoformat() == "2023-02-01"
    assert months_between(parse_month("2024-10"), parse_month("2025-06")) == 8


def test_matches_brute_force_for_every_project_month(ds, status):
    plan = ds.baseline.groupby(["project_id", "idx"])["pv"].sum()
    checked = 0
    for proj in ds.projects.itertuples():
        pv = plan.loc[proj.project_id].sort_index().to_numpy()
        curve = np.concatenate([[0.0], np.cumsum(pv)])
        for row in status[status.project_id == proj.project_id].itertuples():
            assert row.es == pytest.approx(brute_force(curve, row.ev), abs=1e-9)
            checked += 1
    assert checked == len(status) > 150


def test_matches_numpy_interp_of_the_inverse_curve(ds, status):
    plan = ds.baseline.groupby(["project_id", "idx"])["pv"].sum()
    for proj in ds.projects.itertuples():
        curve = np.concatenate([[0.0], np.cumsum(plan.loc[proj.project_id].sort_index())])
        assert np.all(np.diff(curve) > 0)  # strictly increasing, so the inverse is a function
        sub = status[status.project_id == proj.project_id]
        expected = np.interp(sub.ev, curve, np.arange(len(curve)))
        np.testing.assert_allclose(sub.es.to_numpy(), expected, atol=1e-9)


def test_es_is_bounded_and_never_decreases(ds, status):
    planned = ds.projects.set_index("project_id").planned_months
    for pid, sub in status.groupby("project_id"):
        sub = sub.sort_values("idx")
        assert (sub.es <= planned[pid] + 1e-12).all()
        assert (sub.es.diff().dropna() >= -1e-12).all()


def test_es_is_monotone_in_ev_for_random_curves():
    rng = np.random.default_rng(5)
    for _ in range(50):
        steps = rng.integers(1, 500, size=int(rng.integers(3, 25)))
        curve = np.concatenate([[0.0], np.cumsum(steps)])
        ev = np.sort(rng.uniform(0, curve[-1] * 1.2, size=40))
        es = earned_schedule(curve, ev)
        assert np.all(np.diff(es) >= 0)
        assert es.max() <= len(curve) - 1
        for value, got in zip(ev, es, strict=True):
            assert got == pytest.approx(brute_force(curve, value), abs=1e-9)


def test_completed_projects_end_at_planned_over_actual(ds, status):
    done = ds.projects[ds.projects.status == "completed"]
    assert len(done) == 9
    for proj in done.itertuples():
        final = status[(status.project_id == proj.project_id) & (status.idx == proj.actual_months)]
        final = final.iloc[0]
        assert final.spi_t == pytest.approx(proj.planned_months / proj.actual_months, abs=1e-12)
        assert final.es == proj.planned_months
        if proj.actual_months >= proj.planned_months:
            assert final.ev / final.pv == 1.0  # SPI in dollars is exactly 1


def test_named_projects_at_completion(status):
    def final(pid):
        sub = status[status.project_id == pid]
        return sub.sort_values("idx").iloc[-1]

    assert final("P03").spi_t == pytest.approx(0.800, abs=5e-4)
    assert final("P05").spi_t == pytest.approx(0.824, abs=5e-4)
    assert final("P08").spi_t > 1.0
    assert final("P07").spi_t == pytest.approx(1.0)


def test_transformer_slip_reads_late_in_month_nine_and_at_completion(status):
    sub = status[status.project_id == "P05"].set_index("idx")
    month9 = sub.loc[9]
    assert month9.ev / month9.pv < 0.9
    assert month9.spi_t < 0.9
    last = sub.loc[17]
    assert last.ev / last.pv == 1.0
    assert last.spi_t < 0.85


def test_slow_project_forecasts_a_late_finish(ds, status):
    proj = ds.projects.set_index("project_id").loc["P12"]
    last = status[status.project_id == "P12"].sort_values("idx").iloc[-1]
    assert last.idx == proj.last_status < proj.planned_months
    assert forecast_finish_index(int(proj.planned_months), last.spi_t) >= proj.planned_months + 3
    assert last.spi_t == pytest.approx(0.80, abs=0.03)
