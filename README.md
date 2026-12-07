# Macro Event Impact Lab

Downloaded market-data snapshots and generated reports stay in the local checkout and are not included in Git. Fetch the sources yourself or use your own authorized CSVs; the data-source terms below still apply.

A local Python research app for descriptive analysis of how public asset histories behaved around scheduled macroeconomic events. It joins official FOMC/CPI event timestamps to daily close data, aligns the same events across assets, exports CSVs and a Markdown report, and can optionally measure threshold timing from user-supplied timestamped intraday bars.

This is a research tool only. It has no brokerage connection, trading logic, live orders, cloud handoff, credentials, or paid API dependency. Event-window statistics are descriptive associations, not causal estimates.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Try the **synthetic offline demo**. After dependencies are installed, it needs no network, account, or downloaded prices:

```bash
.venv/bin/python -m macro_event_impact demo
.venv/bin/streamlit run macro_event_impact/dashboard.py --server.address 127.0.0.1
```

The CLI writes daily and intraday CSVs and a Markdown report to `reports/demo/`. Its synthetic FOMC event reaches a 0.5% price-change threshold in 10 minutes. These numbers are fixtures, not market observations. Open the local URL printed by Streamlit (usually `http://127.0.0.1:8501`); the dashboard defaults to **Synthetic demo** on a clean checkout.

### Optional: real data

Populate the local FRED cache before running the real-data example or smoke test:

```bash
.venv/bin/python -m macro_event_impact fetch \
  --start 2023-12-01 --end 2025-01-15 \
  --cache-dir data/cache
```

Run the full 2024 example offline after fetching. Replace the date in each filename if your download uses a newer date:

```bash
.venv/bin/python -m macro_event_impact analyze \
  --events data/fixtures/macro_events_2024.csv \
  --assets \
    SP500=data/cache/SP500_2026-12-06_2023-12-01_2025-01-15.csv \
    NASDAQCOM=data/cache/NASDAQCOM_2026-12-06_2023-12-01_2025-01-15.csv \
    DEXUSEU=data/cache/DEXUSEU_2026-12-06_2023-12-01_2025-01-15.csv \
  --pre-days 5 --post-days 5 \
  --out-dir reports/example \
  --report reports/example_report.md
```

Select **Local cache or CSVs** in the dashboard to use fetched data or upload your own events and daily price CSVs.

## Tests and smoke check

```bash
.venv/bin/python -m pytest -q
```

The default tests use bundled fixtures only. The real-data test is skipped unless explicitly enabled. Once you have fetched the cache above, run:

```bash
RUN_REAL_DATA_SMOKE=1 .venv/bin/python -m pytest -q
# Or run just the smoke script and generate its report:
.venv/bin/python scripts/smoke_real_data.py
```

The real-data smoke check reads the local cache and does not download anything. It uses one real public macro event (the September 18, 2024 FOMC statement) and three public FRED histories (`SP500`, `NASDAQCOM`, `DEXUSEU`). It writes `reports/smoke_real_data/smoke_result.json`, CSVs, and a small report.

## CLI reference

### `fetch`

```bash
.venv/bin/python -m macro_event_impact fetch --series SP500 NASDAQCOM DEXUSEU \
  --start YYYY-MM-DD --end YYYY-MM-DD --cache-dir data/cache
```

FRED observations equal to missing are omitted. No values are forward-filled. Each normalized cache file has a `.raw.csv` copy and `.meta.json` provenance file.

### `analyze`

```bash
.venv/bin/python -m macro_event_impact analyze \
  --events EVENTS.csv \
  --assets ASSET_ID=daily.csv [ASSET_ID2=daily2.csv ...] \
  --pre-days 5 --post-days 5 \
  [--exclude-overlaps] \
  [--intraday ASSET_ID=intraday.csv --intraday-timezone America/New_York \
   --intraday-threshold 0.005 --allow-extended-hours] \
  --out-dir reports/latest --report reports/latest/report.md
```

Outputs:

- `daily_event_metrics.csv` — one row per event/asset
- `cross_asset_event_summary.csv` — post-window returns aligned by event
- `daily_event_rankings.csv` — descriptive day-level ranks by absolute post-window return
- `intraday_event_metrics.csv` — only when `--intraday` is supplied
- Markdown report

A runnable synthetic intraday example is included:

```bash
.venv/bin/python -m macro_event_impact analyze \
  --events data/fixtures/synthetic_intraday_events.csv \
  --assets SYNTH=data/fixtures/synthetic_daily.csv \
  --pre-days 1 --post-days 1 \
  --intraday SYNTH=data/fixtures/synthetic_intraday.csv \
  --intraday-timezone America/New_York --intraday-threshold 0.005 \
  --out-dir reports/synthetic_intraday_example \
  --report reports/synthetic_intraday_example/report.md
```

It is deliberately synthetic and labeled as such; it validates timing behavior only.

## CSV schemas

### Events

Required columns:

```text
event_id,event_type,timestamp,timezone,label,source_url
```

- `event_id` must be unique.
- `timestamp` is local wall time, for example `2024-09-18 14:00:00`.
- `timezone` must be an IANA zone, for example `America/New_York`.
- Do not put an offset in `timestamp`; the explicit zone column is authoritative.
- `event_type` is free text, conventionally `FOMC` or `CPI`.

### Daily prices

Required columns:

```text
date,close
```

