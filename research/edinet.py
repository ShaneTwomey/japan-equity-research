"""Import annual EDINET filings for a watchlist. Run with python -m research.edinet."""

import argparse
import json
import os
import re
import sqlite3
import time
from dataclasses import replace
from datetime import date, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from research.analysis import tokyo_today
from research.filings import LIMIT, FilingStore, parse_filing

BASE = "https://api.edinet-fsa.go.jp/api/v2/documents"
DOC = r"[A-Z0-9]{8}"
WATCHLIST = ("4732", "3064", "3964", "9830")


def library_path():
    if value := os.getenv("JER_EDINET_DB"):
        return Path(value)
    if journal := os.getenv("JER_FORECAST_DB"):
        return Path(journal).with_suffix(".filings.sqlite3")
    return None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    def __init__(self, key):
        if not key.strip():
            raise ValueError("Set EDINET_API_KEY or enter the API key in the local app.")
        self._key = key.strip()
        self.opener = build_opener(_NoRedirect())
        self.next_request = 0

    def _get(self, path, **params):
        # EDINET requires the subscription key in the query. Never log or surface request URLs.
        query = urlencode({**params, "Subscription-Key": self._key})
        time.sleep(max(0, self.next_request - time.monotonic()))
        try:
            with self.opener.open(f"{BASE}{path}?{query}", timeout=30) as response:
                payload = response.read(LIMIT + 1)
        except HTTPError as error:
            raise ValueError(
                f"EDINET returned HTTP {error.code}. Check the key, date and request limits."
            ) from None
        except (OSError, HTTPException):
            raise ValueError("EDINET connection failed. Check the network and retry.") from None
        finally:
            self.next_request = time.monotonic() + 1
        if len(payload) > LIMIT:
            raise ValueError("EDINET response exceeds 32 MiB.")
        return payload

    def listing(self, day):
        raw = self._get(".json", date=day.isoformat(), type=2)
        try:
            data = json.loads(raw.decode("utf-8-sig"))
            results = data["results"]
            if (
                str(data["metadata"]["status"]) == "200"
                and isinstance(results, list)
                and all(isinstance(r, dict) for r in results)
            ):
                return results
        except (KeyError, ValueError, TypeError):
            pass
        raise ValueError("EDINET listing unavailable. Check your API key and filing date.")

    def download(self, doc):
        if not re.fullmatch(DOC, doc):
            raise ValueError("Invalid EDINET document ID.")
        data = self._get("/" + doc, type=1)
        if not data.startswith(b"PK"):
            raise ValueError("EDINET did not return a filing ZIP. Check document availability.")
        return data


def validate_codes(codes):
    if not 1 <= len(codes) <= 20 or any(not re.fullmatch(r"[0-9A-Z]{4}", code) for code in codes):
        raise ValueError("Enter 1 to 20 four-character securities codes.")


def sync(client, store, codes, start, end):
    if not 0 <= (end - start).days < 31 or end > tokyo_today():
        raise ValueError("Select 1 to 31 filing days ending no later than today in Tokyo.")
    validate_codes(codes)
    wanted = {code + "0" for code in codes}
    seen = set()
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        matches = 0
        for item in client.listing(day):
            doc = item.get("docID")
            if (
                item.get("secCode") not in wanted
                or item.get("docTypeCode") not in ("120", "130")
                or item.get("withdrawalStatus") != "0"
                or item.get("disclosureStatus") != "0"
                or item.get("legalStatus") not in ("1", "2")
                or not isinstance(doc, str)
                or not re.fullmatch(DOC, doc)
                or doc in seen
            ):
                continue
            matches += 1
            seen.add(doc)
            prefix = f"{day} · {item['secCode'][:4]} · {doc}"
            if item["docTypeCode"] == "130":
                yield f"{prefix} · Amendment requires manual review."
                continue
            if item.get("xbrlFlag") != "1":
                yield f"{prefix} · No XBRL available."
                continue
            if store.has_doc(doc):
                yield f"{prefix} · Already imported."
                continue
            try:
                filing = parse_filing(client.download(doc))
                a = filing.annual
                submitted = (item.get("submitDateTime") or "")[:10]
                if (a.code + "0", filing.issuer, filing.start, a.end, a.published) != (
                    item["secCode"],
                    item.get("edinetCode"),
                    item.get("periodStart"),
                    item.get("periodEnd"),
                    submitted,
                ):
                    raise ValueError("Document metadata mismatch.")
                source = replace(
                    a,
                    source="https://disclosure2.edinet-fsa.go.jp/",
                    locator=f"EDINET {doc} · PublicDoc XBRL",
                )
                added = store.add(replace(filing, annual=source, doc_id=doc))
            except ValueError as exc:
                yield f"{prefix} · Skipped. {exc}"
                continue
            yield f"{prefix} · " + ("Imported." if added else "Already imported.")
        if not matches:
            yield f"{day} · No matching annual filings."


def main():
    yesterday = tokyo_today() - timedelta(days=1)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=yesterday,
        help="First filing date, defaults to yesterday in Tokyo",
    )
    parser.add_argument("--through", type=date.fromisoformat, help="Last filing date, inclusive")
    parser.add_argument("--codes", nargs="+", default=WATCHLIST)
    parser.add_argument("--db", type=Path, default=library_path())
    args = parser.parse_args()
    path = args.db
    if not path:
        from run_local import default_journal

        path = default_journal().with_suffix(".filings.sqlite3")
    try:
        client = Client(os.getenv("EDINET_API_KEY", ""))
        failures = False
        for message in sync(
            client, FilingStore(path), args.codes, args.date, args.through or args.date
        ):
            print(message)
            failures |= "Skipped." in message
        return int(failures)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
