"""Point-in-time annual forecasts and comparisons against the local issuer ledger."""

import json
import math
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from research.analysis import Analysis
from research.data import Dataset
from research.model import SCENARIO_NAMES, forecast
from research.state import save_workspace

JST = timezone(timedelta(hours=9))
METRICS = ("revenue", "attributable_profit", "weighted_shares", "basic_eps")
DRIVERS = ("Revenue", "Net margin", "Share count", "Rounding")


@dataclass(frozen=True)
class Snapshot:
    recorded: str
    base_revenue: float
    base_source: str
    base_locator: str
    accounting: str
    target_start: str
    target_end: str
    workspace: dict
    projections: dict

    @property
    def code(self):
        return self.workspace["company"]

    @property
    def case(self):
        return self.workspace["sensitivity_case"]


def capture(dataset: Dataset, analysis: Analysis) -> Snapshot:
    """Copy both inputs and modeled outputs. Only the application assigns the timestamp."""
    state = analysis.workspace
    periods = dataset.periods
    base = periods.loc[periods.code.eq(state.company) & periods.end.eq(state.base_end)].iloc[0]
    return Snapshot(
        datetime.now(JST).isoformat(timespec="microseconds"),
        analysis.base_revenue,
        analysis.base_source,
        analysis.base_locator,
        base.accounting,
        analysis.forecast_start,
        analysis.forecast_end,
        json.loads(save_workspace(state, analysis.share_basis)),
        {
            name: asdict(
                forecast(
                    analysis.base_revenue,
                    state.scenarios[name],
                    analysis.share_basis,
                    state.reference,
                )
            )
            for name in SCENARIO_NAMES
        },
    )


@dataclass(frozen=True)
class Review:
    status: str
    release: str = ""
    published: str = ""
    actual: dict | None = None
    effects: tuple[float, ...] = ()
    reason: str = ""
    version: str = ""


def compare(dataset: Dataset, history: pd.DataFrame, snap: Snapshot, case: str) -> Review:
    """Use the exact next annual window on a common accounting and per-share basis."""
    if snap.workspace["share_basis"] != dataset.companies[snap.code]["share_basis"]:
        return Review("Review required", reason="The company share basis has changed.")
    match = history.loc[history["code"].eq(snap.code) & history["end"].eq(snap.target_end)]
    if match.empty:
        return Review("Awaiting results", reason="No matching annual release in the local dataset.")
    row = match.iloc[0]
    published = dataset.sources[row.release]["published"]

    def blocked(message):
        return Review(
            "Review required", row.release, published, reason=message, version=row.version
        )

    if (
        row.start != snap.target_start
        or row.share_basis != snap.workspace["share_basis"]
        or row.accounting != snap.accounting
        or row.growth_comparable != "yes"
    ):
        return blocked("The fiscal periods or share bases are not comparable.")
    if not all(pd.notna(row[key]) and math.isfinite(row[key]) for key in METRICS):
        return blocked("The annual release is missing one or more comparison figures.")
    if row.revenue <= 0 or row.weighted_shares <= 0 or row.eps_check != "Within rounding tolerance":
        return blocked("Check the reported revenue, share count and EPS reconciliation.")

    actual = dict(
        revenue=float(row.revenue),
        profit=float(row.attributable_profit),
        shares=float(row.weighted_shares),
        eps=float(row.basic_eps),
        margin=float(row.attributable_profit / row.revenue),
    )
    model = snap.projections[case]
    assumptions = snap.workspace["scenarios"][case]
    # Sequential substitution assigns interactions to the later step.
    levels = (
        model["eps"],
        actual["revenue"] * assumptions["margin"] / assumptions["shares"],
        actual["profit"] / assumptions["shares"],
        actual["profit"] / actual["shares"],
        actual["eps"],
    )
    effects = tuple(end - start for start, end in zip(levels, levels[1:]))
    # A date alone cannot establish the order of events on release day.
    if snap.recorded[:10] >= published:
        status = "Retrospective"
    elif row.version == "Restated":
        status = "Restated results"
    else:
        status = "Recorded before release"
    return Review(status, row.release, published, actual, effects, version=row.version)