`open`, `high`, `low`, and `volume` are accepted but not required. Dates must be unique and closes positive. Rows are sorted by date. Missing days remain missing; the app does not synthesize or forward-fill returns.

### Intraday prices

Required columns:

```text
timestamp,close
```

Pass the bar timezone with `--intraday-timezone`. By default the importer rejects weekend bars and bars outside 09:30-16:00 local time. `--allow-extended-hours` permits validated extended-hours rows. Duplicate/non-positive rows are rejected. Large gaps are flagged and never interpolated.

## Event alignment and metrics

Daily data is close-level. Day 0 is the first observed regular trading session whose close can incorporate the event:

- premarket and regular-session events use that calendar trading day;
- events at or after 16:00 local time roll to the next trading day;
- weekends roll forward, and market holidays roll to the next observed trading date.

With `--pre-days N --post-days M`, the app computes:

- pre-window close-to-close return: close at day -1 divided by the close `N` trading days before day -1, minus one (exactly `N` observed pre-event close-to-close returns);
- day-0 close-to-close return;
- post-window close-to-close return measured from the pre-event close through the close `M` trading days after day 0 (this includes day 0 because macro announcements occur inside or before that session);
- annualized realized-volatility proxy from observed close returns in the pre/post portions of the window;
- maximum close-to-close drawdown in the full window;
- missing-bar and overlapping-window flags;
- descriptive ranks by absolute day-level post-window return within each asset, plus a cross-asset mean-absolute-rank column. These ranks are ordering aids only, not significance tests or causal estimates.

Overlapping windows are labeled. They are included by default because excluding them can silently discard clustered macro days; `--exclude-overlaps` leaves their metrics empty and marks `excluded_overlap`.

**Important limitation:** daily data cannot measure the intraday first response. CPI is released before the cash equity open and FOMC statements during the session, but both are represented only by daily closes here. Intraday threshold timing is computed only when timestamped intraday CSV is supplied. No causal claim is made in either mode.

## Data sources, access, and terms

### Asset histories

- FRED `SP500`: https://fred.stlouisfed.org/series/SP500
- FRED `NASDAQCOM`: https://fred.stlouisfed.org/series/NASDAQCOM
- FRED `DEXUSEU`: https://fred.stlouisfed.org/series/DEXUSEU
- Download endpoint pattern: `https://fred.stlouisfed.org/graph/fredgraph.csv?id=SERIES`
- FRED terms: https://fred.stlouisfed.org/legal/terms/

Access was verified in this environment on 2026-12-06. The cache files are dated in their filenames and have metadata sidecars. FRED permits no-cost access for personal, educational, and non-commercial research subject to its full terms. `SP500` and `NASDAQCOM` are marked by FRED as copyrighted, pre-approval-required series owned by third parties. This local personal-research cache is not permission to redistribute or commercialize the data. `DEXUSEU` is a Federal Reserve series. Do not redistribute those cached observations or publish derived outputs unless the applicable data terms allow it. The cached range is 2023-12-01 through 2025-01-15, downloaded on 2026-12-06.

### Event times

- CPI timestamps use the official BLS 2024 release schedule: https://www.bls.gov/schedule/2024/home.htm. The primary `www.bls.gov` host returned HTTP 403 to this environment, but the same official BLS content was reachable at `https://blsmon1.bls.gov/schedule/2024/home.htm`; all twelve 2024 CPI dates, 08:30 AM times, and the page's Eastern Time note were checked there.
- FOMC dates are from the official calendar: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm. Statement release times are the explicit `For release at 2:00 p.m.` notices on official statement pages, for example https://www.federalreserve.gov/newsevents/pressreleases/monetary20240918a.htm.
- BLS/Fed pages are public government sources. Website structure can change; the CSV fixture is the stable local input.

### Stooq note

Stooq was probed as a possible source but this environment received a JavaScript browser-verification page rather than CSV data. It is not used; no attempt is made to bypass that control. User CSV import remains available for data you are entitled to use.

## Offline behavior and graceful failure

The bundled demo and default tests run without a market-data cache. Real-data analysis runs offline once input CSVs are present. When a fetch fails, the CLI uses a matching cached snapshot if one exists and exits with an error otherwise; it never substitutes synthetic prices for real data. Synthetic inputs are labeled and stored separately as `data/fixtures/synthetic_*`.

## Known limitations

- FRED `SP500`/`NASDAQCOM` are index closes, not tradable ETF OHLC histories; `DEXUSEU` is a noon buying-rate series. They are useful public cross-asset histories but are not execution prices.
- Daily windows are descriptive and can overlap, especially when CPI and FOMC occur on the same day.
- Realized volatility is a simple close-return proxy, not a intraday realized-volatility estimate.
- FRED series can be revised or corrected. Re-fetching may produce different values; use dated caches for reproducibility.
- The dashboard covers daily analysis. Intraday threshold measurement is currently CLI-only.
- Daily CSVs do not carry an asset-session timezone. The app maps events using the event timezone and US regular-session clock, then aligns to the asset's next observed dated row. That is appropriate for the included US index/noon-rate examples; for non-US assets, prepare dates carefully or use intraday data.
- No lookahead is intentionally introduced: event alignment uses the scheduled timestamp and trading calendar position, and all returns are observed close-to-close values. Missing observations are omitted rather than filled.

## License

Project code is [MIT licensed](LICENSE). Downloaded third-party data is not covered by this license.
