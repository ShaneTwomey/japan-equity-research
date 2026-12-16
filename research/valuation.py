"""Five-year unlevered DCF. Amounts and shares in millions, rates as fractions."""

from dataclasses import astuple, dataclass, replace
from math import isfinite


@dataclass(frozen=True)
class Assumptions:
    revenue: float
    growth: float
    margin: float
    tax: float
    capex: float
    depreciation: float
    working_capital: float
    wacc: float
    terminal_growth: float
    terminal_roic: float
    net_debt: float
    other_claims: float
    shares: float


@dataclass(frozen=True)
class Projection:
    revenue: float
    ebit: float
    nopat: float
    depreciation: float
    capex: float
    change_nwc: float
    fcff: float
    pv: float


@dataclass(frozen=True)
class Valuation:
    years: tuple[Projection, ...]
    terminal_fcff: float
    terminal_pv: float
    enterprise: float
    equity: float
    per_share: float


def dcf(a: Assumptions) -> Valuation:
    if not all(isfinite(v) for v in astuple(a)):
        raise ValueError("Use finite numbers for every assumption.")
    if min(a.revenue, a.shares) <= 0 or a.growth <= -1:
        raise ValueError("Positive sales and shares are required. Growth must exceed −100%.")
    if not 0 < a.margin <= 1 or not 0 <= a.tax < 1:
        raise ValueError("Use a positive operating margin up to 100% and a tax rate below 100%.")
    if min(a.capex, a.depreciation, a.other_claims) < 0:
        raise ValueError("Capex, depreciation and other claims cannot be negative.")
    if not 0 <= a.terminal_growth < a.wacc:
        raise ValueError("WACC must exceed terminal growth. Use nonnegative terminal growth.")
    if a.terminal_roic <= a.terminal_growth:
        raise ValueError("Terminal return on invested capital must exceed terminal growth.")
    years = []
    sales = a.revenue
    for year in range(1, 6):
        previous = sales
        sales = previous * (1 + a.growth)
        ebit = sales * a.margin
        nopat = ebit * (1 - a.tax)
        depreciation = sales * a.depreciation
        capex = sales * a.capex
        change = (sales - previous) * a.working_capital
        fcff = nopat + depreciation - capex - change
        years.append(
            Projection(
                sales, ebit, nopat, depreciation, capex, change, fcff, fcff / (1 + a.wacc) ** year
            )
        )
    # At maturity the reinvestment rate shifts to sustainable growth / return on capital.
    terminal_fcff = (
        years[-1].nopat * (1 + a.terminal_growth) * (1 - a.terminal_growth / a.terminal_roic)
    )
    terminal_pv = terminal_fcff / (a.wacc - a.terminal_growth) / (1 + a.wacc) ** 5
    enterprise = sum(y.pv for y in years) + terminal_pv
    equity = enterprise - a.net_debt - a.other_claims
    if not isfinite(equity / a.shares):
        raise ValueError("Check the magnitude of the inputs.")
    return Valuation(
        tuple(years), terminal_fcff, terminal_pv, enterprise, equity, equity / a.shares
    )


def sensitivity(a: Assumptions) -> dict[tuple[float, float], float | None]:
    grid = {}
    for i in range(-2, 3):
        for j in range(-2, 3):
            rate = round(a.wacc + i * 0.01, 10)
            growth = round(a.terminal_growth + j * 0.005, 10)
            try:
                grid[rate, growth] = dcf(replace(a, wacc=rate, terminal_growth=growth)).per_share
            except ValueError:
                grid[rate, growth] = None
    return grid
