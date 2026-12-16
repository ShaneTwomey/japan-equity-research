"""Review imports without changing the annual ledger or historical forecast scores."""

import json
import os
import sqlite3
import time
from dataclasses import asdict
from datetime import timedelta

import pandas as pd
import streamlit as st

from research.analysis import tokyo_today
from research.edinet import WATCHLIST, Client, library_path, sync, validate_codes
from research.filings import FilingStore, parse_filing
from research.ui import download, heading, ledger, number


def _library():
    if "filing_store" not in st.session_state:
        st.session_state.filing_store = FilingStore(library_path())
    return st.session_state.filing_store


def imported():
    try:
        return _library().all()
    except (sqlite3.Error, OSError, ValueError):
        st.warning("Could not open the local filing library. Check its path and permissions.")
        return []


def label(filing):
    a = filing.annual
    return f"{a.code} · {a.name} · {a.end} · {filing.doc_id or 'Upload ' + filing.digest[:8]}"


@st.fragment(run_every=3600)
def daily_check():
    """Follow the watchlist across pages for the lifetime of this local session."""
    job = st.session_state.get("daily_edinet")
    if not job or os.getenv("JER_LOCAL_APP") != "1":
        return
    last_day = tokyo_today() - timedelta(days=1)
    if job["through"] < last_day and time.monotonic() >= job.get("retry_after", 0):
        first = max(job["through"] + timedelta(days=1), last_day - timedelta(days=30))
        try:
            with st.spinner("Checking EDINET for new annual reports…"):
                log = list(sync(job["client"], _library(), job["codes"], first, last_day))
            job.update(through=last_day, log=log, error=None)
        except (ValueError, sqlite3.Error, OSError) as exc:
            job["error"] = str(exc)[:300]
            job["retry_after"] = time.monotonic() + 3600
            st.warning("Daily EDINET check failed. Review the connection in EDINET imports.")
            return
        st.rerun()


def _fetch():
    if os.getenv("JER_LOCAL_APP") != "1":
        st.info(
            "Start the private app with python run_local.py to enable API imports. File uploads work here."
        )
        return
    today = tokyo_today()
    with st.form("edinet_query"):
        key = os.getenv("EDINET_API_KEY")
        if key:
            st.caption("Using the EDINET_API_KEY environment variable.")
        else:
            key = st.text_input(
                "EDINET API key",
                type="password",
                help="Sent only to EDINET. The local library never stores your key.",
            )
        left, right = st.columns(2)
        start = left.date_input("First filing date", today - timedelta(days=6), max_value=today)
        end = right.date_input("Last filing date", today, max_value=today)
        codes = st.text_input(
            "Securities codes", ", ".join(WATCHLIST), help="Up to 20 four-character codes."
        )
        st.caption(
            "Search up to 31 days by filing date in Japan. Annual reports may be filed months after the fiscal year ends."
        )
        run = st.form_submit_button("Import annual filings", type="primary")
        if "daily_edinet" not in st.session_state:
            st.caption(
                "Daily checks use the codes above and start with yesterday in Tokyo. Keep this session open. The date range applies only to one-time imports."
            )
            daily = st.form_submit_button("Start daily checks")
        else:
            daily = False
    watch = list(dict.fromkeys(codes.upper().replace(",", " ").split()))
    if daily:
        validate_codes(watch)
        st.session_state.daily_edinet = dict(
            client=Client(key), codes=watch, through=today - timedelta(days=2), log=[], error=None
        )
        st.rerun()
    if job := st.session_state.get("daily_edinet"):
        st.caption("Daily checks active in this session · " + ", ".join(job["codes"]))
        if job["error"]:
            st.text(job["error"])
        if job["log"]:
            st.text("\n".join(job["log"]))
        if st.button("Stop daily checks"):
            del st.session_state.daily_edinet
            st.rerun()
    if run:
        log = []
        with st.spinner("Checking EDINET for matching filings…"):
            try:
                for result in sync(Client(key), _library(), watch, start, end):
                    log.append(result)
            finally:
                if log:
                    st.text("\n".join(log))
    st.caption(
        "[EDINET access and registration](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/WZEK0090_001.html) · [API specification](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/download/ESE140206.pdf)"
    )


