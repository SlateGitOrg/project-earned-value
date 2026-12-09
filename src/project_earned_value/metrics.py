"""Registry of the Power BI measures.

The DAX in `powerbi/` must define exactly these measures, on these tables. Measures that are not
additive across projects (anything built on earned schedule) must be guarded with ISINSCOPE.
"""

from __future__ import annotations

from dataclasses import dataclass

GUARD = "ISINSCOPE(DimProject[project_id])"


@dataclass(frozen=True)
class Measure:
    name: str
    table: str
    kind: str  # "additive", "cumulative", "ratio" or "schedule"


MEASURES: tuple[Measure, ...] = (
    Measure("PV", "FactEVM", "additive"),
    Measure("EV", "FactEVM", "additive"),
    Measure("AC", "FactEVM", "additive"),
    Measure("BAC", "FactEVM", "additive"),
    Measure("Cum PV", "FactEVM", "cumulative"),
    Measure("Cum EV", "FactEVM", "cumulative"),
    Measure("Cum AC", "FactEVM", "cumulative"),
    Measure("CV", "FactEVM", "ratio"),
    Measure("SV", "FactEVM", "ratio"),
    Measure("CPI", "FactEVM", "ratio"),
    Measure("SPI", "FactEVM", "ratio"),
    Measure("EAC CPI", "FactEVM", "ratio"),
    Measure("VAC", "FactEVM", "ratio"),
    Measure("ES", "FactSchedule", "schedule"),
    Measure("SPI(t)", "FactSchedule", "schedule"),
    Measure("IEAC(t)", "FactSchedule", "schedule"),
    Measure("EAC ES", "FactSchedule", "schedule"),
)

MEASURE_NAMES = tuple(m.name for m in MEASURES)
SCHEDULE_MEASURES = tuple(m.name for m in MEASURES if m.kind == "schedule")
CUMULATIVE_MEASURES = tuple(m.name for m in MEASURES if m.kind == "cumulative")
