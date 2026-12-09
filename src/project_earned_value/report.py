"""Plain-text tables and the cut-off status table used by the CLI and the README."""

from __future__ import annotations

import pandas as pd

from project_earned_value.backtest import project_status
from project_earned_value.calendar import add_months
from project_earned_value.evm import evm_table
from project_earned_value.generate import Dataset
from project_earned_value.schedule import forecast_finish_index


def format_table(headers: list[str], rows: list[list[str]], left: int = 1) -> str:
    """Fixed-width text table; the first `left` columns are left-aligned, the rest right-aligned."""
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows, strict=True)]

    def line(cells: list[str]) -> str:
        parts = [
            str(c).ljust(w) if i < left else str(c).rjust(w)
            for i, (c, w) in enumerate(zip(cells, widths, strict=True))
        ]
        return "  ".join(parts).rstrip()

    rule = "  ".join("-" * w for w in widths)
    return "\n".join([line(headers), rule, *(line(r) for r in rows)])


def cutoff_table(ds: Dataset) -> pd.DataFrame:
    """One row per project at its last status month, plus a programme row at the cut-off."""
    status = project_status(ds)
    evm = evm_table(ds)
    rows = []
    for proj in ds.projects.sort_values("project_id").itertuples():
        row = status[(status.project_id == proj.project_id) & (status.idx == proj.last_status)]
        row = row.iloc[0]
        if proj.status == "completed":
            finish = add_months(proj.start_month, int(proj.actual_months) - 1)
            label = f"{finish:%Y-%m} (actual)"
        else:
            finish = add_months(
                proj.start_month, forecast_finish_index(int(proj.planned_months), row.spi_t) - 1
            )
            label = f"{finish:%Y-%m}"
        rows.append(
            {
                "project": proj.project_id,
                "status": proj.status,
                "pct_complete": row.ev / row.bac,
                "cpi": row.ev / row.ac,
                "spi": row.ev / row.pv,
                "spi_t": row.spi_t,
                "finish": label,
            }
        )
    prog = evm[evm.level == "programme"].sort_values("month").iloc[-1]
    rows.append(
        {
            "project": "PROGRAMME",
            "status": "",
            "pct_complete": prog.pct_complete,
            "cpi": prog.cpi,
            "spi": prog.spi,
            "spi_t": float("nan"),
            "finish": "",
        }
    )
    return pd.DataFrame(rows)


def render_cutoff(table: pd.DataFrame) -> str:
    def num(x: float, digits: int = 3) -> str:
        return "-" if pd.isna(x) else f"{x:.{digits}f}"

    rows = [
        [
            r.project,
            r.status,
            f"{r.pct_complete * 100:.1f}%",
            num(r.cpi),
            num(r.spi),
            num(r.spi_t),
            r.finish,
        ]
        for r in table.itertuples()
    ]
    headers = ["project", "status", "% complete", "CPI", "SPI", "SPI(t)", "finish"]
    return format_table(headers, rows, left=2)
