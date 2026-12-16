"""Read a narrow set of EDINET annual XBRL facts into a separate, append-only inbox."""

import hashlib
import io
import json
import re
import sqlite3
import zipfile
import zlib
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import iterparse

from research.peers import Annual

LIMIT = 32 * 1024 * 1024
X = "{http://www.xbrl.org/2003/instance}"
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
STANDARD = re.compile(
    r"\{http://disclosure\.edinet-fsa\.go\.jp/taxonomy/(jpdei|jpcrp|jppfs)/\d{4}-\d\d-\d\d/\1_cor\}(\w+)"
)
CURRENT = "CurrentYearDuration"
PRIOR = "Prior1YearDuration"
SALES = (
    "NetSales",
    "NetSalesSummaryOfBusinessResults",
    "OperatingRevenue",
    "OperatingRevenueSummaryOfBusinessResults",
)
PROFIT = (
    "ProfitLossAttributableToOwnersOfParent",
    "ProfitLossAttributableToOwnersOfParentSummaryOfBusinessResults",
)
CFO = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesSummaryOfBusinessResults",
)
EPS = ("BasicEarningsLossPerShareSummaryOfBusinessResults",)


@dataclass(frozen=True)
class Filing:
    annual: Annual
    start: str
    issuer: str
    digest: str
    tags: dict[str, str]
    doc_id: str = ""


def _instance(raw):
    if not raw or len(raw) > LIMIT:
        raise ValueError("Choose a nonempty file up to 32 MiB.")
    if not raw.startswith(b"PK"):
        return raw
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        matches = [
            m
            for m in archive.infolist()
            if re.fullmatch(r"XBRL/PublicDoc/jpcrp030000-asr-[^/]+\.xbrl", m.filename)
        ]
        if len(matches) != 1 or matches[0].file_size > LIMIT:
            raise ValueError("Expected one annual PublicDoc XBRL instance up to 32 MiB.")
        with archive.open(matches[0]) as stream:
            return stream.read(LIMIT + 1)


def _one(values, label):
    if len(values) > 1:
        raise ValueError(f"Conflicting values for {label}.")
    return next(iter(values), None)


def _read(xml):
    namespaces = {}
    parser = iterparse(io.BytesIO(xml), events=("start-ns", "start"), forbid_dtd=True)
    count = 0
    for event, item in parser:
        if event == "start":
            count += 1
            if count > 200000:
                raise ValueError("Too many XML elements.")
        elif item[0] in ("iso4217", "xbrli"):
            if item[0] in namespaces and namespaces[item[0]] != item[1]:
                raise ValueError("Conflicting unit namespaces.")
            namespaces[item[0]] = item[1]
    if namespaces != {"iso4217": "http://www.xbrl.org/2003/iso4217", "xbrli": X[1:-1]}:
        raise ValueError("Unexpected unit namespaces.")
    root = parser.root
    if root.tag != X + "xbrl":
        raise ValueError("Expected an XBRL instance.")
    units = {}
    contexts = {}
    facts = {}
    for el in root:
        key = el.get("id")
        if el.tag == X + "context":
            if key in contexts:
                raise ValueError("Duplicate XBRL context.")
            contexts[key] = el
        if el.tag == X + "unit":
            if key in units:
                raise ValueError("Duplicate XBRL unit.")
            units[key] = None
            if len(el) == 1 and el.findtext(X + "measure") == "iso4217:JPY":
                units[key] = "JPY"
            divide = el.find(X + "divide")
            if (
                divide is not None
                and divide.findtext(X + "unitNumerator/" + X + "measure") == "iso4217:JPY"
                and divide.findtext(X + "unitDenominator/" + X + "measure") == "xbrli:shares"
            ):
                units[key] = "EPS"
        match = STANDARD.fullmatch(el.tag)
        if match and el.get(NIL) not in ("true", "1") and el.text:
            facts.setdefault((el.get("contextRef"), match[2]), []).append(
                (el.text.strip(), el.get("unitRef"))
            )
    return contexts, units, facts


def _duration(context, issuer):
    if (
        context is None
        or context.find(".//" + X + "segment") is not None
        or context.find(X + "scenario") is not None
    ):
        raise ValueError("Missing or segmented annual context.")
    if context.findtext(X + "entity/" + X + "identifier") != issuer + "-000":
        raise ValueError("Annual context has a different issuer.")
    start = date.fromisoformat(context.findtext(X + "period/" + X + "startDate") or "")
    end = date.fromisoformat(context.findtext(X + "period/" + X + "endDate") or "")
    if not 360 <= (end - start).days + 1 <= 371:
        raise ValueError("Only full annual reporting periods are supported.")
    return start, end


