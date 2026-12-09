"""Build the star schema the Power BI model reads, and write it as CSV."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from project_earned_value.backtest import run_backtest
from project_earned_value.calendar import add_months
from project_earned_value.generate import Dataset
from project_earned_value.schedule import schedule_table
from project_earned_value.schema import TABLES

FLOAT_DIGITS = 6


def _period_key(project_id: pd.Series, idx: pd.Series) -> pd.Series:
    return project_id + "-" + idx.astype(int).map("{:02d}".format)


def build_tables(ds: Dataset) -> dict[str, pd.DataFrame]:
    projects = ds.projects.sort_values("project_id").reset_index(drop=True)
    monthly = ds.monthly.sort_values(["project_id", "ca_id", "idx"]).reset_index(drop=True)

    dim_project = pd.DataFrame(
        {
            "project_id": projects.project_id,
            "project_name": projects.project_name,
            "start_month": projects.start_month,
            "planned_duration": projects.planned_months,
            "actual_duration": projects.actual_months,
            "status": projects.status,
            "bac": projects.bac,
        }
    )
    cas = ds.control_accounts.sort_values(["project_id", "ca_id"]).reset_index(drop=True)
    dim_ca = pd.DataFrame(
        {
            "ca_key": cas.project_id + "-" + cas.ca_id,
            "project_id": cas.project_id,
            "ca_id": cas.ca_id,
            "ca_name": cas.ca_name,
            "bac": cas.bac,
        }
    )
    periods = monthly[["project_id", "idx", "month"]].drop_duplicates()
    periods = periods.sort_values(["project_id", "idx"]).reset_index(drop=True)
    dim_period = pd.DataFrame(
        {
            "period_key": _period_key(periods.project_id, periods.idx),
            "project_id": periods.project_id,
            "index": periods.idx,
            "calendar_month": periods.month,
        }
    )
    first, last = min(monthly.month), max(monthly.month)
    span = (last.year - first.year) * 12 + last.month - first.month
    dates: list[date] = [add_months(first, k) for k in range(span + 1)]
    dim_date = pd.DataFrame(
        {
            "date": dates,
            "year": [d.year for d in dates],
            "month_number": [d.month for d in dates],
            "month_label": [f"{d.year:04d}-{d.month:02d}" for d in dates],
        }
    )
    fact_evm = pd.DataFrame(
        {
            "ca_key": monthly.project_id + "-" + monthly.ca_id,
            "period_key": _period_key(monthly.project_id, monthly.idx),
            "month": monthly.month,
            "pv": monthly.pv,
            "ev": monthly.ev,
            "ac": monthly.ac,
        }
    )
    sched = schedule_table(ds.monthly, ds.baseline, ds.projects)
    fact_schedule = pd.DataFrame(
        {
            "period_key": _period_key(sched.project_id, sched.idx),
            "project_id": sched.project_id,
            "idx": sched.idx,
            "es": sched.es.round(FLOAT_DIGITS),
            "spi_t": sched.spi_t.round(FLOAT_DIGITS),
            "ieac_t": sched.ieac_t.round(FLOAT_DIGITS),
        }
    )
    bt = run_backtest(ds).sort_values(["project_id", "checkpoint", "kind", "method"])
    fact_backtest = pd.DataFrame(
        {
            "backtest_key": bt.project_id
            + "-"
            + bt.checkpoint.astype(str)
            + "-"
            + bt.method.str.replace("/", "_", regex=False),
            "project_id": bt.project_id,
            "checkpoint": bt.checkpoint,
            "status_index": bt.status_index,
            "kind": bt.kind,
            "method": bt.method,
            "forecast": bt.forecast.round(FLOAT_DIGITS),
            "actual": bt.actual,
            "abs_pct_error": bt.abs_pct_error.round(FLOAT_DIGITS),
        }
    )
    tables = {
        "DimProject": dim_project,
        "DimControlAccount": dim_ca,
        "DimPeriod": dim_period,
        "DimDate": dim_date,
        "FactEVM": fact_evm,
        "FactSchedule": fact_schedule,
        "FactBacktest": fact_backtest,
    }
    return {
        name: frame[[col for col, _ in TABLES[name]]].reset_index(drop=True)
        for name, frame in tables.items()
    }


def write_export(ds: Dataset, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, frame in build_tables(ds).items():
        target = out / f"{name}.csv"
        frame = frame.copy()
        for col, kind in TABLES[name]:
            if kind == "int":
                frame[col] = frame[col].astype("Int64")
        frame.to_csv(target, index=False, lineterminator="\n")
        written.append(target)
    return written
