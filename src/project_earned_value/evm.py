"""Earned value rollups in DuckDB SQL.

Status values are cumulative to the status month. Control account, project and programme rows are
built by summing PV, EV and AC only; every index (CPI, SPI) is recomputed from those sums, so the
programme CPI is sum(EV) / sum(AC) and not an average of project CPIs.
"""

from __future__ import annotations

import duckdb
import pandas as pd

from project_earned_value.generate import Dataset

CA_CUM_SQL = """
CREATE TABLE ca_cum AS
SELECT m.project_id, m.ca_id, m.idx, m.month,
       SUM(m.pv) OVER w AS pv, SUM(m.ev) OVER w AS ev, SUM(m.ac) OVER w AS ac,
       c.bac AS bac
FROM monthly m
JOIN control_accounts c USING (project_id, ca_id)
WINDOW w AS (PARTITION BY m.project_id, m.ca_id ORDER BY m.idx
             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
"""

PROJECT_CUM_SQL = """
CREATE TABLE project_cum AS
SELECT project_id, idx, ANY_VALUE(month) AS month,
       SUM(pv) AS pv, SUM(ev) AS ev, SUM(ac) AS ac, SUM(bac) AS bac
FROM ca_cum
GROUP BY project_id, idx
"""

PROGRAMME_SQL = """
CREATE TABLE programme_cum AS
WITH bounds AS (
    SELECT MIN(start_month) AS first_month, MAX(month) AS last_month FROM project_cum p
    JOIN projects USING (project_id)
),
calendar AS (
    SELECT UNNEST(generate_series(first_month, last_month, INTERVAL 1 MONTH))::DATE AS month
    FROM bounds
),
last_idx AS (SELECT project_id, MAX(idx) AS last_idx FROM project_cum GROUP BY project_id)
SELECT c.month, NULL::INTEGER AS idx,
       SUM(p.pv) AS pv, SUM(p.ev) AS ev, SUM(p.ac) AS ac, SUM(p.bac) AS bac
FROM calendar c
JOIN projects pr ON c.month >= pr.start_month
JOIN last_idx li ON li.project_id = pr.project_id
JOIN project_cum p
  ON p.project_id = pr.project_id
 AND p.idx = LEAST(date_diff('month', pr.start_month, c.month) + 1, li.last_idx)
GROUP BY c.month
"""

FINAL_SQL = """
SELECT 'control_account' AS level, project_id, ca_id, idx, month, pv, ev, ac, bac FROM ca_cum
UNION ALL
SELECT 'project', project_id, NULL, idx, month, pv, ev, ac, bac FROM project_cum
UNION ALL
SELECT 'programme', NULL, NULL, idx, month, pv, ev, ac, bac FROM programme_cum
"""

METRICS_SQL = """
SELECT level, project_id, ca_id, idx, month, pv, ev, ac,
       ev - pv AS sv, ev - ac AS cv,
       CASE WHEN ac > 0 THEN ev::DOUBLE / ac END AS cpi,
       CASE WHEN pv > 0 THEN ev::DOUBLE / pv END AS spi,
       bac, ev::DOUBLE / bac AS pct_complete
FROM ({final})
ORDER BY CASE level WHEN 'control_account' THEN 0 WHEN 'project' THEN 1 ELSE 2 END,
         project_id NULLS LAST, ca_id NULLS LAST, month
"""


def evm_table(ds: Dataset) -> pd.DataFrame:
    """Cumulative EVM status for every control account, project and programme month."""
    con = duckdb.connect()
    try:
        monthly = ds.monthly.copy()
        projects = ds.projects[["project_id", "start_month"]].copy()
        for frame in (monthly, projects):
            for col in frame.columns:
                if col in ("month", "start_month"):
                    frame[col] = pd.to_datetime(frame[col])
        con.register("monthly", monthly)
        con.register("control_accounts", ds.control_accounts)
        con.register("projects", projects)
        for sql in (CA_CUM_SQL, PROJECT_CUM_SQL, PROGRAMME_SQL):
            con.execute(sql)
        out = con.execute(METRICS_SQL.format(final=FINAL_SQL)).df()
    finally:
        con.close()
    out["month"] = pd.to_datetime(out["month"]).dt.date
    for col in ("pv", "ev", "ac", "bac", "sv", "cv"):
        out[col] = out[col].astype("int64")
    out["idx"] = out["idx"].astype("Int64")
    return out
