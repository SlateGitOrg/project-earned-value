"""Seeded generator for the synthetic EPC programme.

Each project has five control accounts. Planned value per account is a scaled beta CDF over the
planned duration. Progress follows the same curve evaluated on a warped clock, so a job that takes
20 months instead of 16 earns its planned value more slowly and completes exactly at month 20.
Actual cost is EV x a productivity factor plus site overhead for every month on site.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.stats import beta as beta_dist

from project_earned_value.calendar import add_months, months_between, parse_month

DEFAULT_SEED = 11
SLIP_FREEZE = (6, 9)  # procurement EV is frozen in these project months for the transformer slip


@dataclass
class Dataset:
    projects: pd.DataFrame
    control_accounts: pd.DataFrame
    monthly: pd.DataFrame
    baseline: pd.DataFrame  # planned value per account for every planned month
    truth: dict
    cutoff: str


def load_book() -> dict:
    text = (
        resources.files("project_earned_value")
        .joinpath("projects.yaml")
        .read_text(encoding="utf-8")
    )
    return yaml.safe_load(text)


def _beta_curve(x: np.ndarray, start: float, span: float, a: float, b: float) -> np.ndarray:
    return beta_dist.cdf(np.clip((x - start) / span, 0.0, 1.0), a, b)


def _allocate_bac(bac: int, accounts: list[dict]) -> list[int]:
    parts = [int(round(bac * acc["weight"])) for acc in accounts]
    parts[1] += bac - sum(parts)  # remainder goes to procurement so the accounts sum to BAC
    return parts


def _clock(spec: dict, ca_id: str, months: np.ndarray, pd_m: int, ad: int | None, book: dict):
    """Planned-time position reached by each account at each actual month."""
    pace = pd_m / ad if ad else float(spec["pace"])
    default = months * pace
    if spec.get("planted") != "transformer_slip" or ad is None:
        return default
    freeze_from, freeze_to = SLIP_FREEZE
    accounts = {a["id"]: a for a in book["control_accounts"]}
    if ca_id == "PRC":
        held = (freeze_from - 1) * pace
        return np.interp(months, [0, freeze_from - 1, freeze_to, ad], [0, held, held, pd_m])
    if ca_id in ("ELE", "TNC"):
        begin = accounts[ca_id]["start"] * pd_m
        return np.interp(months, [0, freeze_to, ad], [0, begin, pd_m])
    return default


def _project_rows(
    index: int, spec: dict, book: dict, seed: int, cutoff_idx: int
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    rng = np.random.default_rng([seed, index])
    accounts = book["control_accounts"]
    pd_m = int(spec["planned_months"])
    ad = spec["actual_months"]
    ad = int(ad) if ad is not None else None
    last_status = ad if ad is not None else cutoff_idx
    last_row = max(pd_m, ad) if ad is not None else cutoff_idx
    months = np.arange(1, last_row + 1, dtype=float)
    bacs = _allocate_bac(int(spec["bac"]), accounts)
    sigma = 0.003 if spec.get("planted") == "cost_overrun" else 0.01

    ev_cum: dict[str, np.ndarray] = {}
    pv_cum: dict[str, np.ndarray] = {}
    for acc, bac_ca in zip(accounts, bacs, strict=True):
        grid = np.arange(1, last_row + 1, dtype=float)
        planned = _beta_curve(
            np.minimum(grid, pd_m) / pd_m, acc["start"], acc["span"], acc["a"], acc["b"]
        )
        pv_cum[acc["id"]] = np.round(bac_ca * planned)
        tau = _clock(spec, acc["id"], months, pd_m, ad, book)
        progress = _beta_curve(tau / pd_m, acc["start"], acc["span"], acc["a"], acc["b"])
        progress = progress * np.exp(rng.normal(0.0, sigma, size=len(months)))
        progress = np.clip(progress, 0.0, 1.0)
        if spec.get("planted") == "transformer_slip" and acc["id"] == "PRC":
            lo, hi = SLIP_FREEZE
            progress[lo - 1 : hi] = progress[lo - 2]
        progress = np.maximum.accumulate(progress)
        ev = np.round(bac_ca * progress)
        if ad is not None:
            ev[int(ad) - 1 :] = bac_ca
            if acc["id"] == "TNC":
                ev[: int(ad) - 1] = np.minimum(ev[: int(ad) - 1], bac_ca - 1)
        else:
            ev = np.minimum(ev, bac_ca - 1)
        ev_cum[acc["id"]] = np.maximum.accumulate(ev)

    final_month = ad if ad is not None else pd_m
    overhead_monthly: dict[str, float] = {}
    on_site_from: dict[str, int] = {}
    for acc, bac_ca in zip(accounts, bacs, strict=True):
        if acc["site"]:
            first = math.floor(acc["start"] * pd_m) + 1
            on_site_from[acc["id"]] = first
            overhead_monthly[acc["id"]] = book["site_overhead_share"] * bac_ca / (pd_m - first + 1)
    final_overhead = sum(
        overhead_monthly[a] * max(0, final_month - on_site_from[a] + 1) for a in overhead_monthly
    )
    weighted = sum(acc["productivity"] * bac_ca for acc, bac_ca in zip(accounts, bacs, strict=True))
    scale = (int(spec["bac"]) / float(spec["cpi"]) - final_overhead) / weighted

    clock = np.minimum(months, last_status)
    rows, plan_rows = [], []
    for acc, bac_ca in zip(accounts, bacs, strict=True):
        cid = acc["id"]
        full = _beta_curve(
            np.arange(0, pd_m + 1) / pd_m, acc["start"], acc["span"], acc["a"], acc["b"]
        )
        plan_pv = np.diff(np.round(bac_ca * full)).astype(int)
        plan_rows.append(
            pd.DataFrame(
                {
                    "project_id": spec["id"],
                    "ca_id": cid,
                    "idx": np.arange(1, pd_m + 1),
                    "pv": plan_pv,
                }
            )
        )
        overhead = np.zeros(len(months))
        if cid in overhead_monthly:
            overhead = overhead_monthly[cid] * np.maximum(0.0, clock - on_site_from[cid] + 1)
        ac = np.round(scale * acc["productivity"] * ev_cum[cid] + overhead)
        ac = np.maximum.accumulate(ac)
        frame = pd.DataFrame(
            {
                "idx": months.astype(int),
                "pv": np.diff(np.concatenate([[0.0], pv_cum[cid]])).astype(int),
                "ev": np.diff(np.concatenate([[0.0], ev_cum[cid]])).astype(int),
                "ac": np.diff(np.concatenate([[0.0], ac])).astype(int),
            }
        )
        frame.insert(0, "ca_id", cid)
        frame.insert(0, "project_id", spec["id"])
        # Months after the last status month carry planned value only (an early finisher's
        # remaining plan). The plan lives in plan_rows; the monthly facts stop at last_status so
        # every cumulative ratio over the exported rows equals the Python SPI.
        rows.append(frame[frame.idx <= last_status])
    info = {
        "bacs": dict(zip([a["id"] for a in accounts], bacs, strict=True)),
        "last_status": last_status,
    }
    return pd.concat(rows, ignore_index=True), pd.concat(plan_rows, ignore_index=True), info


def generate(seed: int = DEFAULT_SEED) -> Dataset:
    book = load_book()
    cutoff = parse_month(book["cutoff"])
    project_rows, ca_rows, monthly_frames, plan_frames = [], [], [], []
    truth: dict = {"seed": seed, "cutoff": book["cutoff"], "completed": {}, "in_progress": {}}
    for index, spec in enumerate(book["projects"]):
        start = parse_month(spec["start"])
        cutoff_idx = months_between(start, cutoff) + 1
        frame, plan, info = _project_rows(index, spec, book, seed, cutoff_idx)
        plan_frames.append(plan)
        completed = spec["actual_months"] is not None
        frame.insert(2, "month", [add_months(start, int(i) - 1) for i in frame.idx])
        monthly_frames.append(frame)
        project_rows.append(
            {
                "project_id": spec["id"],
                "project_name": spec["name"],
                "start_month": start,
                "planned_months": int(spec["planned_months"]),
                "actual_months": int(spec["actual_months"]) if completed else None,
                "status": "completed" if completed else "in_progress",
                "bac": int(spec["bac"]),
                "last_status": info["last_status"],
            }
        )
        for acc in book["control_accounts"]:
            ca_rows.append(
                {
                    "project_id": spec["id"],
                    "ca_id": acc["id"],
                    "ca_name": acc["name"],
                    "bac": info["bacs"][acc["id"]],
                }
            )
        if completed:
            total_ac = int(frame.ac.sum())
            truth["completed"][spec["id"]] = {
                "planned_months": int(spec["planned_months"]),
                "actual_months": int(spec["actual_months"]),
                "bac": int(spec["bac"]),
                "final_cost": total_ac,
                "final_cpi": round(int(spec["bac"]) / total_ac, 4),
                "planted": spec.get("planted"),
            }
        else:
            truth["in_progress"][spec["id"]] = {
                "planned_months": int(spec["planned_months"]),
                "status_months": info["last_status"],
                "pace": float(spec["pace"]),
                "planted": spec.get("planted"),
            }
    projects = pd.DataFrame(project_rows)
    projects["actual_months"] = projects["actual_months"].astype("Int64")
    return Dataset(
        projects=projects,
        control_accounts=pd.DataFrame(ca_rows),
        monthly=pd.concat(monthly_frames, ignore_index=True),
        baseline=pd.concat(plan_frames, ignore_index=True),
        truth=truth,
        cutoff=book["cutoff"],
    )


def write_dataset(ds: Dataset, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    ds.projects.to_csv(out / "projects.csv", index=False, lineterminator="\n")
    ds.control_accounts.to_csv(out / "control_accounts.csv", index=False, lineterminator="\n")
    ds.monthly.to_csv(out / "evm_monthly.csv", index=False, lineterminator="\n")
    ds.baseline.to_csv(out / "baseline.csv", index=False, lineterminator="\n")
    text = json.dumps(ds.truth, indent=2, sort_keys=True) + "\n"
    (out / "truth.json").write_text(text, encoding="utf-8", newline="\n")


def read_dataset(path: Path) -> Dataset:
    projects = pd.read_csv(path / "projects.csv", parse_dates=["start_month"])
    projects["start_month"] = projects["start_month"].dt.date
    projects["actual_months"] = projects["actual_months"].astype("Int64")
    monthly = pd.read_csv(path / "evm_monthly.csv", parse_dates=["month"])
    monthly["month"] = monthly["month"].dt.date
    truth = json.loads((path / "truth.json").read_text(encoding="utf-8"))
    return Dataset(
        projects=projects,
        control_accounts=pd.read_csv(path / "control_accounts.csv"),
        monthly=monthly,
        baseline=pd.read_csv(path / "baseline.csv"),
        truth=truth,
        cutoff=truth["cutoff"],
    )
