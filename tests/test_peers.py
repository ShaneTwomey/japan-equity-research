from dataclasses import replace

import pytest

from research.data import load_dataset
from research.model import compute_history
from research.peers import compare_peers, universe


def sample():
    dataset = load_dataset()
    return universe(dataset, {c: compute_history(dataset, c) for c in dataset.companies})


def test_sources_annual_comparison_and_spread():
    rows = sample()
    assert set(rows) == {"4732", "3064", "9830", "3964"}
    a = rows["3964"]
    assert a.cfo == 12745 and a.end == "2025-12-31" and a.source.startswith("https://ir.")
    assert a.growth == pytest.approx(64139 / 55910 - 1)
    assert rows["9830"].profit == 15881
    frame = compare_peers([rows["4732"], a, rows["9830"]], {"3964": 1298.5})
    assert frame.at["Operating margin (%)", "Peer median"] == pytest.approx(
        50 * (9517 / 64139 + 22816 / 320043)
    )
    assert frame.at["Trailing P/E (×)", "3964"] == pytest.approx(10)
    assert frame.at["Revenue (JPYm)", "Gap"] == 113854 - (64139 + 320043) / 2


def test_missing_values_excluded_and_duplicates_blocked():
    a = sample()["3964"]
    b = replace(a, code="1000", eps=-10, cfo=None)
    frame = compare_peers([a, b], {"1000": 100})
    assert frame.at["Operating cash flow (JPYm)", "Peer median"] != 0
    assert frame.loc["Trailing P/E (×)"].isna().all()
    with pytest.raises(ValueError):
        compare_peers([a, a], {})
