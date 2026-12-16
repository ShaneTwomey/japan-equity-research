"""Streamlit controls for the annual forecast journal."""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

from research.analysis import analyze
from research.brief import document, panel, to_pdf
from research.export import csv_bytes
from research.model import SCENARIO_NAMES
from research.state import default_workspace, load_workspace, usable_bases
from research.tracking import Journal, capture, compare, log_table


def journal():
    if "forecast_journal" not in st.session_state:
        database = os.getenv("JER_FORECAST_DB")
        st.session_state.forecast_journal = Journal(Path(database) if database else None)
    return st.session_state.forecast_journal


def _open_lab():
    st.session_state.view = "Scenario lab"


def _copy_to_lab(snap, ends, basis):
    try:
        workspace = load_workspace(
            json.dumps(snap.workspace, ensure_ascii=False).encode(), snap.code, ends, basis
        )
    except ValueError as exc:
        st.session_state.draft_error = str(exc)
        return
    st.session_state.books[snap.code] = workspace
    st.session_state.revisions[snap.code] += 1
    st.session_state.reference_drafts.pop(snap.code, None)
    st.session_state.import_status.pop(snap.code, None)
    _open_lab()


def _save(dataset, code, history):
    state = st.session_state.books[code]
    snapshot = capture(dataset, analyze(dataset, history, state))
    try:
        key = journal().add(snapshot)
    except (sqlite3.Error, OSError):
        st.session_state.record_error = True
        return
    st.session_state[f"record_{code}"] = key
    st.session_state.view = "Forecast tracker"
    st.session_state.recorded = key


def record_controls(dataset, code, history, analysis):
    st.subheader("Track this forecast", anchor=False)
    persistent = bool(os.getenv("JER_FORECAST_DB"))
    where = "the local journal" if persistent else "this session only"
    st.caption(
        f"Save all three cases and your notes for {analysis.forecast_end} in {where}. "
        "Later edits create a new version when you record again."
    )
    st.button(
        "Record forecast",
        type="primary",
        key=f"capture_{code}",
        on_click=_save,
        args=(dataset, code, history),
    )
    if st.session_state.pop("record_error", False):
        st.error(
            "Could not write the journal. Check folder permissions or save your research JSON."
        )


def _exports(body, filename, csv):
    html = document(body, filename.replace("-", " "))
    signature = hashlib.sha256(html).hexdigest()
    pdf, web, spreadsheet = st.columns(3)
    with pdf:
        cached = st.session_state.get("last_brief", (None, None))
        if cached[0] != signature:
            if st.button("Prepare PDF", type="primary", width="stretch"):
                try:
                    with st.spinner("Typesetting the report…"):
                        st.session_state.last_brief = (signature, to_pdf(html))
                except (ImportError, RuntimeError, OSError) as exc:
                    st.warning(f"PDF rendering unavailable. Print the HTML report instead. {exc}")
                else:
                    st.rerun()
        else:
            st.download_button(
                "Download PDF",
                cached[1],
                file_name=filename + ".pdf",
                mime="application/pdf",
                type="primary",
                on_click="ignore",
                width="stretch",
            )
    web.download_button(
        "Download HTML",
        html,
        file_name=filename + ".html",
        mime="text/html",
        on_click="ignore",
        width="stretch",
    )
    spreadsheet.download_button(
        "Export history CSV",
        csv,
        file_name=filename.split("-")[0] + "-forecasts.csv",
        mime="text/csv",
        disabled=not csv,
        on_click="ignore",
        width="stretch",
    )


