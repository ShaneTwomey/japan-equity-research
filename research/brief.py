"""Shared Streamlit preview and standalone, print-ready annual research brief."""

import asyncio
import sys
from datetime import datetime
from html import escape
from pathlib import Path

from research.data import Dataset
from research.model import SCENARIO_NAMES
from research.tracking import DRIVERS, METRICS, Review, Snapshot

STYLE = Path(__file__).with_name("brief.css").read_text(encoding="utf-8")


def _fmt(value, digits=2, signed=False):
    if value is None:
        return "—"
    if abs(value) < 0.5 * 10**-digits:
        value = 0
    if abs(value) >= 1e9:
        return f"{value:+.3g}" if signed else f"{value:.3g}"
    return ("+" if signed and value > 0 else "") + f"{value:,.{digits}f}"


def _stat(label, value):
    return f'<div class="jr-stat"><div class="jr-label">{label}</div><div class="jr-num">{value}</div></div>'


def _figures(snap, review, case):
    estimates = snap.projections
    selected = estimates[case]
    if review.actual:
        actual = review.actual["eps"]
        change = actual - selected["eps"]
        stats = [
            (f"{case} EPS", "¥" + _fmt(selected["eps"])),
            ("Reported EPS", "¥" + _fmt(actual)),
            ("EPS gap · JPY", _fmt(change, signed=True)),
        ]
        i = max(range(3), key=lambda i: abs(review.effects[i]))
        effect = review.effects[i]
        if abs(effect) < 0.005:
            deck = "Each individual driver moved EPS by less than ¥0.005."
        else:
            expected = snap.workspace["scenarios"][case]
            changes = (
                (review.actual["revenue"] - selected["revenue"], "Revenue", "¥", "m"),
                (100 * (review.actual["margin"] - expected["margin"]), "Net margin", "", " pp"),
                (review.actual["shares"] - expected["shares"], "Average shares", "", "m"),
            )
            gap, name, prefix, unit = changes[i]
            direction = "above" if gap > 0 else "below"
            impact = "raised" if effect > 0 else "lowered"
            deck = (
                f"{name} came in {prefix}{_fmt(abs(gap))}{unit} {direction} the {case} estimate. "
                f"This {impact} EPS by ¥{_fmt(abs(effect))}, the largest contribution to the gap."
            )
    else:
        stats = [
            ("Forecast EPS", "¥" + _fmt(selected["eps"])),
            ("Forward P/E", _fmt(snap.workspace["scenarios"][case]["pe"]) + "×"),
            ("Implied price", "¥" + _fmt(selected["price"]) if selected["price"] else "—"),
        ]
        if review.status == "Awaiting results":
            margin = snap.workspace["scenarios"][case]["margin"]
            deck = (
                f"The {case} case assumes a {_fmt(margin * 100)}% net margin on "
                f"¥{_fmt(selected['revenue'], 0)}m of revenue. The dataset has no results for this year yet."
            )
        else:
            deck = escape(review.reason)
    return (
        '<div class="jr-stats">'
        + "".join(_stat(*pair) for pair in stats)
        + f'</div><div class="jr-deck">{deck}</div>'
    )


