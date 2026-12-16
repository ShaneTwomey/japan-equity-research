"""Annual DCF and peer worksheets with matching printable reports."""

import hashlib
from dataclasses import asdict
from datetime import date
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from research.analysis import tokyo_today
from research.brief import STYLE
from research.edinet_ui import imported, label
from research.export import csv_bytes
from research.model import SCENARIO_NAMES
from research.peers import DEFAULT_PEER, compare_peers, universe
from research.ui import exports, grid_html, heading, number, show_plot
from research.valuation import Assumptions, dcf, sensitivity

EXTRA = """
.jer-sheet .jr-grid tbody tr:nth-child(3) td:nth-child(4),
.jer-sheet .jr-projection tr:nth-child(7),.jer-sheet .jr-comps tbody td:nth-child(2)
{background:#e5f3f0;color:#005b51;font-weight:700}
.jer-sheet .jr-company {overflow-wrap:anywhere}
@container (max-width:490px) {
.jer-sheet .jr-comps tr {grid-template-columns:repeat(var(--columns),minmax(0,1fr))!important}
}
@media print {
.jer-sheet .jr-section {margin-top:10px;padding-top:6px}
.jer-sheet .jr-company-row {margin:10px 0}
.jer-sheet .jr-footer {margin-top:10px}
.jer-sheet th,.jer-sheet td {padding:.32em .35em}
}
"""


def _sheet(title, company, stats, deck, sections, sources):
    items = "".join(
        f'<div class="jr-stat"><div class="jr-label">{escape(k)}</div><div class="jr-num">{escape(v)}</div></div>'
        for k, v in stats
    )
    return f"""<style>{STYLE}{EXTRA}</style><article class="jer-sheet">
    <div class="jr-row"><div class="jr-brand"><span class="jr-mark"></span>Japan Equity Research</div>
    <div class="jr-kicker">{escape(title)}</div></div>
    <div class="jr-row jr-company-row"><div class="jr-company">{escape(company.name)}</div>
    <div class="jr-stamp">{company.code} · FY ended {company.end}<div class="jr-muted">Consolidated Japanese GAAP</div></div></div>
    <div class="jr-stats">{items}</div><div class="jr-deck">{escape(deck)}</div>
    {sections}<div class="jr-footer">{sources}</div></article>"""


def _section(title, content, note="", css=""):
    return f"""<div class="jr-section {css}"><div class="jr-title">{escape(title)}</div>
        <div class="jr-scroll">{content}</div><div class="jr-muted">{escape(note)}</div></div>"""


def _source(a):
    text = escape(
        f"{a.code} · {a.name} · FY {a.end} · Published {a.published} · {a.locator} · {a.basis}"
    )
    return (
        f'<div><a href="{escape(a.source)}">{text}</a></div>' if a.source else f"<div>{text}</div>"
    )


def _dcf_report(company, a, v, case, basis):
    years = v.years
    headers = ["JPYm", *(f"FY {int(company.end[:4]) + i}" for i in range(1, 6))]
    lines = [
        [name, *(number(getattr(y, k), 1) for y in years)]
        for k, name in (
            ("revenue", "Revenue"),
            ("ebit", "Operating profit"),
            ("nopat", "After-tax EBIT"),
            ("depreciation", "+ D&A"),
            ("capex", "− Capital expenditure"),
            ("change_nwc", "− Change in working capital"),
            ("fcff", "Free cash flow to firm"),
            ("pv", "Discounted cash flow"),
        )
    ]
    forecast = _section(
        "Five-year forecast",
        grid_html(headers, lines),
        "All cash flows are discounted at each fiscal year-end. D&A includes depreciation and amortization.",
        "jr-projection",
    )
    grid = sensitivity(a)
    rates = sorted({r for r, g in grid})
    growth = sorted({g for r, g in grid})
    matrix = grid_html(
        ["WACC / growth", *(f"{g:.2%}" for g in growth)],
        [[f"{r:.2%}", *(number(grid[r, g]) for g in growth)] for r in rates],
    )
    table = _section(
        "Value per share · JPY",
        matrix,
        "The central cell uses the selected assumptions. Dashes mark invalid combinations.",
        "jr-grid",
    )
    pv = sum(y.pv for y in years)
    assumptions = (
        f"Sales base ¥{a.revenue:,.1f}m. Annual growth {a.growth:.2%}, EBIT margin {a.margin:.2%}, tax {a.tax:.2%}. "
        f"Capex {a.capex:.2%} and D&A {a.depreciation:.2%} of sales. Working capital {a.working_capital:.2%} of incremental sales. "
        f"WACC {a.wacc:.2%}, terminal growth {a.terminal_growth:.2%}, terminal ROIC {a.terminal_roic:.2%}. "
        f"Year six cash flow ¥{v.terminal_fcff:,.1f}m. Terminal reinvestment equals growth divided by ROIC. "
        f"Equity equals enterprise value less net debt (¥{a.net_debt:,.1f}m) and other claims (¥{a.other_claims:,.1f}m). "
        f"Share count {a.shares:,.6f}m. {basis}"
    )
    details = _section(
        "Assumptions and equity bridge", f'<div class="jr-copy">{escape(assumptions)}</div>'
    )
    deck = f"Present value of the first five years is ¥{pv:,.1f}m. The terminal period adds ¥{v.terminal_pv:,.1f}m"
    if v.enterprise > 0:
        deck += f" ({v.terminal_pv / v.enterprise:.1%} of enterprise value)"
    deck += ". Illustrative valuation at fiscal year-end."
    stats = [
        ("Value per share", f"¥{v.per_share:,.2f}"),
        ("Equity · JPYm", f"{v.equity:,.0f}"),
        ("Enterprise · JPYm", f"{v.enterprise:,.0f}"),
    ]
    return _sheet(
        "Discounted cash flow · " + case,
        company,
        stats,
        deck,
        forecast + table + details,
        _source(company)
        + '<a href="https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/fcff.html">NYU Stern · FCFF methodology</a>',
    )


