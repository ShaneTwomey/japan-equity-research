"""Comparable consolidated Japanese GAAP statements, amounts in JPY millions."""

import json
from dataclasses import dataclass
from math import isfinite

import pandas as pd

from research.data import DATA_DIR

DEFAULT_PEER = {"4732": "3964", "3064": "9830"}


@dataclass(frozen=True)
class Annual:
    code: str
    name: str
    end: str
    published: str
    revenue: float
    growth: float | None
    operating_profit: float
    profit: float | None
    eps: float | None
    cfo: float | None
    basis: str
    source: str
    locator: str


def universe(dataset, histories) -> dict[str, Annual]:
    rows = {}
    for code, history in histories.items():
        row = history.iloc[-1]
        source = dataset.sources[row.release]
        rows[code] = Annual(
            code,
            dataset.companies[code]["short_name"],
            row.end,
            source["published"],
            row.revenue,
            row.revenue_growth,
            row.operating_profit,
            row.attributable_profit,
            row.basic_eps,
            row.operating_cash_flow,
            row.share_basis,
            source["url"],
            source["locator"],
        )
    for item in json.loads((DATA_DIR / "peers.json").read_text(encoding="utf-8")):
        item["growth"] = item["revenue"] / item.pop("previous_revenue") - 1
        rows[item["code"]] = Annual(**item)
    return rows


def compare_peers(companies: list[Annual], prices: dict[str, float]) -> pd.DataFrame:
    if len(companies) < 2 or len({a.code for a in companies}) != len(companies):
        raise ValueError("Choose one or more distinct peers.")
    columns = {}
    for row in companies:
        price = prices.get(row.code)
        if row.revenue <= 0 or not isfinite(row.revenue):
            raise ValueError("Revenue must be positive for margin comparisons.")
        if price is not None and (not isfinite(price) or price <= 0):
            raise ValueError("Use positive reference prices or leave them blank.")
        columns[row.code] = {
            "Revenue (JPYm)": row.revenue,
            "Sales growth (%)": None if row.growth is None else row.growth * 100,
            "Operating profit (JPYm)": row.operating_profit,
            "Operating margin (%)": 100 * row.operating_profit / row.revenue,
            "Attributable profit (JPYm)": row.profit,
            "Net margin (%)": None if row.profit is None else 100 * row.profit / row.revenue,
            "Operating cash flow (JPYm)": row.cfo,
            "Operating cash margin (%)": None if row.cfo is None else 100 * row.cfo / row.revenue,
            "Basic EPS (JPY)": row.eps,
            "Price (JPY)": price,
            "Trailing P/E (×)": price / row.eps if price and row.eps and row.eps > 0 else None,
        }
    frame = pd.DataFrame(columns, dtype=float)
    frame["Peer median"] = frame.iloc[:, 1:].median(axis=1)
    frame["Gap"] = frame.iloc[:, 0] - frame["Peer median"]
    # Comparing absolute prices and EPS across different share counts is misleading.
    frame.loc[["Basic EPS (JPY)", "Price (JPY)"], ["Peer median", "Gap"]] = float("nan")
    return frame