def _parse(xml):
    contexts, units, facts = _read(xml)
    tags = {}

    def dei(name):
        return _one({s for s, _ in facts.get(("FilingDateInstant", name + "DEI"), [])}, name)

    def amount(metric, names, period=CURRENT):
        values = set()
        used = []
        for tag in names:
            for raw, unit in facts.get((period, tag), []):
                if units.get(unit) != ("EPS" if names == EPS else "JPY"):
                    raise ValueError(f"Unexpected currency or unit for {metric}.")
                if len(raw) > 40 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", raw):
                    raise ValueError(f"Invalid amount for {metric}.")
                number = float(raw)
                if not isfinite(number) or abs(number) > 1e20:
                    raise ValueError(f"Invalid amount for {metric}.")
                values.add(number if names == EPS else number / 1e6)
                used.append(tag)
        if used:
            tags[metric] = period + " / " + ", ".join(sorted(set(used)))
        return _one(values, metric)

    if (
        dei("AccountingStandards") != "Japan GAAP"
        or dei("TypeOfCurrentPeriod") != "FY"
        or dei("WhetherConsolidatedFinancialStatementsArePrepared") not in ("true", "1")
        or dei("AmendmentFlag") not in ("false", "0")
    ):
        raise ValueError("Expected original consolidated Japanese GAAP annual statements.")
    sec = dei("SecurityCode") or ""
    issuer = dei("EDINETCode") or ""
    name = dei("FilerNameInJapanese") or dei("FilerNameInEnglish")
    if (
        not re.fullmatch(r"[0-9A-Z]{4}0", sec)
        or not re.fullmatch(r"[EX]\d{5}", issuer)
        or not name
        or len(name) > 200
    ):
        raise ValueError("Missing or invalid issuer details.")
    start, end = _duration(contexts.get(CURRENT), issuer)
    if (start.isoformat(), end.isoformat()) != (
        dei("CurrentFiscalYearStartDate"),
        dei("CurrentFiscalYearEndDate"),
    ):
        raise ValueError("Current period differs from the declared fiscal year.")
    filed = date.fromisoformat(
        contexts["FilingDateInstant"].findtext(X + "period/" + X + "instant") or ""
    )
    if filed < end:
        raise ValueError("Filing date precedes fiscal year-end.")
    sales = amount("Revenue", SALES)
    op = amount("Operating profit", ("OperatingIncome",))
    if not sales or sales <= 0 or op is None:
        raise ValueError("Missing positive revenue or operating income in supported tags.")
    growth = None
    if PRIOR in contexts:
        _, last = _duration(contexts[PRIOR], issuer)
        if last + timedelta(days=1) == start:
            previous = amount("Prior revenue", SALES, PRIOR)
            if previous and previous > 0:
                growth = sales / previous - 1
    digest = hashlib.sha256(xml).hexdigest()
    annual = Annual(
        sec[:4],
        name,
        end.isoformat(),
        filed.isoformat(),
        sales,
        growth,
        op,
        amount("Attributable profit", PROFIT),
        amount("Basic EPS", EPS),
        amount("Operating cash flow", CFO),
        "As filed, check subsequent splits",
        "",
        "Uploaded XBRL · unverified · " + digest[:12],
    )
    return Filing(annual, start.isoformat(), issuer, digest, tags)


def parse_filing(raw: bytes) -> Filing:
    try:
        return _parse(_instance(raw))
    except (
        ParseError,
        LookupError,
        OverflowError,
        RuntimeError,
        zipfile.BadZipFile,
        EOFError,
        zlib.error,
        OSError,
    ) as exc:
        raise ValueError("Cannot read this annual XBRL or ZIP file.") from exc


class FilingStore:
    """A local file for the launcher, isolated session memory for a shared server."""

    def __init__(self, path: Path | None):
        self.path = path
        self.memory = {}
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path)) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS filings (digest TEXT PRIMARY KEY, doc_id TEXT UNIQUE, payload TEXT NOT NULL)"
                )

    def add(self, filing: Filing) -> bool:
        if not self.path:
            if filing.digest in self.memory or (filing.doc_id and self.has_doc(filing.doc_id)):
                return False
            self.memory[filing.digest] = filing
            return True
        with closing(sqlite3.connect(self.path)) as db, db:
            return (
                db.execute(
                    "INSERT OR IGNORE INTO filings VALUES (?,?,?)",
                    (
                        filing.digest,
                        filing.doc_id or None,
                        json.dumps(asdict(filing), allow_nan=False),
                    ),
                ).rowcount
                == 1
            )

    def has_doc(self, doc):
        if not self.path:
            return any(f.doc_id == doc for f in self.memory.values())
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT 1 FROM filings WHERE doc_id=?", (doc,)).fetchone() is not None

    def all(self) -> list[Filing]:
        if not self.path:
            return list(reversed(self.memory.values()))
        with closing(sqlite3.connect(self.path)) as db:
            records = []
            for (payload,) in db.execute("SELECT payload FROM filings ORDER BY rowid DESC"):
                data = json.loads(payload)
                records.append(Filing(annual=Annual(**data.pop("annual")), **data))
            return records