def _assumptions(base, latest, case, growth, token):
    margin = 100 * base.operating_profit / base.revenue
    capex = 100 * latest.cash_capex / latest.revenue if latest is not None else 5.0
    debt = float(latest.net_debt) if latest is not None else None
    shares = float(latest.weighted_shares) if latest is not None else None
    drafts = st.session_state.setdefault("dcf_drafts", {})
    prefix = f"dcf_{token}_{case}"
    draft = drafts.setdefault(prefix, {})

    def field(col, name, default, lo=-1e9, hi=1e9, step=0.5, digits=2):
        val = col.number_input(
            name,
            float(lo),
            float(hi),
            value=draft.get(name, default),
            step=float(step),
            format=f"%.{digits}f",
            key=prefix + name,
        )
        draft[name] = val
        return val

    cols = st.columns(4)
    annual = field(cols[0], "Sales growth (%)", float(growth), -99.0, 10000.0)
    ebit = field(cols[1], "EBIT margin (%)", margin if 0 < margin <= 100 else None, 0.01, 100.0)
    wacc = field(cols[2], "WACC (%)", 8.0, 0.01, 100.0, 0.25)
    terminal = field(cols[3], "Terminal growth (%)", 1.5, 0, 30, 0.25)
    with st.expander("Reinvestment, tax and equity bridge", expanded=latest is None):
        st.caption(
            "Capex and depreciation use a percentage of sales. Working capital uses a percentage of the change in sales."
        )
        left, mid, right = st.columns(3)
        tax = field(left, "Tax rate (%)", 30.0, 0, 99)
        capital = field(mid, "Capex (%)", float(capex), 0, 200)
        da = field(right, "Depreciation & amortization (%)", 3.0, 0, 200)
        wc = field(left, "Working capital (%)", 10.0, -100, 200)
        roic = field(mid, "Terminal ROIC (%)", 12.0, 0.01, 200)
        claims = field(right, "Other claims (JPYm)", 0.0, 0, step=100)
        left, right = st.columns(2)
        debt = field(left, "Net debt (JPYm)", debt, step=100)
        shares = field(right, "Shares (millions)", shares, 0.000001, 1e6, 1, 6)
        st.caption(
            "Enter net cash as negative debt. Other claims can include non-controlling interests. Use diluted shares when available."
        )
        if st.button("Reset case", key=prefix + "reset"):
            draft.clear()
            for key in list(st.session_state):
                if key.startswith(prefix) and key != prefix + "reset":
                    del st.session_state[key]
            st.rerun()
    if ebit is None:
        st.info(
            "Supply a positive sustainable operating margin to model a profitable steady state."
        )
        return None
    if shares is None or debt is None:
        st.info("Enter net debt and shares from the same fiscal period to complete the valuation.")
        return None
    return Assumptions(
        base.revenue,
        annual / 100,
        ebit / 100,
        tax / 100,
        capital / 100,
        da / 100,
        wc / 100,
        wacc / 100,
        terminal / 100,
        roic / 100,
        debt,
        claims,
        shares,
    )


