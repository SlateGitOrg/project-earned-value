"""Command line interface: generate, evm, schedule, backtest, export-pbi, validate-pbi."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import typer

from project_earned_value.backtest import project_status, run_backtest, summarise
from project_earned_value.evm import evm_table
from project_earned_value.export import write_export
from project_earned_value.generate import DEFAULT_SEED, generate, read_dataset, write_dataset
from project_earned_value.report import cutoff_table, format_table, render_cutoff
from project_earned_value.validate import validate

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
    help="Earned value and earned schedule for substation projects.",
)

DataOpt = typer.Option(Path("data"), "--data", help="Directory written by `generate`.")


def _num(x, digits: int = 3) -> str:
    return "-" if pd.isna(x) else f"{x:.{digits}f}"


@app.command("generate")
def generate_cmd(
    seed: int = typer.Option(DEFAULT_SEED, help="Random seed."),
    out: Path = typer.Option(Path("data"), "--out", help="Output directory."),
) -> None:
    """Write the synthetic programme: projects, control accounts, monthly EVM and truth.json."""
    ds = generate(seed)
    write_dataset(ds, out)
    done = int((ds.projects.status == "completed").sum())
    typer.echo(
        f"seed {seed}: {len(ds.projects)} projects ({done} completed, "
        f"{len(ds.projects) - done} in progress), {len(ds.monthly)} control-account months "
        f"-> {out}"
    )


@app.command("evm")
def evm_cmd(
    data: Path = DataOpt,
    level: str = typer.Option("programme", help="programme, project or control-account."),
    project: str = typer.Option("", help="Limit to one project id."),
    tail: int = typer.Option(0, help="Show only the last N months (0 shows all)."),
    csv: Path = typer.Option(None, "--csv", help="Also write the table to this CSV."),
) -> None:
    """Cumulative PV, EV, AC, SV, CV, CPI, SPI, BAC and % complete per status month."""
    key = level.replace("-", "_")
    if key not in ("programme", "project", "control_account"):
        raise typer.BadParameter("level must be programme, project or control-account")
    table = evm_table(read_dataset(data))
    table = table[table.level == key]
    if project:
        table = table[table.project_id == project]
    if csv is not None:
        table.to_csv(csv, index=False, lineterminator="\n")
    if tail:
        table = table.groupby(["project_id", "ca_id"], dropna=False).tail(tail)
    headers = ["project", "account", "month", "PV", "EV", "AC", "CPI", "SPI", "% complete"]
    rows = [
        [
            "ALL" if pd.isna(r.project_id) else r.project_id,
            "-" if pd.isna(r.ca_id) else r.ca_id,
            f"{r.month:%Y-%m}",
            f"{r.pv:,}",
            f"{r.ev:,}",
            f"{r.ac:,}",
            _num(r.cpi),
            _num(r.spi),
            f"{r.pct_complete * 100:.1f}%",
        ]
        for r in table.itertuples()
    ]
    typer.echo(format_table(headers, rows, left=3))


@app.command("schedule")
def schedule_cmd(
    data: Path = DataOpt,
    project: str = typer.Option("", help="Month-by-month SPI versus SPI(t) for one project."),
) -> None:
    """Earned schedule: the cut-off table, or one project's months."""
    ds = read_dataset(data)
    if not project:
        typer.echo(render_cutoff(cutoff_table(ds)))
        return
    status = project_status(ds)
    sub = status[status.project_id == project].sort_values("idx")
    if sub.empty:
        raise typer.BadParameter(f"unknown project {project}")
    headers = ["month", "% complete", "SPI", "ES", "SPI(t)", "IEAC(t)"]
    rows = [
        [
            str(r.idx),
            f"{r.ev / r.bac * 100:.1f}%",
            _num(r.ev / r.pv),
            _num(r.es, 2),
            _num(r.spi_t),
            _num(r.ieac_t, 1),
        ]
        for r in sub.itertuples()
    ]
    typer.echo(format_table(headers, rows, left=0))


@app.command("backtest")
def backtest_cmd(
    data: Path = DataOpt,
    projects: str = typer.Option("", help="Comma-separated project ids to score (default all)."),
    csv: Path = typer.Option(None, "--csv", help="Also write every replayed forecast to CSV."),
) -> None:
    """Mean absolute % error of each forecast method at each checkpoint, on completed jobs."""
    ds = read_dataset(data)
    table = run_backtest(ds)
    if csv is not None:
        table.to_csv(csv, index=False, lineterminator="\n")
    chosen = [p.strip() for p in projects.split(",") if p.strip()] or None
    summary = summarise(table, chosen)
    count = len(chosen) if chosen else table.project_id.nunique()
    for kind, label in (("cost", "Final cost"), ("duration", "Total duration")):
        part = summary[summary.kind == kind]
        methods = sorted(part.method.unique())
        rows = []
        for checkpoint, grp in part.groupby("checkpoint"):
            cells = {r.method: f"{r.mape:.2f}{'*' if r.lowest else ''}" for r in grp.itertuples()}
            rows.append([f"{checkpoint}%", *(cells[m] for m in methods)])
        typer.echo(f"{label}: mean absolute % error over {count} completed projects (* = lowest)")
        typer.echo(format_table(["complete", *methods], rows, left=1))
        typer.echo("")


@app.command("export-pbi")
def export_cmd(
    data: Path = DataOpt,
    out: Path = typer.Option(Path("powerbi/data"), "--out", help="CSV folder the model reads."),
) -> None:
    """Write DimProject, DimControlAccount, DimPeriod, DimDate and the three fact tables."""
    paths = write_export(read_dataset(data), out)
    typer.echo(f"wrote {len(paths)} tables to {out}")


@app.command("validate-pbi")
def validate_cmd(
    pbip: Path = typer.Option(
        Path("powerbi"), "--pbip", help="Folder holding ProjectEarnedValue.pbip."
    ),
) -> None:
    """Check references, CSV headers and types, the measure registry, bindings and scope guards."""
    result = validate(pbip)
    for issue in result.issues:
        typer.echo(str(issue))
    summary = ", ".join(f"{v} {k}" for k, v in result.counts.items())
    if result.ok:
        typer.echo(f"validate-pbi: OK ({summary})")
        return
    typer.echo(f"validate-pbi: FAILED, {len(result.issues)} issue(s)")
    raise typer.Exit(code=1)
