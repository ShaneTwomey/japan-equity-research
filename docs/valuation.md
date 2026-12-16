# Filings, valuation and peers

## Automatic imports

Run `python run_local.py` in a private environment. Under **EDINET imports**, enter your [EDINET API key](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/WZEK0090_001.html) in the password field or set `EDINET_API_KEY` before starting the launcher. The app keeps the key in process or session memory. Keep it out of repository files, logs, screenshots and command arguments.

- **Import annual filings** checks the selected filing dates in Japan, including both endpoints. Use up to 31 days and 20 four-character security codes. For example, look in June for a March year-end. The search uses the filing date, which can differ from the earnings release date.
- **Start daily checks** monitors the chosen codes in the open local browser session. It checks yesterday immediately and checks hourly for another completed Tokyo day. Switching views keeps the monitor active. Stop it in EDINET imports. Closing or reloading the session ends monitoring. For gaps longer than 31 days, backfill earlier dates manually.
- **Upload ZIP or XBRL** accepts the original type 1 ZIP or the annual .xbrl inside XBRL/PublicDoc. Uploads work offline. Confirm the issuer and year against EDINET since local file origins are unverified.

For unattended use, set the key in the environment of a daily scheduler and run the first command below in the repository with its virtual environment. The second example backfills a month. Both write to the launcher's local library by default.

~~~sh
python -m research.edinet
python -m research.edinet --date 2026-06-01 --through 2026-06-30 --codes 4732 3964
~~~

The first command imports yesterday in Tokyo for 4732, 3064, 3964 and 9830. Run late enough for the previous day to be available. Check the output for amendment warnings. A connection error or skipped invalid document results in a nonzero exit. Re-running a date range skips previously imported document IDs. There is no system task installed by the app.

### Review and storage

The [FSA v2 interface](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/download/ESE140206.pdf) supplies a type 2 daily list and a type 1 ZIP per original annual report. The importer filters withdrawn and undisclosed records. Amendments require manual review. The parser expects an original consolidated Japanese GAAP full year, unsegmented annual contexts, a four-character stock code and standard Japanese taxonomy concepts for revenue and operating income. IFRS, standalone accounts, shortened years and issuer extensions may require additional mappings. Archives and instances each have a 32 MiB limit.

Check **XBRL facts and document fingerprint** for the exact tags, context and SHA-256 of the XML. Currency amounts are divided by one million. EPS remains yen per share. Optional missing values stay blank. Prior revenue requires a consecutive full year. The [FSA sample instances](https://www.fsa.go.jp/search/20251111.html) include fictional data suitable for local testing.

The local library stores parsed facts and provenance in `forecasts.filings.sqlite3` beside the forecast journal. It retains separate versions by document fingerprint. Back up both files with the app closed. Use `JER_EDINET_DB` to override the filing file or `--db` for a single CLI run. Running Streamlit directly without configured databases keeps uploads in session memory and disables automatic requests.

Imports never revise the historical ledger or change forecast scores. Review later amendments, withdrawals, unit differences and stock splits. Use the [annual data update workflow](data-update.md) to publish reviewed actuals with the original earnings release date.

## Discounted cash flow

Valuation is anchored to the selected fiscal year-end. The model uses amounts in millions of yen and shares in millions. The three reviewed-company drafts initially copy sales growth from Scenario lab, the latest operating margin, cash capex divided by sales, net debt and weighted-average shares. Revisit **Reset case** to take a fresh copy. Weighted-average shares are a proxy. Prefer the relevant diluted share count when available. For imports, enter net debt and shares from the same period. Imported case growth, capex, tax, working capital, D&A and discount-rate defaults are illustrative assumptions. No market inputs are fetched.

1. Compound revenue at the chosen annual growth rate for five years. Multiply by the operating margin to obtain EBIT.
2. After-tax EBIT equals EBIT × (1 − tax rate). Free cash flow to the firm (FCFF) adds D&A and subtracts capital expenditure and the change in operating working capital. The latter equals incremental sales × the working capital assumption.
3. Discount each cash flow from its fiscal year-end using the weighted average cost of capital (WACC). For year six, grow year-five after-tax EBIT at the perpetual growth rate g and retain g divided by terminal return on invested capital (ROIC) for reinvestment.
4. Terminal value at year five equals year-six FCFF divided by (WACC − g). Discount this value for five years and add the present value of the first five cash flows. See [Aswath Damodaran on FCFF](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/fcff.html).
5. Subtract net debt and non-equity claims from enterprise value. Net cash is negative net debt. Divide by shares to obtain yen per share. Sensitivity varies WACC by one percentage point per row and perpetual growth by half a point per column. Negative perpetual growth or growth at or above WACC or ROIC is outside this model. Dashes indicate invalid combinations.

The CSV shows unrounded values with rates expressed as fractions. Compare the share of value coming from the terminal period across cases. Revisit margins, investment requirements and the discount rate before relying on any output.

## Peer selection and sources

[Aucnet's 2025 results, pages 1–2](https://ir.aucnet.co.jp/en/ir/news/auto_20260213559401/pdfFile.pdf) supply the default auction comparison for USS. [Trusco Nakayama's 2025 results, page 1](https://www2.jpx.co.jp/disc/98300/140120260212558466.pdf) supply the industrial distribution comparison for MonotaRO. Both are consolidated December reports. USS reports in March. Check product mix and period dates before interpreting the differences.

Select a filing to make its code available in the peer list or to replace that company's figures for this view. Select the desired peers in the second control. Each median excludes the focal company and unavailable observations. The gap equals the focal value less that median. Margins use sales as denominator. P/E uses a common price date no earlier than all releases and positive annual EPS. Confirm share splits and price sources manually. Annual results can lag the latest twelve months. Differences in nominal share prices and EPS across companies are omitted.