def valuation(dataset, histories, code):
    base = universe(dataset, histories)[code]
    latest = histories[code].iloc[-1]
    heading(
        "Discounted cash flow",
        "Five-year free cash flow to the firm · End-of-year discounting · JPY millions",
    )
    filings = imported()
    if filings:
        filing = st.selectbox(
            "Valuation base",
            [None, *filings],
            format_func=lambda f: label(f)
            if f
            else f"{base.code} · {base.name} · {base.end} · Reviewed",
            key="valuation_source_" + code,
        )
    else:
        filing = None
    if filing:
        base = filing.annual
        latest = None
        st.caption(
            "Imported figures are unreviewed. Verify the filing and enter the equity bridge manually."
        )
    token = filing.digest if filing else code
    with st.container(border=True):
        case = st.radio(
            "Assumption set", SCENARIO_NAMES, index=1, horizontal=True, key="dcf_case_" + token
        )
        if latest is not None:
            growth = st.session_state.books[code].scenarios[case].growth * 100
            st.caption(
                f"{base.name} · {base.end} · Each case starts with Scenario lab growth and the latest operating margin. DCF edits stay separate."
            )
        else:
            growth = {"Bear": -2.0, "Base": 3.0, "Bull": 8.0}[case]
            st.caption(
                f"Filed operating margin {base.operating_profit / base.revenue:.2%}. Set a positive sustainable margin for the model."
            )
        a = _assumptions(base, latest, case, max(-99.0, growth), token)
    if not a:
        return
    try:
        v = dcf(a)
    except ValueError as exc:
        st.warning(str(exc))
        return
    if v.equity <= 0 or v.terminal_pv > v.enterprise:
        st.warning(
            "The model depends on the terminal period to offset negative cash flows or claims. Review the inputs."
        )
    basis = "Analyst-entered bridge."
    if latest is not None:
        basis = (
            "Annual weighted-average share proxy."
            if a.shares == latest.weighted_shares
            else "Analyst-entered shares."
        )
    body = _dcf_report(base, a, v, case, basis)
    st.html(body)
    rows = []
    for i, y in enumerate(v.years, 1):
        rows.append(
            {
                "code": base.code,
                "period_end": base.end,
                "case": case,
                "year": i,
                **asdict(y),
                **{"base_" + k: val for k, val in asdict(a).items()},
                "terminal_fcff": v.terminal_fcff,
                "terminal_pv": v.terminal_pv,
                "enterprise": v.enterprise,
                "equity": v.equity,
                "JPY_per_share": v.per_share,
                "source": base.source,
                "locator": base.locator,
            }
        )
    filename = f"{base.code}-{base.end}-{case}-DCF"
    exports(body, filename, csv_bytes(pd.DataFrame(rows)), "Export model CSV", filename + ".csv")


def _peer_sheet(rows, frame, price_note):
    target = rows[0]
    op = frame.loc["Operating margin (%)"]
    stats = [
        ("Operating margin", f"{op[target.code]:.2f}%"),
        ("Peer median", f"{op['Peer median']:.2f}%"),
        ("Margin gap", f"{op['Gap']:+.2f} pp"),
    ]
    spread = (
        "Different fiscal ends can reflect different trading conditions."
        if len({r.end for r in rows}) > 1
        else "All periods have the same year-end."
    )
    deck = "Compared with " + ", ".join(f"{a.name} ({a.code})" for a in rows[1:]) + ". " + spread
    lines = [["Fiscal end", *(a.end[:7] for a in rows), None, None]]
    for metric, values in frame.iterrows():
        digits = 0 if "(JPYm)" in metric else 2
        lines.append([metric, *(number(v, digits, signed=k == "Gap") for k, v in values.items())])
    table = grid_html(["Annual results", *frame.columns], lines)
    section = _section(
        "Operating performance and valuation",
        f'<div style="--columns:{len(frame.columns)}">{table}</div>',
        "Gap is the selected company less the median of available peers. Rate gaps are in percentage points. P/E uses positive annual EPS only. "
        + price_note,
        "jr-comps",
    )
    return _sheet(
        "Peer comparison", target, stats, deck, section, "".join(_source(a) for a in rows)
    )


