import io
import zipfile
from datetime import date

import pytest

from research.edinet import Client, sync
from research.filings import FilingStore, parse_filing

DAY = date(2026, 6, 12)
META = dict(
    docID="S100TEST",
    secCode="47320",
    edinetCode="E00001",
    docTypeCode="120",
    periodStart="2025-04-01",
    periodEnd="2026-03-31",
    submitDateTime="2026-06-12 12:00",
    disclosureStatus="0",
    withdrawalStatus="0",
    legalStatus="1",
    xbrlFlag="1",
)


def fixture(extra=""):
    dei = dict(
        SecurityCodeDEI="47320",
        EDINETCodeDEI="E00001",
        FilerNameInJapaneseDEI="Test Co",
        AccountingStandardsDEI="Japan GAAP",
        WhetherConsolidatedFinancialStatementsArePreparedDEI="true",
        AmendmentFlagDEI="false",
        TypeOfCurrentPeriodDEI="FY",
        CurrentFiscalYearStartDateDEI="2025-04-01",
        CurrentFiscalYearEndDateDEI="2026-03-31",
    )
    facts = "".join(
        f'<d:{key} contextRef="FilingDateInstant">{value}</d:{key}>' for key, value in dei.items()
    )
    return f"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
        xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
        xmlns:d="http://disclosure.edinet-fsa.go.jp/taxonomy/jpdei/2013-08-31/jpdei_cor"
        xmlns:p="http://disclosure.edinet-fsa.go.jp/taxonomy/jppfs/2025-11-01/jppfs_cor">
    <xbrli:context id="CurrentYearDuration">
    <xbrli:entity><xbrli:identifier>E00001-000</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2025-04-01</xbrli:startDate><xbrli:endDate>2026-03-31</xbrli:endDate></xbrli:period></xbrli:context>
    <xbrli:context id="FilingDateInstant"><xbrli:period><xbrli:instant>2026-06-12</xbrli:instant></xbrli:period></xbrli:context>
    <xbrli:unit id="JPY"><xbrli:measure>iso4217:JPY</xbrli:measure></xbrli:unit>
    {facts}
    <p:NetSales contextRef="CurrentYearDuration" unitRef="JPY">200000000</p:NetSales>
    <p:OperatingIncome contextRef="CurrentYearDuration" unitRef="JPY">-5000000</p:OperatingIncome>
    <p:OperatingIncome contextRef="CurrentYearDuration_NonConsolidatedMember" unitRef="JPY">50000000</p:OperatingIncome>
    {extra}</xbrli:xbrl>""".encode()


def archive(data, folder="PublicDoc"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"XBRL/{folder}/jpcrp030000-asr-001_E00001.xbrl", data)
    return buf.getvalue()


def test_parse_and_persist_without_overwriting(tmp_path):
    path = tmp_path / "staged.sqlite3"
    store = FilingStore(path)
    filing = parse_filing(archive(fixture()))
    assert filing.annual.code == "4732" and filing.annual.revenue == 200
    assert filing.annual.operating_profit == -5 and filing.annual.cfo is None
    assert store.add(filing)
    assert not store.add(parse_filing(fixture()))
    assert FilingStore(path).all() == [filing]
    assert store.add(parse_filing(fixture().replace(b"200000000", b"220000000")))
    assert len(store.all()) == 2


@pytest.mark.parametrize(
    "data",
    [
        b"junk",
        b"<!DOCTYPE x>" + fixture(),
        archive(fixture(), "AuditDoc"),
        fixture().replace(b"Japan GAAP", b"IFRS"),
        fixture().replace(b"iso4217:JPY", b"iso4217:USD"),
        fixture().replace(b"200000000", b"NaN"),
        fixture().replace(b">false<", b">true<"),
        fixture().replace(b"2025-04-01", b"2025-12-01"),
        fixture().replace(b"2026-03-31", b"2026-03-30", 1),
        fixture().replace(b"</xbrli:entity>", b"<xbrli:segment/></xbrli:entity>"),
        fixture('<p:NetSales contextRef="CurrentYearDuration" unitRef="JPY">123</p:NetSales>'),
    ],
)
def test_invalid_filings_fail_closed(data):
    with pytest.raises(ValueError):
        parse_filing(data)


class MockClient:
    def __init__(self):
        self.calls = []

    def listing(self, day):
        assert day == DAY
        return [
            META,
            META,
            dict(META, secCode="11110"),
            dict(META, withdrawalStatus="1"),
            dict(META, docID="S100EDIT", docTypeCode="130"),
            dict(META, xbrlFlag="0"),
        ]

    def download(self, doc):
        self.calls.append(doc)
        return archive(fixture())


def test_sync_filters_checks_identity_and_skips_seen(tmp_path):
    client = MockClient()
    store = FilingStore(tmp_path / "filings.sqlite3")
    for _ in range(2):
        events = list(sync(client, store, ["4732"], DAY, DAY))
        assert any("amend" in msg.lower() for msg in events)
    assert client.calls == ["S100TEST"]
    assert store.all()[0].doc_id == "S100TEST"
    client.listing = lambda day: [dict(META, docID="S100FAKE", edinetCode="E99999")]
    assert "mismatch" in " ".join(sync(client, store, ["4732"], DAY, DAY)).lower()
    assert len(store.all()) == 1


def test_client_no_secret_leak_or_redirect(monkeypatch):
    client = Client("fake-test-key")

    def fail(*args, **kwargs):
        raise OSError("fake-test-key")

    monkeypatch.setattr(client.opener, "open", fail)
    with pytest.raises(ValueError) as error:
        client.listing(DAY)
    assert "fake-test-key" not in str(error.value)
    with pytest.raises(ValueError):
        client.download("../malformed")


def test_client_requests_and_errors(monkeypatch):
    import json
    from urllib.parse import parse_qs, urlsplit

    client = Client("abc+xyz")
    calls = []

    def get(url, timeout):
        path = urlsplit(url)
        assert path.scheme == "https" and path.netloc == "api.edinet-fsa.go.jp" and timeout == 30
        calls.append((path.path, parse_qs(path.query)))
        if len(calls) == 1:
            return io.BytesIO(
                json.dumps({"metadata": {"status": "200"}, "results": [META]}).encode()
            )
        if len(calls) == 2:
            return io.BytesIO(archive(fixture()))
        return io.BytesIO(b'{"statusCode":401,"message":"abc+xyz"}')

    monkeypatch.setattr(client.opener, "open", get)
    monkeypatch.setattr("research.edinet.time.sleep", lambda seconds: None)
    assert client.listing(DAY) == [META]
    assert parse_filing(client.download("S100TEST")).annual.code == "4732"
    assert calls == [
        (
            "/api/v2/documents.json",
            {"date": ["2026-06-12"], "type": ["2"], "Subscription-Key": ["abc+xyz"]},
        ),
        ("/api/v2/documents/S100TEST", {"type": ["1"], "Subscription-Key": ["abc+xyz"]}),
    ]
    with pytest.raises(ValueError, match="listing unavailable"):
        client.listing(DAY)
    with pytest.raises(ValueError, match="did not return"):
        client.download("S100TEST")


def test_daily_monitor_local_session_and_imported_valuation(monkeypatch, tmp_path):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    import research.edinet_ui as ui

    path = tmp_path / "imports.sqlite3"
    monkeypatch.setenv("JER_EDINET_DB", str(path))
    monkeypatch.setenv("JER_LOCAL_APP", "1")
    monkeypatch.setenv("EDINET_API_KEY", "test-only-key")
    monkeypatch.setattr(ui, "tokyo_today", lambda: date(2026, 6, 13))
    client = MockClient()
    monkeypatch.setattr(ui, "Client", lambda key: client)
    app = Path(__file__).parents[1] / "app.py"
    at = AppTest.from_file(str(app), default_timeout=10).run()
    at.radio(key="view").set_value("EDINET imports").run()
    next(b for b in at.button if b.label == "Start daily checks").click().run()
    assert not at.exception
    assert client.calls == ["S100TEST"] and b"test-only-key" not in path.read_bytes()
    at.run()
    assert client.calls == ["S100TEST"]
    next(b for b in at.button if b.label == "Stop daily checks").click().run()
    assert "daily_edinet" not in at.session_state
    at.radio(key="view").set_value("Discounted cash flow").run()
    filing = FilingStore(path).all()[0]
    at.selectbox(key="valuation_source_4732").set_value(filing).run()
    assert not at.exception
    assert any("positive sustainable" in item.value for item in at.info)
    for name, value in (
        ("EBIT margin (%)", 10.0),
        ("Net debt (JPYm)", -20.0),
        ("Shares (millions)", 5.0),
    ):
        next(w for w in at.number_input if w.label == name).set_value(value).run()
    assert not at.exception and any("S100TEST" in node.proto.body for node in at.get("html"))


def test_sync_limits_and_unsupported_records():
    store = FilingStore(None)
    client = MockClient()
    for codes, start in [([], DAY), (["../a"], DAY), (["4732"], date(2026, 4, 1))]:
        with pytest.raises(ValueError):
            list(sync(client, store, codes, start, DAY))
    client.listing = lambda day: [
        dict(META, **change)
        for change in [
            {"docTypeCode": "140"},
            {"disclosureStatus": "1"},
            {"withdrawalStatus": "1"},
            {"legalStatus": "0"},
            {"xbrlFlag": "0"},
        ]
    ]
    list(sync(client, store, ["4732"], DAY, DAY))
    assert not client.calls