def _matrix(snap, review, case):
    projections = {
        key: snap.workspace["scenarios"][key] | snap.projections[key] for key in SCENARIO_NAMES
    }
    rows = []
    fields = (
        ("Revenue · JPYm", "revenue", 0),
        ("Attributable margin", "margin", 2),
        ("Net profit · JPYm", "profit", 0),
        ("Avg. shares · m", "shares", 2),
        ("Basic EPS · JPY", "eps", 2),
        ("Forward P/E", "pe", 1),
        ("Implied price · JPY", "price", 2),
    )
    for label, field, digits in fields:
        scale = 100 if field == "margin" else 1
        unit = {"margin": "%", "pe": "×"}.get(field, "")
        cells = []
        for name in SCENARIO_NAMES:
            value = projections[name][field]
            text = _fmt(value * scale, digits) + unit if value is not None else "—"
            css = ' class="jr-case"' if case == name else ""
            cells.append(f"<td{css}>{text}</td>")
        if review.actual:
            if field in review.actual:
                actual = review.actual[field]
                gap = (actual - projections[case][field]) * scale
                suffix = " pp" if field == "margin" else ""
                cells.append(
                    f"<td>{_fmt(actual * scale, digits)}{unit}</td><td>{_fmt(gap, digits, True)}{suffix}</td>"
                )
            else:
                cells.append("<td>—</td><td>—</td>")
        css = ' class="jr-eps"' if field == "eps" else ""
        rows.append(f'<tr{css}><th scope="row">{label}</th>{"".join(cells)}</tr>')
    headers = ["Annual estimates", *SCENARIO_NAMES]
    if review.actual:
        headers.extend(["Reported", "Gap"])
    heads = "".join(f'<th scope="col">{title}</th>' for title in headers)
    return f'<div class="jr-scroll"><table><thead><tr>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _bridge(snap, review):
    if review.actual:
        values = list(zip(DRIVERS, review.effects, strict=True))
        title, unit = "What moved EPS", "Impact · JPY per share"
        caption = (
            "Revenue, margin and weighted-average shares replace the estimates in that order. "
            "Rounding reconciles the calculated figure to published EPS."
        )
    else:
        values = [(name, snap.projections[name]["eps"]) for name in SCENARIO_NAMES]
        title, unit = "Earnings scenarios", "Basic EPS · JPY per share"
        caption = "Each case uses its own growth, margin and weighted-average shares. No case probabilities are assigned."
    peak = max(abs(value) for _, value in values) or 1
    diverging = bool(review.actual) or any(value < 0 for _, value in values)
    bars = []
    for name, value in values:
        width = abs(value) / peak * (49 if diverging else 99)
        left = (50 if diverging else 0) - (width if value < 0 else 0)
        color = "neg" if value < 0 else ""
        background = "" if diverging else ' style="background:none"'
        text = _fmt(value, 3 if review.actual else 2, bool(review.actual))
        bars.append(f"""<div class="jr-bar-row"><div>{name}</div><div class="jr-track"{background}>
        <div class="jr-bar {color}" style="width:{width:.3f}%;left:{left:.3f}%"></div></div><div>{text}</div></div>""")
    return f"""<div class="jr-section"><div class="jr-row"><div class="jr-title">{title}</div>
    <div class="jr-muted">{unit}</div></div><div class="jr-bars">{"".join(bars)}</div>
    <div class="jr-muted">{caption}</div></div>"""


def _sources(dataset, snap, review):
    links = {}
    if snap.base_source in dataset.sources:
        links[snap.base_source] = [snap.base_locator.split(",")[0]]
    if review.actual:
        facts = dataset.facts
        actual = facts.loc[
            facts.code.eq(snap.code) & facts.end.eq(snap.target_end) & facts.metric.isin(METRICS)
        ]
        for item in actual.itertuples():
            links.setdefault(item.source_id, []).append(item.locator.split(",")[0])
    result = []
    for key, pages in links.items():
        source = dataset.sources[key]
        locators = ", ".join(dict.fromkeys(pages))
        result.append(
            f'<a href="{escape(source["url"])}" rel="noreferrer" target="_blank">{escape(key)}</a> '
            f"({escape(locators)})"
        )
    return " &nbsp;·&nbsp; ".join(result)


def _copy(label, text):
    return f'<div><div class="jr-title">{escape(label)}</div><div class="jr-copy">{escape(text or "—")}</div></div>'


