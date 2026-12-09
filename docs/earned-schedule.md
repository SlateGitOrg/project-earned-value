# Earned schedule, derived and traced

## Why SPI in dollars lies at the end of a late job

SPI = EV / PV compares two dollar amounts at the same date. When a project reaches its budget
(EV = BAC) and its planned value has also reached BAC (PV = BAC once the planned finish has
passed), the ratio is exactly 1, however late the job was. P03 is planned for 16 months and takes
20; its final report shows SPI = 1.000. The time lost is invisible.

Earned schedule (ES) measures schedule in time. It asks: at which point on the *baseline* was the
value we have now earned supposed to be earned? The answer is a time, so it is compared with the
actual time.

## Definition

For a project with planned duration PD, let PV_k be the cumulative planned value at the end of
period k (k = 0..PD, PV_0 = 0). With cumulative earned value EV at actual time AT:

    C       = the last whole period with PV_C <= EV, capped at PD
    ES      = C + (EV - PV_C) / (PV_{C+1} - PV_C)       (ES = PD when C = PD)
    SPI(t)  = ES / AT
    SV(t)   = ES - AT
    IEAC(t) = PD / SPI(t)

The cap matters. Without it, a late job whose EV equals BAC would never find a period with
PV_C > EV, and the interpolation would run past the baseline. With C capped at PD, ES = PD as soon
as EV reaches BAC, so at completion SPI(t) = PD / AD exactly: 16 / 20 = 0.800 for P03.

## Worked example (the one in `tests/test_schedule.py`)

Cumulative PV for periods 1..8: 10, 30, 60, 100, 140, 170, 190, 200. PD = 8, BAC = 200. At
AT = 5 the earned value is EV = 85.

| Step | Working | Result |
|---|---|---|
| Find C | PV_3 = 60 <= 85 and PV_4 = 100 > 85 | C = 3 |
| Interpolate | (85 - 60) / (100 - 60) = 25 / 40 | 0.625 |
| ES | 3 + 0.625 | 3.625 months |
| SPI(t) | 3.625 / 5 | 0.725 |
| SPI($) | EV / PV_5 = 85 / 140 | 0.6071 |
| IEAC(t) | 8 / 0.725 | 11.03 months |

The project is 55 behind the baseline in dollars (85 earned against 140 planned at month 5). The
baseline adds 40 per month between periods 3 and 4, so that shortfall is worth 1.375 months of
baseline time: SV(t) = 3.625 - 5 = -1.375.

The implementation (`project_earned_value.schedule.earned_schedule`) uses `numpy.searchsorted` to find C for
every status month at once. The tests check it three ways: against this table, against a
brute-force scan that walks the periods and interpolates linearly, and against `numpy.interp` on the
inverse of the curve.

## Properties the tests pin

* ES never exceeds PD, and never decreases while EV does not (ES is a non-decreasing function of
  EV alone, because the baseline is fixed).
* At completion of a job that finished on or after its planned date, SPI($) = 1 and
  SPI(t) = PD / AD.
* ES is a time on one project's baseline. Summing ES across projects, or across control accounts
  of one project, has no meaning, so it is computed only at project grain and the Power BI measures
  return BLANK anywhere else.

## Hand-tracing the cumulative measures in DAX

The model has two date-like tables. `DimPeriod` holds one row per project and project month, with
`index` (1, 2, 3, ...) and the calendar month. `DimDate` holds calendar months. `FactEVM` relates to
both, `FactSchedule` to `DimPeriod`, and no relationship connects `DimPeriod` and `DimDate`.

The period measures are plain sums, `EV = SUM(FactEVM[ev])`. The cumulative ones are

    Cum EV =
        CALCULATE(
            [EV],
            REMOVEFILTERS(DimDate),
            FILTER(ALL(DimPeriod), DimPeriod[index] <= MAX(DimPeriod[index]))
        )

The arguments of CALCULATE are evaluated in the *outer* filter context, so `MAX(DimPeriod[index])`
inside FILTER reads the index the visual is sitting on. Then the filter on DimPeriod is replaced
by the set of all periods up to that index.

Take P03. Its monthly EV by project month is 116,142; 424,054; 1,072,032; 1,246,954; 1,240,076 for
months 1 to 5, and P03 starts in September 2022.

**Case 1: line chart, axis `DimPeriod[index]`, legend `DimProject[project_id]`, cell (P03, 5).**
The cell filters DimProject to P03 (reaching FactEVM through DimControlAccount) and DimPeriod to
index 5. `MAX(DimPeriod[index])` = 5. FILTER(ALL(DimPeriod), index <= 5) yields periods 1..5 of
every project, replacing the index-5 filter. The P03 filter on FactEVM is untouched, because ALL
names only DimPeriod. Result: 116,142 + 424,054 + 1,072,032 + 1,246,954 + 1,240,076 = 4,099,258.

**Case 2: the programme table, row P03, no period on the visual.** DimPeriod has no filter, so
`MAX(DimPeriod[index])` is the largest index in the model (20, the length of P03 itself) and the
FILTER keeps every period. Result: all P03 EV to date, 14,500,000 (it is complete).

**Case 3: a slicer on `DimDate[year]` = 2023 beside the S-curve.** The slicer filters DimDate, and
DimDate filters FactEVM through `FactEVM[month]`. It does not reach DimPeriod. Without
REMOVEFILTERS, cell (P03, 5) would keep only fact rows dated 2023, and the cumulative would
silently drop 2022: P03 month 5 is January 2023 and months 1..4 are September to December 2022, so
the result would be 1,240,076 instead of 4,099,258. REMOVEFILTERS(DimDate) clears the slicer for
the cumulative measures. The slicer therefore only affects the monthly column chart, which uses the
additive `PV`, `EV` and `AC`.

**Case 4: the programme cards.** No project, no period: `Cum EV` and `Cum AC` are sums over every
project to date, so `CPI = DIVIDE([Cum EV], [Cum AC])` is sum(EV) / sum(AC), the ratio of sums, not
the mean of project CPIs.

## Why the earned schedule measures test ISINSCOPE

`ES = IF(ISINSCOPE(DimProject[project_id]), MAX(FactSchedule[es]))` is non-blank only when the
visual groups by project, as a table row, an axis or a legend. A slicer selection filters but does
not put the column in scope, which is why the SPI(t) chart uses `project_id` as its legend rather
than relying on the slicer. In a card or a total row, where several projects would be combined, the
measure is BLANK instead of a number that has no meaning.

Inside a project, `MAX(FactSchedule[es])` is the latest ES when no period is selected, because ES
is non-decreasing, and the single value when a period is selected. `SPI(t)` divides it by
`MAX(FactSchedule[idx])`, the latest or selected status month.

`validate-pbi` enforces this: every measure registered as a schedule measure must contain the
guard, any measure that references one must itself be registered as one, and a visual that uses
one must have `DimProject[project_id]` as a row, axis or legend field.
