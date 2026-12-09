"""Earned schedule. This is the only place ES is computed.

For a project with planned duration PD and cumulative planned value PV_k (k = 0..PD, PV_0 = 0), an
earned value EV at actual time AT gives

    C   = the last whole period with PV_C <= EV, capped at PD
    ES  = C + (EV - PV_C) / (PV_{C+1} - PV_C)         (ES = PD once C = PD)
    SPI(t) = ES / AT        SV(t) = ES - AT        IEAC(t) = PD / SPI(t)

ES is a time on the planned baseline, so it is only defined at project grain and is never summed.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def cumulative_pv_curve(period_pv: np.ndarray, planned_months: int) -> np.ndarray:
    """Cumulative planned value at k = 0..PD from monthly planned values for months 1..PD."""
    monthly = np.asarray(period_pv, dtype=float)[:planned_months]
    if len(monthly) < planned_months:
        raise ValueError("planned value has fewer months than the planned duration")
    return np.concatenate([[0.0], np.cumsum(monthly)])


def earned_schedule(cum_pv: np.ndarray, ev: np.ndarray | float) -> np.ndarray:
    """Earned schedule, in months, for each cumulative EV against a cumulative PV curve.

    `cum_pv` has PD + 1 entries, starting at 0 and non-decreasing.
    """
    curve = np.asarray(cum_pv, dtype=float)
    if curve.ndim != 1 or len(curve) < 2 or curve[0] != 0 or np.any(np.diff(curve) < 0):
        raise ValueError("cum_pv must be a non-decreasing curve starting at 0")
    planned = len(curve) - 1
    values = np.atleast_1d(np.asarray(ev, dtype=float))
    c = np.minimum(np.searchsorted(curve, values, side="right") - 1, planned)
    c = np.maximum(c, 0)
    nxt = np.minimum(c + 1, planned)
    span = curve[nxt] - curve[c]
    safe = np.where(span > 0, span, 1.0)
    frac = np.where(c >= planned, 0.0, (values - curve[c]) / safe)
    return c + frac


def spi_t(es: float, at: int) -> float:
    return es / at


def ieac_t(planned_months: int, spi_time: float) -> float:
    return planned_months / spi_time


def forecast_finish_index(planned_months: int, spi_time: float) -> int:
    """Project-relative month in which the IEAC(t) forecast finishes (rounded up)."""
    return math.ceil(planned_months / spi_time - 1e-9)


def project_schedule(
    period_pv: np.ndarray,
    period_ev: np.ndarray,
    planned_months: int,
    last_status: int,
) -> pd.DataFrame:
    """Earned schedule per status month 1..last_status for one project."""
    cum_pv = cumulative_pv_curve(period_pv, planned_months)
    cum_ev = np.cumsum(np.asarray(period_ev, dtype=float))[:last_status]
    es = earned_schedule(cum_pv, cum_ev)
    at = np.arange(1, last_status + 1)
    spi_time = es / at
    with np.errstate(divide="ignore"):
        ieac = np.where(es > 0, planned_months / np.where(es > 0, spi_time, 1.0), np.nan)
    return pd.DataFrame({"idx": at, "es": es, "spi_t": spi_time, "sv_t": es - at, "ieac_t": ieac})


def schedule_table(
    fact: pd.DataFrame, baseline: pd.DataFrame, projects: pd.DataFrame
) -> pd.DataFrame:
    """Earned schedule for every project-month.

    `fact` is the control-account monthly table (project_id, idx, ev, ...), `baseline` the planned
    value for every planned month, and `projects` carries planned_months and last_status (the
    completion month or the cut-off month).
    """
    frames = []
    earned = fact.groupby(["project_id", "idx"], as_index=False)[["ev"]].sum()
    plan = baseline.groupby(["project_id", "idx"], as_index=False)[["pv"]].sum()
    for row in projects.sort_values("project_id").itertuples():
        pv = plan[plan.project_id == row.project_id].sort_values("idx").pv.to_numpy()
        ev = earned[earned.project_id == row.project_id].sort_values("idx").ev.to_numpy()
        res = project_schedule(pv, ev, int(row.planned_months), int(row.last_status))
        res.insert(0, "project_id", row.project_id)
        frames.append(res)
    return pd.concat(frames, ignore_index=True)
