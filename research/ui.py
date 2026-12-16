"""Shared display and research report controls."""

import hashlib
from html import escape

import pandas as pd
import streamlit as st

from research.brief import document, to_pdf

PLOT_CONFIG = {"displayModeBar": False, "responsive": True}


def show_plot(figure, key):
    st.plotly_chart(figure, theme=None, width="stretch", config=PLOT_CONFIG, key=key)


def grid_html(headings, rows):
    header = "".join(f'<th scope="col">{escape(title)}</th>' for title in headings)
    body = []
    for label, *values in rows:
        cells = "".join(
            f"<td>{escape(value)}</td>"
            if value is not None
            else '<td><abbr title="Unavailable">—</abbr></td>'
            for value in values
        )
        body.append(f'<tr><th scope="row">{escape(label)}</th>{cells}</tr>')
    return f"<table class='ledger'><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def ledger(headings, rows):
    st.html(f'<div class="ledger-wrap">{grid_html(headings, rows)}</div>')


def number(value, precision=2, suffix="", signed=False):
    if pd.isna(value):
        return None
    sign = "+" if signed and value > 0 else ""
    return f"{sign}{value:,.{precision}f}{suffix}"


def heading(title, subtitle):
    st.title(title, anchor=False)
    st.caption(subtitle)


def download(label, content, code, suffix, mime, **kwargs):
    st.download_button(
        label, content, file_name=f"{code}-{suffix}", mime=mime, on_click="ignore", **kwargs
    )


def exports(body, filename, csv, csv_label="Export history CSV", csv_name=None):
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
        csv_label,
        csv,
        file_name=csv_name or filename.split("-")[0] + "-forecasts.csv",
        mime="text/csv",
        disabled=not csv,
        on_click="ignore",
        width="stretch",
    )