def panel(dataset: Dataset, snap: Snapshot, review: Review, case: str, note="", *, example=False):
    company = dataset.companies[snap.code]
    data = snap.workspace
    selected = data["scenarios"][case]
    title = "Earnings review" if review.actual else "Earnings outlook"
    recorded = datetime.fromisoformat(snap.recorded).strftime("%d %b %Y · %H:%M JST")
    stamp = "Illustrative example" if example else f"Recorded {recorded}"
    timing = review.status
    if example:
        timing = "Historical example" if review.actual else "Illustrative outlook"
    published = (
        f"Release {review.published} · {escape(review.version)}"
        if review.published
        else "Annual results pending"
    )
    if review.status == "Review required":
        published = "Comparison withheld"
    legend = (
        f"Gap = reported less {case}. Margin gaps are in percentage points."
        if review.actual
        else "Implied price equals positive EPS times the assumed P/E."
    )
    note_block = f'<div class="jr-notes">{_copy("Review note", note)}</div>' if note else ""
    if not note and not review.actual:
        note_block = (
            f'<div class="jr-notes">{_copy("What to watch", data["notes"]["catalysts"])}</div>'
        )
    origin = data["notes_origin"]
    return f"""<style>{STYLE}</style><article class="jer-sheet">
    <div class="jr-row"><div class="jr-brand"><span class="jr-mark"></span>Japan Equity Research</div>
    <div class="jr-kicker">{title} &nbsp; / &nbsp; {escape(snap.code)}</div></div>
    <div class="jr-row jr-company-row"><div><div class="jr-company" role="heading" aria-level="1">{escape(company["name"])}</div>
    <div class="jr-muted">{escape(company["japanese_name"])} &nbsp; · &nbsp; {escape(company["industry"])}</div></div>
    <div class="jr-stamp"><div class="jr-label">{escape(timing)} · {case} case</div>
    <div>FY ending {snap.target_end}</div><div class="jr-muted">{published}</div></div></div>
    {_figures(snap, review, case)}
    <div class="jr-section"><div class="jr-row"><div class="jr-title">Forecast assumptions and results</div>
    <div class="jr-muted">Base FY {data["base_end"]} &nbsp; / &nbsp; Growth {_fmt(selected["growth"] * 100, 2, True)}%</div></div>
    {_matrix(snap, review, case)}
    <div class="jr-muted">{legend} JPYm = millions of yen.</div></div>
    {_bridge(snap, review)}
    <div class="jr-notes jr-columns">{_copy("Investment thesis", data["notes"]["thesis"])}
    {_copy("Key risks", data["notes"]["risks"])}</div>
    <div class="jr-notes">{_copy(f"{case} case rationale", selected["rationale"])}</div>
    {note_block}
    <div class="jr-footer">Issuer releases &nbsp; {_sources(dataset, snap, review)}<br>
    {escape(data["share_basis"])} &nbsp; · &nbsp; {escape(origin)} &nbsp; · &nbsp; Research assumptions only
    <div class="jr-row"><span>{stamp}</span><span>Original selection &nbsp; {snap.case} case</span></div></div>
    </article>"""


def document(body: str, title: str) -> bytes:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{escape(title)}</title><style>body{{margin:0;background:#edf1f4}}
    @media screen and (min-width:901px){{body{{padding:30px}}}}
    @media print{{body{{background:white}}}}</style></head><body>{body}</body></html>""".encode()


def to_pdf(html: bytes) -> bytes:
    """Print the same HTML locally without loading external resources."""
    # Streamlit uses a selector on Windows. Playwright needs a subprocess-capable
    # loop, so keep the renderer isolated without changing the server policy.
    factory = asyncio.ProactorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=factory) as runner:
        return runner.run(_render(html))


async def _render(html: bytes) -> bytes:
    from playwright.async_api import Error, async_playwright

    async with async_playwright() as engine:
        for channel in (None, "msedge", "chrome"):
            try:
                browser = await engine.chromium.launch(channel=channel)
                break
            except Error:
                continue
        else:
            raise RuntimeError("Install Chromium with python -m playwright install chromium.")
        try:
            page = await browser.new_page(offline=True, java_script_enabled=False)
            await page.set_content(html.decode())
            return await page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
        except Error as exc:
            raise RuntimeError("Cannot print the report in this browser.") from exc
        finally:
            await browser.close()