def log_table(dataset, history, records):
    rows = []
    previous = {}
    for record_id, snap, note in sorted(records, key=lambda item: item[0]):
        for case in SCENARIO_NAMES:
            review = compare(dataset, history, snap, case)
            actual = review.actual or {}
            forecast_values = snap.projections[case]
            scenario = snap.workspace["scenarios"][case]
            series = (
                snap.code,
                snap.target_start,
                snap.target_end,
                snap.accounting,
                snap.workspace["share_basis"],
                case,
            )
            prior_id, prior_eps = previous.get(series, (None, None))
            previous[series] = record_id, forecast_values["eps"]
            row = {
                "Record": record_id,
                "Company": snap.code,
                "Recorded (JST)": snap.recorded,
                "Base end": snap.workspace["base_end"],
                "Base revenue (JPYm)": snap.base_revenue,
                "Base source": snap.base_source,
                "Base locator": snap.base_locator,
                "Forecast start": snap.target_start,
                "Forecast end": snap.target_end,
                "Case": case,
                "Original selection": case == snap.case,
                "Prior record": prior_id,
                "EPS revision (JPY)": forecast_values["eps"] - prior_eps
                if prior_id is not None
                else None,
                "Timing": review.status,
                "Release": review.release,
                "Published": review.published,
                "Version": review.version,
                "Share basis": snap.workspace["share_basis"],
                "Revenue growth (%)": scenario["growth"] * 100,
                "Forward P/E": scenario["pe"],
                "Implied price (JPY)": forecast_values["price"],
            }
            for field, title in (
                ("revenue", "Revenue (JPYm)"),
                ("margin", "Net margin (%)"),
                ("profit", "Profit (JPYm)"),
                ("shares", "Shares (m)"),
                ("eps", "EPS (JPY)"),
            ):
                scale = 100 if field == "margin" else 1
                expected = (scenario | forecast_values)[field] * scale
                row[f"Forecast {title}"] = expected
                row[f"Actual {title}"] = actual[field] * scale if actual else None
                delta = "Net margin (pp)" if field == "margin" else title
                row[f"Gap {delta}"] = actual[field] * scale - expected if actual else None
            for i, driver in enumerate(DRIVERS):
                row[f"EPS effect of {driver} (JPY)"] = review.effects[i] if actual else None
            row.update(
                {
                    "Rationale": scenario["rationale"],
                    "Thesis": snap.workspace["notes"]["thesis"],
                    "Review note": note,
                    "Coverage": review.reason,
                }
            )
            rows.append(row)
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows).astype({"Prior record": "Int64"})
    return frame.sort_values("Record", ascending=False, kind="stable", ignore_index=True)


class Journal:
    """Append-only snapshots. Only the separate review text is editable."""

    def __init__(self, database: Path | None = None):
        self.database = database
        self._memory = {}
        if database:
            database.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS forecasts (
                    id INTEGER PRIMARY KEY, company TEXT NOT NULL, snapshot TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '')""")

    def add(self, snap: Snapshot) -> int:
        payload = json.dumps(asdict(snap), ensure_ascii=False, allow_nan=False)
        if not self.database:
            key = len(self._memory) + 1
            self._memory[key] = (snap.code, payload, "")
            return key
        with closing(sqlite3.connect(self.database)) as db, db:
            return db.execute(
                "INSERT INTO forecasts(company,snapshot) VALUES (?,?)", (snap.code, payload)
            ).lastrowid

    def records(self, code: str):
        if self.database:
            with closing(sqlite3.connect(self.database)) as db:
                rows = db.execute(
                    "SELECT id,snapshot,note FROM forecasts WHERE company=? ORDER BY id DESC",
                    (code,),
                ).fetchall()
        else:
            rows = [
                (key, payload, note)
                for key, (owner, payload, note) in reversed(self._memory.items())
                if owner == code
            ]
        return [(key, Snapshot(**json.loads(payload)), note) for key, payload, note in rows]

    def annotate(self, code: str, key: int, note: str):
        if self.database:
            with closing(sqlite3.connect(self.database)) as db, db:
                count = db.execute(
                    "UPDATE forecasts SET note=? WHERE id=? AND company=?", (note, key, code)
                ).rowcount
                if count:
                    return
        elif key in self._memory and self._memory[key][0] == code:
            self._memory[key] = (code, self._memory[key][1], note)
            return
        raise KeyError("Forecast not found for this company")
