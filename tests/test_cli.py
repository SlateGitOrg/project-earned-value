from __future__ import annotations

from typer.testing import CliRunner

from project_earned_value.cli import app
from tests.conftest import ROOT, clean

runner = CliRunner()
DATA = str(ROOT / "data")


def run(*args: str):
    result = runner.invoke(app, list(args))
    return result, clean(result.output)


def test_generate_writes_the_sample_files(tmp_path):
    result, out = run("generate", "--seed", "11", "--out", str(tmp_path))
    assert result.exit_code == 0
    assert "14 projects (9 completed, 5 in progress)" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "baseline.csv",
        "control_accounts.csv",
        "evm_monthly.csv",
        "projects.csv",
        "truth.json",
    ]


def test_evm_programme_tail():
    result, out = run("evm", "--data", DATA, "--tail", "2")
    assert result.exit_code == 0
    assert "ALL - 2025-05" in out and "ALL - 2025-06" in out
    assert "2025-04" not in out
    assert "0.984" in out  # programme CPI at the cut-off


def test_evm_project_level_and_csv(tmp_path):
    target = tmp_path / "p05.csv"
    result, out = run(
        "evm", "--data", DATA, "--level", "project", "--project", "P05", "--csv", str(target)
    )
    assert result.exit_code == 0
    assert "P05 - 2024-07" in out
    assert target.read_text().splitlines()[0].startswith("level,project_id")


def test_evm_rejects_unknown_level():
    result, _ = run("evm", "--data", DATA, "--level", "region")
    assert result.exit_code != 0


def test_schedule_prints_the_cutoff_table():
    result, out = run("schedule", "--data", DATA)
    assert result.exit_code == 0
    assert "P03 completed 100.0% 0.920 1.000 0.800 2024-04 (actual)" in out
    assert "P12 in_progress 55.3%" in out and "2026-06" in out
    assert out.rstrip().endswith("-")  # programme row has no SPI(t)


def test_schedule_for_one_project_shows_spi_versus_spi_t():
    result, out = run("schedule", "--data", DATA, "--project", "P05")
    assert result.exit_code == 0
    assert "9 48.0% 0.626 5.37 0.596 23.5" in out
    assert "17 100.0% 1.000 14.00 0.824 17.0" in out


def test_schedule_unknown_project_fails():
    result, _ = run("schedule", "--data", DATA, "--project", "P99")
    assert result.exit_code != 0


def test_backtest_summary_marks_the_lowest_error():
    result, out = run("backtest", "--data", DATA)
    assert result.exit_code == 0
    assert "Final cost: mean absolute % error over 9 completed projects" in out
    assert "90% 1.11 0.84* 0.89" in out
    assert "90% 4.02 0.82*" in out


def test_backtest_can_score_only_the_late_projects(tmp_path):
    target = tmp_path / "bt.csv"
    result, out = run("backtest", "--data", DATA, "--projects", "P03,P05", "--csv", str(target))
    assert result.exit_code == 0
    assert "over 2 completed projects" in out
    assert len(target.read_text().splitlines()) == 1 + 9 * 4 * 5


def test_export_then_validate_round_trip(tmp_path, pbip):
    result, out = run("export-pbi", "--data", DATA, "--out", str(tmp_path / "csv"))
    assert result.exit_code == 0 and "wrote 7 tables" in out
    result, out = run("validate-pbi", "--pbip", str(pbip))
    assert result.exit_code == 0
    assert "validate-pbi: OK (7 tables, 41 columns, 7 relationships, 17 measures" in out


def test_validate_exits_non_zero_on_a_broken_project(pbip):
    (pbip / "data" / "DimDate.csv").unlink()
    result, out = run("validate-pbi", "--pbip", str(pbip))
    assert result.exit_code == 1
    assert "[csv-missing] DimDate" in out and "FAILED" in out
