import math
from dataclasses import replace

import pytest

from research.valuation import Assumptions, dcf, sensitivity

BASE = Assumptions(
    revenue=1000,
    growth=0,
    margin=0.2,
    tax=0.25,
    capex=0.05,
    depreciation=0.05,
    working_capital=0.1,
    wacc=0.1,
    terminal_growth=0,
    terminal_roic=0.15,
    net_debt=-50,
    other_claims=10,
    shares=10,
)


def test_constant_perpetuity_and_net_cash():
    v = dcf(BASE)
    assert len(v.years) == 5
    assert v.years[0].fcff == 150
    assert v.years[-1].pv == pytest.approx(150 / 1.1**5)
    assert v.enterprise == pytest.approx(1500)
    assert v.equity == pytest.approx(1540)
    assert v.per_share == pytest.approx(154)
    assert sensitivity(BASE)[(0.1, 0)] == pytest.approx(154)


def test_operating_reinvestment_and_terminal_transition():
    a = replace(BASE, growth=0.1, capex=0.1, terminal_growth=0.03)
    v = dcf(a)
    assert v.years[0].fcff == pytest.approx(165 - 55 - 10)
    assert v.terminal_fcff == pytest.approx(150 * 1.1**5 * 1.03 * 0.8)
    assert v.terminal_pv == pytest.approx(v.terminal_fcff / 0.07 / 1.1**5)
    assert v.enterprise == pytest.approx(sum(y.pv for y in v.years) + v.terminal_pv)
    assert dcf(replace(a, wacc=0.11)).per_share < v.per_share
    assert sensitivity(replace(a, wacc=0.04))[(0.03, 0.03)] is None


@pytest.mark.parametrize(
    "change",
    [
        dict(growth=-1),
        dict(revenue=0),
        dict(shares=0),
        dict(margin=-0.1),
        dict(terminal_growth=0.1),
        dict(wacc=0),
        dict(terminal_roic=0),
        dict(tax=1.1),
        dict(net_debt=math.inf),
        dict(capex=-0.1),
        dict(other_claims=-10),
    ],
)
def test_invalid_model(change):
    with pytest.raises(ValueError):
        dcf(replace(BASE, **change))