def tracker(dataset, code, history):
    st.title("Forecast tracker", anchor=False)
    try:
        book = journal()
        records = book.records(code)
    except (sqlite3.Error, OSError, ValueError):
        st.error("Cannot read the forecast journal. Check the database location and permissions.")
        return
    company = dataset.companies[code]
    label = "Local journal" if book.database else "Session only"
    st.caption(f"{company['name']} · {code}  /  {label}  /  {len(records)} recorded")
    if not book.database:
        st.info(
            "This session clears on reload. Run python run_local.py for a persistent, private journal."
        )
    if key := st.session_state.pop("recorded", None):
        st.success(f"Forecast #{key} saved with all three cases.")
    items = {key: (snap, note) for key, snap, note in records}
    options = {
        key: f"#{key} · FY {snap.target_end} · {snap.case} · {snap.recorded[:16].replace('T', ' ')} JST"
        for key, snap, _ in records
    }
    prior = usable_bases(history.iloc[:-1])
    if not prior.empty:
        example = default_workspace(code, company, prior)
        sample = capture(dataset, analyze(dataset, history, example))
        items[0] = sample, ""
        options[0] = f"Worked example · FY {sample.target_end}"
    if not items:
        st.info("Record your first forecast in Scenario lab.")
        st.button("Open scenario lab", on_click=_open_lab)
        return
    pick, action = st.columns([2.4, 1], vertical_alignment="bottom")
    record_key = f"record_{code}"
    if record_key not in st.session_state or st.session_state[record_key] not in items:
        st.session_state[record_key] = next(iter(items))
    key = pick.selectbox("Forecast", list(options), key=record_key, format_func=options.get)
    action.button("Open scenario lab", on_click=_open_lab, width="stretch")
    snap, note = items[key]
    case = st.radio(
        "Comparison case",
        SCENARIO_NAMES,
        horizontal=True,
        index=SCENARIO_NAMES.index(snap.case),
        key=f"compare_{code}_{key}",
    )
    review = compare(dataset, history, snap, case)
    if not key:
        st.caption("Historical example using illustrative assumptions. Excluded from your journal.")
    elif review.status == "Retrospective":
        st.caption("Recorded on or after publication. Treat this as a historical exercise.")
    log = log_table(dataset, history, records)
    if key:
        row = log.loc[log.Record.eq(key) & log.Case.eq(case)].iloc[0]
        if pd.notna(row["Prior record"]):
            st.caption(
                f"{case} EPS revision since forecast #{row['Prior record']} "
                f"for the same fiscal year · {row['EPS revision (JPY)']:+.2f} JPY per share"
            )
    if records:
        with st.expander("Forecast history"):
            fields = {
                "Record": "ID",
                "Forecast end": "Fiscal end",
                "Recorded (JST)": "Recorded (JST)",
                "Case": "Case",
                "Timing": "Status",
                "Forecast EPS (JPY)": "EPS forecast",
                "EPS revision (JPY)": "Revision",
                "Actual EPS (JPY)": "Reported",
                "Gap EPS (JPY)": "Gap (JPY)",
            }
            summary = (
                log.loc[log["Original selection"], list(fields)].rename(columns=fields).round(2)
            )
            summary["Recorded (JST)"] = summary["Recorded (JST)"].str[:16].str.replace("T", " ")
            st.dataframe(summary, hide_index=True, width="stretch")
            st.caption(
                "Rows show the originally selected case. Revisions compare that case with the prior "
                "forecast for the same period and share basis. The CSV includes all three cases."
            )
    if key:
        with st.expander("Edit review note"):
            if st.session_state.pop("review_saved", None) == key:
                st.success("Review note saved. The report now includes your latest note.")
            with st.form(f"review_{code}_{key}"):
                edited = st.text_area(
                    "What changed your view?",
                    value=note,
                    max_chars=1200,
                    help="This separate note appears on the report for all three cases.",
                )
                if st.form_submit_button("Save review note"):
                    try:
                        book.annotate(code, key, edited)
                    except (sqlite3.Error, OSError, KeyError):
                        st.error("Could not save the note. Your original forecast is unchanged.")
                    else:
                        st.session_state.review_saved = key
                        st.rerun()
    body = panel(dataset, snap, review, case, note, example=not key)
    suffix = f"record-{key}" if key else "example"
    _exports(
        body,
        f"{code}-{snap.target_end}-{case}-{suffix}",
        csv_bytes(log) if records else b"",
    )
    st.html(body)
    with st.expander("Reuse these assumptions"):
        st.caption(
            "Replace the current company draft with this forecast’s original inputs. "
            "Saved forecasts stay unchanged. The lab will use the current dataset."
        )
        st.button(
            "Copy to scenario lab",
            key=f"copy_{code}_{key}",
            on_click=_copy_to_lab,
            args=(snap, usable_bases(history)["end"].tolist(), company["share_basis"]),
        )
        if message := st.session_state.pop("draft_error", None):
            st.error(message)
        st.download_button(
            "Download original inputs",
            json.dumps(snap.workspace, ensure_ascii=False, indent=2).encode(),
            file_name=f"{code}-{snap.target_end}-{suffix}.json",
            mime="application/json",
            on_click="ignore",
        )
    with st.expander("How to read the comparison"):
        st.write(
            "The gap equals reported results minus the displayed scenario. Each comparison uses "
            "the same company, fiscal window and split basis. Dates are local Tokyo dates. "
            "Only a snapshot created before the release date qualifies as recorded before release. "
            "The timestamp comes from this computer. It is not independently certified."
        )
        st.caption(
            "Actuals come from bundled annual releases. Add a verified year and restart the app "
            "to refresh the comparisons. A missing or incompatible release leaves the gap blank."
        )