def _prices(rows, token):
    prices = {}
    with st.expander("Add reference prices for P/E"):
        st.caption(
            "Use closing prices from the same day and match the share basis in the report. Leave any unavailable prices blank."
        )
        earliest = max(date.fromisoformat(a.published) for a in rows)
        if earliest > tokyo_today():
            st.info("At least one release is dated in the future. Check your filing dates.")
            return {}, ""
        cols = st.columns(2)
        day = cols[0].date_input(
            "Price date",
            value=tokyo_today(),
            min_value=earliest,
            max_value=tokyo_today(),
            key=token + "date",
        )
        source = cols[1].text_input("Price source", key=token + "source", max_chars=150)
        for a in rows:
            p = st.number_input(
                f"{a.code} · Price (JPY)",
                value=None,
                min_value=0.01,
                max_value=1e9,
                step=1.0,
                key=token + a.code,
            )
            if p is not None:
                prices[a.code] = p
        if prices and not source.strip():
            st.info("Add the price source to include these prices in the comparison.")
            return {}, ""
    return (
        prices,
        f"Prices on {day} from {source.strip()}." if prices else "No reference prices supplied.",
    )


def peers(dataset, histories, code):
    companies = universe(dataset, histories)
    heading(
        "Peer comparison",
        "Consolidated annual results · Japanese GAAP · JPY millions unless indicated",
    )
    filings = imported()
    if filings:
        chosen = st.multiselect(
            "Include imported filings",
            filings,
            format_func=label,
            key="peer_filings_" + code,
            help="Select one filing per code. For an existing company this replaces the figures only in this view.",
        )
        if len({f.annual.code for f in chosen}) != len(chosen):
            st.warning("Choose just one filing per securities code.")
            return
        for f in chosen:
            companies[f.annual.code] = f.annual
        if chosen:
            st.caption(
                "This view includes unreviewed filing data. Check annual periods, amendments and share splits."
            )
    names = st.multiselect(
        "Compare " + companies[code].name + " with",
        [c for c in companies if c != code],
        default=[DEFAULT_PEER[code]],
        format_func=lambda c: f"{companies[c].name} · {c}",
        key="peers_" + code,
        max_selections=3,
        help="Choose up to three peers. Consider product mix and differences in year-end dates.",
    )
    if not names:
        st.info("Select at least one company for comparison.")
        return
    rows = [companies[k] for k in [code, *names]]
    token = "peer_prices_" + hashlib.sha256(repr(rows).encode()).hexdigest()
    prices, price_note = _prices(rows, token)
    frame = compare_peers(rows, prices)
    body = _peer_sheet(rows, frame, price_note)
    st.html(body)
    filename = f"{code}-{rows[0].end}-peers"
    export = frame.copy()
    for field in ["name", "end", "published", "source", "locator", "basis"]:
        export.loc[field] = [getattr(a, field) for a in rows] + [None, None]
    export.loc["Price source"] = [price_note if a.code in prices else None for a in rows] + [
        None,
        None,
    ]
    exports(
        body,
        filename,
        csv_bytes(export.rename_axis("Metric").reset_index()),
        "Export peers CSV",
        filename + ".csv",
    )
    st.subheader("Compare ratios", anchor=False)
    ratio = st.radio(
        "Metric",
        [
            "Operating margin (%)",
            "Sales growth (%)",
            "Net margin (%)",
            "Operating cash margin (%)",
            "Trailing P/E (×)",
        ],
        horizontal=True,
        label_visibility="collapsed",
    )
    values = frame.loc[ratio].drop(["Peer median", "Gap"]).dropna()
    if values.empty:
        st.caption("No available values. Add prices for trailing P/E or select another ratio.")
        return
    suffix = "×" if "P/E" in ratio else "%"
    chart = go.Figure(
        go.Bar(
            x=list(values),
            y=values.index.tolist(),
            orientation="h",
            marker_color=["#08776d" if c == code else "#637d95" for c in values.index],
            text=[f"{v:.2f}{suffix}" for v in values],
            textposition="auto",
            hoverinfo="skip",
        )
    )
    chart.update_layout(
        height=105 + 46 * len(values),
        plot_bgcolor="white",
        paper_bgcolor="white",
        margin=dict(l=20, t=20, b=35, r=20),
        font=dict(color="#16283a"),
        xaxis=dict(ticksuffix=suffix, gridcolor="#e3ebee", zerolinecolor="#93a3af"),
        yaxis=dict(
            type="category",
            autorange="reversed",
            automargin=True,
            tickvals=values.index.tolist(),
            ticktext=[escape(companies[c].name[:24]) for c in values.index],
        ),
    )
    show_plot(chart, "peers-ratio")
