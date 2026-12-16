from dataclasses import replace

import pytest

from research.analysis import analyze
from research.brief import document, panel
from research.export import csv_bytes
from research.model import SCENARIO_NAMES
from research.state import default_workspace
from research.tracking import Journal, capture, compare, log_table


def sample(dataset, histories, code="4732", *, prior=True):
    history = histories[code]
    state = default_workspace(
        code, dataset.companies[code], history.iloc[:-1] if prior else history
    )
    return capture(dataset, analyze(dataset, history, state))


@pytest.mark.parametrize("code,eps", [("4732", 88.78), ("3064", 65.27)])
@pytest.mark.parametrize("case", SCENARIO_NAMES)
def test_exact_annual_results_and_eps_bridge(dataset, histories, code, eps, case):
    record = sample(dataset, histories, code)
    result = compare(dataset, histories[code], record, case)
    assert result.actual["eps"] == eps
    assert sum(result.effects) == pytest.approx(eps - record.projections[case]["eps"])
    assert result.release == histories[code].iloc[-1].release
    assert result.effects[0] == pytest.approx(
        (result.actual["revenue"] - record.projections[case]["revenue"])
        * record.workspace["scenarios"][case]["margin"]
        / record.workspace["scenarios"][case]["shares"]
    )


def test_release_day_is_retrospective_and_new_results_resolve_automatically(dataset, histories):
    snap = sample(dataset, histories)
    before = replace(snap, recorded="2026-05-11T23:59:59+09:00")
    on_release = replace(snap, recorded="2026-05-12T00:00:01+09:00")
    history = histories["4732"]
    assert compare(dataset, history.iloc[:-1], before, "Base").status == "Awaiting results"
    assert compare(dataset, history, before, "Base").status == "Recorded before release"
    assert compare(dataset, history, on_release, "Base").status == "Retrospective"
    assert (
        compare(dataset, history.assign(version="Restated"), before, "Base").status
        == "Restated results"
    )
    assert compare(dataset, histories["3064"], before, "Base").actual is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("start", "2025-04-02"),
        ("accounting", "Other"),
        ("growth_comparable", "no"),
        ("basic_eps", float("nan")),
        ("weighted_shares", 0),
        ("share_basis", "post new split"),
        ("eps_check", "Unexplained difference"),
    ],
)
def test_incompatible_data_never_scores(dataset, histories, field, value):
    snap = sample(dataset, histories)
    history = histories["4732"].copy()
    history.loc[history.index[-1], field] = value
    result = compare(dataset, history, snap, "Base")
    assert result.status == "Review required" and result.actual is None
    assert not result.effects


@pytest.mark.parametrize("disk", [True, False])
def test_versions_are_frozen_and_notes_are_separate(tmp_path, dataset, histories, disk):
    path = tmp_path / "journal.sqlite3" if disk else None
    book = Journal(path)
    snap = sample(dataset, histories)
    key = book.add(snap)
    initial = snap.projections["Base"]["eps"]
    snap.projections["Base"]["eps"] = 1
    book.annotate("4732", key, "業績 review")
    with pytest.raises(KeyError):
        book.annotate("3064", key, "other company")
    later = book.add(sample(dataset, histories, prior=False))
    book.add(sample(dataset, histories, "3064"))
    restored = Journal(path) if disk else book
    assert len(restored.records("3064")) == 1
    rows = restored.records("4732")
    assert [r[0] for r in rows] == [later, key]
    assert rows[1][1].projections["Base"]["eps"] == initial
    assert rows[1][2] == "業績 review"
    assert not rows[0][2]


def test_csv_reconciles_and_pending_results_stay_blank(dataset, histories):
    current = sample(dataset, histories, prior=False)
    earlier = sample(dataset, histories)
    log = log_table(dataset, histories["4732"], [(2, current, ""), (1, earlier, "=SUM(2,3)")])
    assert len(log) == 6
    assert log["Original selection"].sum() == 2
    assert log.iloc[:3]["Gap EPS (JPY)"].isna().all()
    base = log.iloc[4]
    assert base["Gap Net margin (pp)"] == pytest.approx(100 * (41360 / 113854 - 0.36))
    assert base["Gap EPS (JPY)"] == pytest.approx(88.78 - 104021 * 1.06 * 0.36 / 478.489178)
    assert "'=SUM(2,3)" in csv_bytes(log).decode("utf-8-sig")


def test_revisions_compare_like_cases_and_skip_unrelated_years(dataset, histories):
    first = sample(dataset, histories)
    other = sample(dataset, histories, prior=False)
    revised = sample(dataset, histories)
    revised.projections["Base"]["eps"] -= 2.50
    revised.workspace["sensitivity_case"] = "Bull"
    records = [(3, revised, ""), (2, other, ""), (1, first, "")]
    changes = log_table(dataset, histories["4732"], records)
    assert changes["EPS revision (JPY)"].iloc[:3].tolist() == [0, -2.5, 0]
    assert changes["Prior record"].iloc[:3].eq(1).all()
    assert changes["EPS revision (JPY)"].iloc[3:].isna().all()


def test_brief_escapes_free_text_and_retains_sources(dataset, histories):
    snap = sample(dataset, histories)
    snap.workspace["notes"]["thesis"] = '<img src="injected">'
    result = compare(dataset, histories["4732"], snap, "Base")
    html = document(
        panel(dataset, snap, result, "Base", "<script>bad()</script>", example=True), "A&B"
    ).decode()
    assert "<img" not in html and "<script>" not in html
    assert "&lt;script&gt;" in html and "A&amp;B" in html
    assert "Historical example" in html and "¥88.78" in html
    assert dataset.sources["uss-2026"]["url"] in html and "PDF p. 3" in html
    assert "What moved EPS" in html and "¥82.96" in html
    pending = sample(dataset, histories, prior=False)
    review = compare(dataset, histories["4732"], pending, "Base")
    page = panel(dataset, pending, review, "Base")
    assert "Awaiting results" in page and "What moved EPS" not in page
    assert "Reported EPS" not in page