def _upload():
    file = st.file_uploader(
        "Annual filing from EDINET",
        type=["zip", "xbrl"],
        help="Choose a type 1 ZIP or the annual XBRL instance inside XBRL/PublicDoc.",
    )
    if file is not None and st.button("Import file", type="primary"):
        filing = parse_filing(file.getvalue())
        if _library().add(filing):
            st.success("Added to the filing library. Review the figures below.")
        else:
            st.info("This document is already in the library.")


def _review(filing, histories):
    a = filing.annual
    st.caption(
        f"Fiscal year {filing.start} to {a.end} · Filed {a.published} · Issuer {filing.issuer} · {a.locator}"
    )
    history = histories.get(a.code)
    match = None
    if history is not None:
        period = history[(history["end"] == a.end) & (history["start"] == filing.start)]
        if not period.empty:
            match = period.iloc[-1]
    lines = []
    for field, metric, value in [
        ("revenue", "Revenue", a.revenue),
        ("operating_profit", "Operating profit", a.operating_profit),
        ("attributable_profit", "Attributable profit", a.profit),
        ("operating_cash_flow", "Operating cash flow", a.cfo),
    ]:
        reviewed = match[field] if match is not None else None
        gap = value - reviewed if value is not None and reviewed is not None else None
        lines.append([metric, number(value), number(reviewed), number(gap, signed=True)])
    ledger(["JPYm", "Filed", "Bundled", "Difference"], lines)
    st.caption(
        "Basic EPS as filed · "
        + (f"¥{a.eps:,.2f}" if a.eps is not None else "Unavailable")
        + " · Confirm splits before comparing per-share figures."
    )
    if match is None:
        st.caption("No matching annual window in the reviewed ledger.")
    with st.expander("XBRL facts and document fingerprint"):
        st.dataframe(
            pd.DataFrame(filing.tags.items(), columns=["Metric", "Context / XBRL tags"]),
            hide_index=True,
        )
        st.code("SHA-256 · " + filing.digest, language=None, wrap_lines=True)
    download(
        "Download filing JSON",
        json.dumps(asdict(filing), ensure_ascii=False, indent=2).encode(),
        a.code,
        a.end + "-filing.json",
        "application/json",
    )
    st.caption(
        "Select the filing in Discounted cash flow or Peer comparison to use its figures. The forecast tracker continues to use reviewed releases."
    )


def inbox(histories):
    heading(
        "EDINET imports",
        "Annual securities reports · Consolidated Japanese GAAP · Filing dates in Tokyo",
    )
    with st.container(border=True):
        search, upload = st.tabs(["Automatic import", "Upload ZIP or XBRL"])
        try:
            with search:
                _fetch()
            with upload:
                _upload()
        except ValueError as exc:
            st.error("Import stopped")
            st.text(str(exc)[:400])
        except (sqlite3.Error, OSError):
            st.error("Could not store the filing. Check the library path and free space.")
    filings = imported()
    st.subheader("Filing library", anchor=False)
    scope = "Saved locally" if library_path() else "This browser session only"
    noun = "document" if len(filings) == 1 else "documents"
    st.caption(f"{scope} · {len(filings)} {noun} · Separate from reviewed historical data")
    if filings:
        selected = st.selectbox("Inspect a filing", filings, format_func=label)
        _review(selected, histories)
    else:
        st.info(
            "Import an annual report to compare it with the reviewed figures and inspect the source tags."
        )
    st.caption(
        "Coverage includes original full-year reports with standard sales and operating income tags. Check amendments, subsequent withdrawals and issuer-specific tags directly in EDINET."
    )
