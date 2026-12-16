from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


def _switch(at, view):
    at.radio(key="view").set_value(view).run()
    assert not at.exception


def _input(at, label):
    return next(widget for widget in at.number_input if widget.label == label)


def test_company_switch_and_reset_preserve_independent_edits():
    at = AppTest.from_file(str(APP)).run()
    assert not at.exception
    assert len(at.get("plotly_chart")) == 1
    _switch(at, "Scenario lab")
    uss_growth = _input(at, "Revenue growth (%)").value
    chart_before = at.get("plotly_chart")[0].proto.spec
    _input(at, "Revenue growth (%)").set_value(17.5).run()
    assert not at.exception
    assert at.get("plotly_chart")[0].proto.spec != chart_before
    assert any("133,778.45" in node.proto.body for node in at.get("html"))
    at.selectbox(key="company").set_value("3064").run()
    assert not at.exception
    assert _input(at, "Revenue growth (%)").value == 13
    _input(at, "Revenue growth (%)").set_value(22.0).run()
    _switch(at, "Company research")
    at.text_area[0].set_value("Edited MonotaRO thesis").run()
    _switch(at, "Scenario lab")
    assert _input(at, "Revenue growth (%)").value == 22
    at.selectbox(key="company").set_value("4732").run()
    assert _input(at, "Revenue growth (%)").value == 17.5
    at.button(key="reset_4732").click().run()
    assert not at.exception
    assert _input(at, "Revenue growth (%)").value == uss_growth
    at.selectbox(key="company").set_value("3064").run()
    assert _input(at, "Revenue growth (%)").value == 22
    _switch(at, "Company research")
    assert at.text_area[0].value == "Edited MonotaRO thesis"
    _switch(at, "Sources & methodology")
    assert len(at.dataframe) == 2
    assert at.dataframe[1].value["Reconciliation"].eq("Within rounding tolerance").all()


def test_record_compare_reopen_and_copy_into_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("JER_FORECAST_DB", str(tmp_path / "journal.sqlite3"))
    at = AppTest.from_file(str(APP), default_timeout=15).run()
    _switch(at, "Forecast tracker")
    assert at.selectbox(key="record_4732").value == 0
    _switch(at, "Scenario lab")
    _input(at, "Revenue growth (%)").set_value(8.5).run()
    at.button(key="capture_4732").click().run()
    assert not at.exception
    assert at.radio(key="view").value == "Forecast tracker"
    assert at.selectbox(key="record_4732").value == 1
    at.radio(key="compare_4732_1").set_value("Bear").run()
    assert any("Bear case" in node.proto.body for node in at.get("html"))
    at.text_area[0].set_value("Synthetic follow-up")
    next(b for b in at.button if b.label == "Save review note").click().run()
    assert not at.exception
    fresh = AppTest.from_file(str(APP), default_timeout=15).run()
    _switch(fresh, "Forecast tracker")
    assert fresh.selectbox(key="record_4732").value == 1
    assert any("Synthetic follow-up" in node.proto.body for node in fresh.get("html"))
    fresh.button(key="copy_4732_1").click().run()
    assert not fresh.exception
    assert _input(fresh, "Revenue growth (%)").value == 8.5
    _switch(fresh, "Forecast tracker")
    fresh.selectbox(key="company").set_value("3064").run()
    assert fresh.selectbox(key="record_3064").value == 0
    assert not fresh.exception


def test_dcf_case_persistence_validation_and_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("JER_EDINET_DB", str(tmp_path / "imports.sqlite3"))
    at = AppTest.from_file(str(APP), default_timeout=10).run()
    _switch(at, "Discounted cash flow")
    assert any("1,646.84" in node.proto.body for node in at.get("html"))
    _input(at, "WACC (%)").set_value(1.5).run()
    assert at.warning and not at.exception
    _input(at, "WACC (%)").set_value(10.0).run()
    at.radio(key="dcf_case_4732").set_value("Bull").run()
    assert _input(at, "WACC (%)").value == 8
    at.radio(key="dcf_case_4732").set_value("Base").run()
    assert _input(at, "WACC (%)").value == 10
    at.selectbox(key="company").set_value("3064").run()
    assert _input(at, "Sales growth (%)").value == 13
    at.selectbox(key="company").set_value("4732").run()
    assert _input(at, "WACC (%)").value == 10
    next(b for b in at.button if b.label == "Reset case").click().run()
    assert not at.exception
    assert _input(at, "WACC (%)").value == 8


def test_peer_selection_and_manual_prices(tmp_path, monkeypatch):
    monkeypatch.setenv("JER_EDINET_DB", str(tmp_path / "imports.sqlite3"))
    at = AppTest.from_file(str(APP), default_timeout=10).run()
    _switch(at, "Peer comparison")
    assert at.multiselect(key="peers_4732").value == ["3964"]
    at.text_input[0].set_value("QA price <source>").run()
    _input(at, "3964 · Price (JPY)").set_value(1298.5).run()
    assert any(
        "10.00" in node.proto.body and "&lt;source&gt;" in node.proto.body
        for node in at.get("html")
    )
    at.multiselect(key="peers_4732").set_value(["3964", "9830", "3064"]).run()
    assert not at.exception
    at.selectbox(key="company").set_value("3064").run()
    assert at.multiselect(key="peers_3064").value == ["9830"]
    assert not at.exception
    _switch(at, "EDINET imports")
    assert at.get("file_uploader")
