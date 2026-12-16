# Japanese Equity Research

An annual equity research workspace for Shane Twomey’s company research and stock pitches. It asks how a company makes money, how its financial results have changed, what drives earnings and valuation, and what would weaken the investment thesis.

| Company | Code | Business | Fiscal year ends bundled |
| --- | --- | --- | --- |
| USS Co., Ltd. | 4732 | Used-vehicle auctions, resale and recycling | 2022-03-31 through 2026-03-31 |
| MonotaRO Co., Ltd. | 3064 | Online distribution of indirect industrial materials | 2021-12-31 through 2025-12-31 |

Each period uses consolidated Japanese GAAP and the current-year column of an issuer release. The [source registry](data/sources.json) identifies documents and publication and retrieval dates. The [line-item ledger](data/facts.csv) preserves original values, units, PDF locators and adjustments. Source access was checked on 2026-11-17. USS ends in March and MonotaRO ends in December.

![Annual comparison for USS and MonotaRO](docs/screenshots/overview.png)

![USS assumptions, valuation and sensitivity](docs/screenshots/scenario-lab.png)

## Run locally

Use **64-bit Python 3.13**. The app was exercised with Python 3.13.15 on Windows. Installing packages requires access to PyPI or a local mirror. The research, valuation, file import and reporting tools work offline. Automatic downloads from EDINET require a connection and an EDINET API key.

From the repository root, on Windows PowerShell:

~~~powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe run_local.py
~~~

On macOS or Linux:

~~~bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python run_local.py
~~~

The launcher binds to this computer at [127.0.0.1:8516](http://127.0.0.1:8516/?view=tracker). For app use alone, install **requirements.txt**. PDF export uses Playwright Chromium, Edge or Chrome. To install the bundled browser, run `python -m playwright install chromium` with the virtual environment active. HTML downloads work independently.

## Import filings and value companies

1. Open [EDINET imports](http://127.0.0.1:8516/?view=edinet) to download annual reports for a watchlist, start daily checks or load an EDINET ZIP. Compare the filed amounts with the same annual period in the reviewed statements. Imported figures stay separate until you select them for analysis.
2. Open [Discounted cash flow](http://127.0.0.1:8516/?view=dcf) to model five years, adjust operating assumptions, reconcile enterprise and equity value, and test discount rates and terminal growth. The model starts with the latest reviewed release. Select an imported statement to model another annual period or company.
3. Open [Peer comparison](http://127.0.0.1:8516/?view=peers) to compare USS with Aucnet or MonotaRO with Trusco Nakayama. Pick up to three peers, including companies from imported statements. To see trailing P/E, provide dated prices and a source.
4. Both views export a printable PDF, standalone HTML and CSV. Edits to valuation inputs and peer selections are session drafts. Keep the exports to preserve your analysis.

See the [import and valuation guide](docs/valuation.md) for unattended operation, supported filings, methodology, limitations and issuer sources.

## Track annual forecasts

1. Open **Forecast tracker** for a worked example using the previous annual period. Switch between USS and MonotaRO or compare the Bear, Base and Bull cases. Examples stay out of the saved history.
2. In **Scenario lab**, select a base year and edit your assumptions. Edit the thesis and risk notes in **Company research**. Press **Record forecast** in Scenario lab to capture the inputs, all three modeled outcomes, original case and Tokyo timestamp. Each click creates a separate version.
3. **Forecast history** shows earnings per share (EPS) revisions for the same company, case, fiscal period, accounting basis and share basis. **Reuse these assumptions** copies the original inputs to a new working draft. **Edit review note** records your later interpretation separately.
4. Choose **Prepare PDF** and then **Download PDF**, or download the standalone HTML. Briefs include the scenario matrix, thesis, risks, rationale and issuer links. Longer notes can extend the report beyond one A4 page. **Export history CSV** includes all three cases and unrounded differences.

Actuals come from the [annual data files](docs/data-update.md). After adding a verified reporting year, restart the app. It matches records against the exact company and annual window. Missing results stay blank. Accounting or share changes, missing data and unexplained EPS differences block scoring. A forecast saved on or after publication is retrospective. Earlier local timestamps are self-recorded and cannot independently establish timing.

The gap is reported minus forecast. The EPS chart replaces revenue, then net margin, then weighted-average shares. Interactions belong to the later step. The final rounding term reconciles the calculation to published EPS. Price multiples are scenario assumptions.

### Local storage

`python run_local.py` stores records and notes in a single-user SQLite file outside the checkout. The launcher prints the location. Windows uses `%LOCALAPPDATA%\JapanEquityResearch\forecasts.sqlite3`. Other systems use `$XDG_DATA_HOME` or `~/.local/share` with the same subdirectory. Close the app before backing up this file. Keep the database and reports private if they contain unpublished notes.

Running `streamlit run app.py` directly keeps forecasts in the current session unless the server operator sets `JER_FORECAST_DB` to a file path. A configured database is shared by all visitors to that server. Use persistent mode only in a private, local instance.

## Research workflow

1. **Overview** compares the latest annual results and charts growth, margins and cash flow.
2. **Company research** explains the business, charts annual financials and exposes reported values and PDF pages. Edit the thesis, supporting evidence, catalysts, risks and invalidation criteria here.
3. **Scenario lab** lets you choose a base fiscal year, edit Bear, Base or Bull, and compare forecasts and implied prices. Use the same case control to change the sensitivity grid. Changing base years preserves edits, including projected shares. Reset restores the selected case using the selected base's weighted-average shares.
4. **Save, load and export**, inside Scenario lab, saves or restores the selected company's notes and assumptions as JSON. There are also scenario and sensitivity CSVs and a printable offline HTML report. Press Enter or leave the field to commit edits before downloading. Browser session edits can be carried to another session through the JSON file.
5. **Sources & methodology** shows source dates, EPS reconciliation and conventions. **Company research** offers annual financials and line-item provenance CSVs.

[Open the printable USS example report](docs/example-uss-report.html). It uses bundled financial statements and illustrative assumptions, with the manual reference price left blank.

## Run the checks

Windows PowerShell:

~~~powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
~~~

macOS/Linux in an activated environment:

~~~bash
python -m pytest
python -m ruff check .
python -m ruff format --check .
~~~

The [GitHub Actions workflow](.github/workflows/checks.yml) runs the same checks on Python 3.13. Tests cover units, source references, missing data, period alignment, share basis, EPS, loss cases, company switching, reset, save/load and exports. The hand check starts with JPY 100,000 million revenue and returns JPY 110,000 million revenue, JPY 11,000 million attributable profit, JPY 110 EPS, JPY 2,200 implied price and 10% upside to a JPY 2,000 reference.

## Repository guide

- [app.py](app.py) is the Streamlit interface. [research/](research/) contains the independent data loader, financial model, session schema, charting and export code.
- [data/](data/) holds the original and normalized figures, annual periods, company profiles and sources.
- [Methodology](docs/methodology.md) explains the calculations and coverage. [Data update guide](docs/data-update.md) documents how to add a fiscal year or issuer.

Business descriptions are paraphrased from [USS investor relations](https://www.ussnet.co.jp/en/ir/individual/business/index.html) and [MonotaRO investor relations](https://corp.monotaro.com/en/ir/shareholders/shareholders_01.html). Valuation tools include forward P/E, discounted cash flow and trailing peer multiples. Management guidance, consensus and market prices are outside the bundled data.
