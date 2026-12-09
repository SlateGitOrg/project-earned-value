"""Replay status dates on completed projects and score the forecast formulas on outcomes.

At the first month a project reaches 25, 50, 75 and 90 percent complete (EV / BAC), each method
forecasts the final cost or the total duration from what was known then. The forecast is compared
with what actually happened.

Cost:      EAC_CPI  = BAC / CPI
           EAC_comp = AC + (BAC - EV) / (CPI x SPI)
           EAC_ES   = AC + (BAC - EV) / (CPI x SPI(t))
Duration:  PD / SPI    and    PD / SPI(t)
"""

from __future__ import annotations

import pandas as pd

from project_earned_value.generate import Dataset
from project_earned_value.schedule import schedule_table

CHECKPOINTS = (25, 50, 75, 90)
COST_METHODS = ("EAC_CPI", "EAC_comp", "EAC_ES")
DURATION_METHODS = ("PD/SPI", "PD/SPI(t)")


def project_status(ds: Dataset) -> pd.DataFrame:
    """Cumulative project status with earned schedule, one row per project-month."""
    monthly = ds.monthly
    proj = monthly.groupby(["project_id", "idx"], as_index=False)[["pv", "ev", "ac"]].sum()
    for col in ("pv", "ev", "ac"):
        proj[col] = proj.groupby("project_id")[col].cumsum()
    proj = proj.merge(ds.projects[["project_id", "bac", "planned_months", "last_status"]])
    sched = schedule_table(monthly, ds.baseline, ds.projects)
    return proj.merge(sched, on=["project_id", "idx"], how="inner")


def run_backtest(ds: Dataset) -> pd.DataFrame:
    """Long table: one row per completed project x checkpoint x method."""
    status = project_status(ds)
    rows = []
    done = ds.projects[ds.projects.status == "completed"].sort_values("project_id")
    for proj in done.itertuples():
        sub = status[status.project_id == proj.project_id].sort_values("idx")
        final = sub[sub.idx == int(proj.actual_months)].iloc[0]
        actual_cost = float(final.ac)
        actual_duration = float(proj.actual_months)
        for checkpoint in CHECKPOINTS:
            reached = sub[sub.ev / sub.bac >= checkpoint / 100]
            if reached.empty:
                raise ValueError(
                    f"{proj.project_id} never reaches the {checkpoint}% checkpoint "
                    f"(peak {float((sub.ev / sub.bac).max()):.1%} complete)"
                )
            row = reached.iloc[0]
            cpi = row.ev / row.ac
            spi = row.ev / row.pv
            remaining = row.bac - row.ev
            cost = {
                "EAC_CPI": row.bac / cpi,
                "EAC_comp": row.ac + remaining / (cpi * spi),
                "EAC_ES": row.ac + remaining / (cpi * row.spi_t),
            }
            duration = {
                "PD/SPI": proj.planned_months / spi,
                "PD/SPI(t)": proj.planned_months / row.spi_t,
            }
            for kind, forecasts, actual in (
                ("cost", cost, actual_cost),
                ("duration", duration, actual_duration),
            ):
                for method, value in forecasts.items():
                    rows.append(
                        {
                            "project_id": proj.project_id,
                            "checkpoint": checkpoint,
                            "status_index": int(row.idx),
                            "kind": kind,
                            "method": method,
                            "forecast": float(value),
                            "actual": actual,
                            "abs_pct_error": abs(float(value) - actual) / actual * 100.0,
                        }
                    )
    return pd.DataFrame(rows)


def summarise(table: pd.DataFrame, projects: list[str] | None = None) -> pd.DataFrame:
    """Mean absolute % error by kind, checkpoint and method; `lowest` marks the best per cell."""
    data = table if projects is None else table[table.project_id.isin(projects)]
    out = (
        data.groupby(["kind", "checkpoint", "method"], as_index=False)["abs_pct_error"]
        .mean()
        .rename(columns={"abs_pct_error": "mape"})
    )
    best = out.groupby(["kind", "checkpoint"])["mape"].transform("min")
    out["lowest"] = out["mape"] == best
    return out.sort_values(["kind", "checkpoint", "method"]).reset_index(drop=True)
