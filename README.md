# project-earned-value

[![CI](https://github.com/SlateGitOrg/project-earned-value/actions/workflows/ci.yml/badge.svg)](https://github.com/SlateGitOrg/project-earned-value/actions/workflows/ci.yml)

![project-earned-value](assets/hero.png)

project-earned-value reports earned value for an engineering-procurement-construction contractor's substation projects and adds earned schedule, so a job that finishes months late stops reading SPI 1.0 in its last report. It computes schedule in time (ES, SPI(t), IEAC(t)) at project grain, rolls cost and value up from control accounts to projects to the programme in DuckDB, replays status dates on finished jobs to measure how well each EAC and duration formula predicted the real outcome, and exports a star schema for a Power BI project (PBIP, TMDL, DAX) that a static validator checks. All data is synthetic, produced by a seeded generator.

## The problem

Monthly earned value goes to the operations board in Power BI. Schedule performance is SPI = EV / PV, a ratio of dollars. As a project nears completion PV reaches BAC, and when work finishes EV does too, so SPI drifts to 1.0 whatever happened. A job that finishes four months late shows SPI 1.000 in its final report; the board learns nothing about time. Cost forecasts use EAC = BAC / CPI for every job, and nobody has checked which forecast formula actually predicted the final cost of the jobs that already finished.

This repository does two things about that. Earned schedule (ES) converts earned value back into a time on the planned baseline, so the schedule index is ES / actual time and stays below 1 for a late job to the end. And the forecast formulas are judged on outcomes: for each completed job the backtest forecasts from the 25, 50, 75 and 90 percent points and compares with what happened.

## How it works

```mermaid
flowchart TD
    G["generate --seed 11<br/>14 projects x 5 control accounts<br/>PV, EV, AC by month + truth.json"]
    E["evm (DuckDB SQL)<br/>control account, project, programme<br/>sums of PV, EV, AC only"]
    S["schedule (numpy)<br/>ES, SPI(t), IEAC(t)<br/>per project-month, never summed"]
    B["backtest<br/>replay 25/50/75/90% on 9 finished jobs<br/>MAPE by method and checkpoint"]
    X["export-pbi<br/>DimProject, DimControlAccount, DimPeriod, DimDate<br/>FactEVM, FactSchedule, FactBacktest"]
    P["powerbi/ProjectEarnedValue.pbip<br/>TMDL model, DAX measures, 4 report pages"]
    V["validate-pbi<br/>references, CSV types, measure registry,<br/>bindings, ISINSCOPE lint"]
    G --> E
    G --> S
    E --> B
    S --> B
    E --> X
    S --> X
    B --> X
    X --> P
    P --> V
    X --> V
```

* `src/project_earned_value/generate.py` builds the programme. Planned value per control account is a beta CDF scaled to the account's budget (procurement front-loaded, commissioning late). Progress follows the same curve on a warped clock, so a job planned for 16 months that takes 20 earns its value at 0.8 of plan pace and completes exactly in month 20. Cost is EV times a productivity factor plus site overhead for every month on site, which makes late jobs overrun through time-related cost.
* `evm.py` holds the DuckDB SQL. `schedule.py` is the only place earned schedule is computed; `docs/earned-schedule.md` derives it on the worked example used in the tests.
* `backtest.py` scores EAC_CPI = BAC / CPI, EAC_comp = AC + (BAC - EV) / (CPI x SPI), EAC_ES = AC + (BAC - EV) / (CPI x SPI(t)), and the durations PD / SPI and PD / SPI(t).
* `validate.py` and `tmdl.py` read the PBIP files back and check them against the CSVs and the measure registry in `metrics.py`.

Planted behaviours the analysis has to recover: P03 finishes 4 months late (planned 16, actual 20) with CPI 0.92; P05 has a transformer delivery slip that freezes procurement EV in months 6-9, holds back electrical installation and commissioning until delivery, and finishes 3 months late; P07 finishes on time at CPI 0.85 (a pure cost overrun); P08 finishes 2 months early; P12 is still running at SPI(t) near 0.80.

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

project-earned-value generate --seed 11 --out data      # synthetic programme, 14 projects
project-earned-value evm --tail 3                       # programme status, last three months
project-earned-value schedule                           # cut-off table: CPI, SPI, SPI(t), forecast finish
project-earned-value schedule --project P05             # SPI versus SPI(t), month by month
project-earned-value backtest                           # forecast error by method and checkpoint
project-earned-value export-pbi --out powerbi/data      # CSVs for the Power BI model
project-earned-value validate-pbi                       # static checks on powerbi/
pytest
```

`data/` and `powerbi/data/` are committed and a test checks that a fresh run reproduces them byte for byte.

To open the report, open `powerbi/ProjectEarnedValue.pbip` in Power BI Desktop (PBIP and TMDL preview features enabled) and set the `DataFolder` parameter (it ships as the placeholder `C:\path\to\project-earned-value\powerbi\data`, so the first open fails to load data until you replace it) to the absolute path of `powerbi/data`. The report has four pages: Programme, S-curves, Schedule truth and Forecast backtest. Power BI is not run in CI, so the model has not been opened in Desktop by the test suite; `validate-pbi` is the stand-in described below.

## Example output

Programme at the June 2025 cut-off (`project-earned-value schedule`). Completed projects show their last month; SPI is the dollar index and finish is the actual month for completed jobs and the IEAC(t) forecast for the rest.

```text
project    status       % complete    CPI    SPI  SPI(t)            finish
---------  -----------  ----------  -----  -----  ------  ----------------
P01        completed        100.0%  1.030  1.000   0.923  2023-02 (actual)
P02        completed        100.0%  0.990  1.000   1.000  2023-02 (actual)
P03        completed        100.0%  0.920  1.000   0.800  2024-04 (actual)
P04        completed        100.0%  1.010  1.000   0.947  2024-07 (actual)
P05        completed        100.0%  0.970  1.000   0.824  2024-07 (actual)
P06        completed        100.0%  1.050  1.000   1.000  2024-05 (actual)
P07        completed        100.0%  0.850  1.000   1.000  2024-10 (actual)
P08        completed        100.0%  1.020  1.045   1.111  2025-03 (actual)
P09        completed        100.0%  0.970  1.000   0.917  2025-01 (actual)
P10        in_progress       81.1%  1.000  0.977   0.966           2025-12
P11        in_progress       83.0%  1.042  1.007   1.013           2025-10
P12        in_progress       55.3%  0.985  0.806   0.792           2026-06
P13        in_progress       59.5%  1.032  0.965   0.963           2026-01
P14        in_progress       44.6%  1.049  1.015   1.015           2026-07
PROGRAMME                    85.6%  0.984  0.995       -
```

P05 month by month (`project-earned-value schedule --project P05`). The dollar SPI recovers to 1.000 at completion while SPI(t) ends at 14 / 17 = 0.824.

```text
month  % complete    SPI     ES  SPI(t)  IEAC(t)
-----  ----------  -----  -----  ------  -------
    1        1.1%  0.712   0.71   0.712     19.7
    2        6.1%  0.605   1.54   0.768     18.2
    3       15.6%  0.702   2.46   0.819     17.1
    4       26.3%  0.765   3.33   0.833     16.8
    5       35.8%  0.797   4.13   0.827     16.9
    6       39.0%  0.730   4.44   0.739     18.9
    7       42.1%  0.684   4.74   0.677     20.7
    8       45.1%  0.648   5.02   0.628     22.3
    9       48.0%  0.626   5.37   0.596     23.5
   10       59.4%  0.720   6.73   0.673     20.8
   11       69.2%  0.795   7.95   0.723     19.4
   12       78.7%  0.851   9.35   0.779     18.0
   13       86.4%  0.886  10.87   0.836     16.7
   14       93.2%  0.932  12.15   0.868     16.1
   15       98.0%  0.980  13.19   0.879     15.9
   16       99.3%  0.993  13.72   0.857     16.3
   17      100.0%  1.000  14.00   0.824     17.0
```

Forecast backtest on the 9 completed projects (`project-earned-value backtest`), mean absolute percentage error against the real outcome:

```text
Final cost: mean absolute % error over 9 completed projects (* = lowest)
complete  EAC_CPI  EAC_ES  EAC_comp
--------  -------  ------  --------
25%         5.13*    5.21      7.71
50%         3.97*    4.87      4.32
75%          2.48    2.24     1.86*
90%          1.11   0.84*      0.89

Total duration: mean absolute % error over 9 completed projects (* = lowest)
complete  PD/SPI  PD/SPI(t)
--------  ------  ---------
25%         3.71      0.58*
50%        2.27*       2.94
75%         2.47      0.94*
90%         4.02      0.82*
```

On these jobs the cost forecast that wins moves with the checkpoint: CPI alone at 25 and 50 percent, the composite and earned-schedule forms later. For duration, PD / SPI(t) has the lowest error at 25, 75 and 90 percent and PD / SPI at 50 percent. On the two late jobs P03 and P05 at 90 percent, PD / SPI(t) has a mean error of 2.77 percent against 12.41 percent for PD / SPI, whose forecasts fall short of the actual durations (`project-earned-value backtest --projects P03,P05`).

```text
validate-pbi: OK (7 tables, 41 columns, 7 relationships, 17 measures, 15 visuals, 1572 csv rows)
```

## Design decisions

1. **Earned schedule in numpy, additive rollups in SQL.** SQL sums PV, EV and AC and recomputes every index from the sums, so programme CPI is sum(EV) / sum(AC), which differs from the mean of project CPIs (0.984 against 0.994 at the cut-off; a test pins the difference). ES needs a lookup into one project's PV curve, so it lives in `schedule.py` and exists only at project grain. The cost is that the DuckDB and numpy paths are separate; the tests check the SQL rollups against an independent pandas rollup and ES against two independent interpolations.
2. **A warped clock for progress.** Earned value is the planned S-curve evaluated at a stretched or compressed time, which makes the planted outcomes exact (a job completes in precisely its actual month, SPI(t) at completion is PD / AD) and lets the transformer slip be expressed as frozen and held-back accounts. The cost side is solved the same way: `generate.py` picks the productivity `scale` so that each completed project's final CPI equals its planted value exactly, which means the cost-forecast errors at the late checkpoints are partly an artefact of construction and not an independent test of the formulas. The trade-off is that the data is cleaner than real progress reports; the 1 percent multiplicative noise on progress is the only irregularity, and nine finished jobs is a small sample for the backtest, so the error table is a measurement on this programme and not a general claim.
3. **The programme rolls up on the calendar and carries finished projects forward.** A project that has finished keeps its final cumulative values in later months, a project that has not started contributes nothing, and BAC counts only started projects. The Power BI `BAC` measure is a plain sum over every project in filter context, and the programme cards ignore the year slicer (decision 5), so a card can show a larger BAC, and ratios built on it, than the `programme` rows of the CLI at an early status month. The alternative, aligning projects by project month, answers a different question and is what the S-curve page shows.
4. **ES measures return BLANK outside project scope.** Each of ES, SPI(t), IEAC(t) and EAC ES is wrapped in `IF(ISINSCOPE(DimProject[project_id]), ...)`. A card or total row shows blank instead of a number that has no meaning. A slicer selection does not put a column in scope, so the SPI(t) chart uses `project_id` as its legend. `validate-pbi` lints for the guard on every registered schedule measure and on any measure, registered or not, that reads `FactSchedule[es]`, `[spi_t]` or `[ieac_t]` directly, for measures derived from guarded ones, and for visuals that would always be blank.
5. **Cumulative measures clear the calendar filter.** `Cum EV` and its siblings use `FILTER(ALL(DimPeriod), DimPeriod[index] <= MAX(DimPeriod[index]))` plus `REMOVEFILTERS(DimDate)`, so a year slicer cannot cut the start of a cumulative curve. The price is that the slicer does not affect cumulative visuals; it applies to the monthly column chart only. `docs/earned-schedule.md` traces the filter context for four cases with numbers.
6. **Static validation instead of opening Power BI.** Power BI cannot run on a CI runner, so the metric logic is tested in Python and SQL and the PBIP is checked as text: table and column references, CSV headers and types, key uniqueness and referential integrity for each relationship, measure names against `metrics.py`, DAX references, and report field bindings. This cannot catch a DAX expression that is well-formed but wrong, or an M error; the hand trace in the docs and the Python reference cover that gap only partly.

## Testing

89 tests, run offline with `pytest` (about a minute). They cover:

* the worked example from the docs, the cap at PD, a flat stretch in the curve, and ES against brute-force interpolation and `numpy.interp` for every project-month;
* the invariants: ES never exceeds PD or decreases, SPI(t) at completion is PD / AD exactly, SPI($) is exactly 1 for jobs that finished on or after plan;
* the planted behaviours: P05 procurement frozen in months 6-9 and installation held back, P03 and P07 CPI, P12 forecast finish at least 3 months late;
* EVM rollups against an independent pandas computation, and programme CPI as a ratio of sums;
* the backtest on a hand-worked one-project dataset and on the seeded programme (90 percent duration claim, 50 percent EAC_CPI within 5 percent of P07, composite and ES forecasts above CPI on P03);
* the exporter (committed CSVs equal a fresh export, exported months stop at each project's status month, and cumulative EV / PV over the exported rows equals the Python SPI for every project, so P08 reads 1.045 in Power BI too) and the validator, including mutations: unguarded SPI(t), a missing column, a bad header, a bad type, a broken relationship, an unresolved binding.

```bash
GITHUB_ACTIONS=true CI=true COLUMNS=80 pytest -q
ruff check . && ruff format --check .
```

## Project layout

```text
src/project_earned_value/
  projects.yaml   project book: dates, durations, budgets, planted behaviours
  generate.py     seeded generator and CSV/JSON read-write
  evm.py          DuckDB rollups: control account, project, programme
  schedule.py     earned schedule (the only implementation)
  backtest.py     forecast replay and error summary
  export.py       star schema for Power BI
  schema.py       table layouts shared by export, validator and model
  metrics.py      registry of Power BI measures and their guards
  tmdl.py         reader for the TMDL subset in use
  validate.py     static checks on the PBIP project
  report.py       text tables and the cut-off table
  cli.py          typer commands
data/             committed sample (seed 11)
docs/earned-schedule.md   derivation, worked example, DAX filter-context trace
powerbi/
  ProjectEarnedValue.pbip
  ProjectEarnedValue.SemanticModel/definition/   model, relationships, tables (.tmdl)
  ProjectEarnedValue.Report/definition/          pages and visuals (PBIR)
  data/                                      CSVs the model reads
tests/            pytest suite
```

## License

MIT, see `LICENSE`.
