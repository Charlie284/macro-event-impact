"""Public data download and cache helpers."""
from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import pandas as pd

FRED_GRAPH_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
FRED_SERIES_URL = "https://fred.stlouisfed.org/series/{series}"
DEFAULT_SERIES = {
    "SP500": "S&P 500 index close",
    "NASDAQCOM": "NASDAQ Composite index close",
    "DEXUSEU": "U.S. dollars per euro, noon buying rate",
}
SERIES_RIGHTS = {
    "SP500": "Copyrighted: pre-approval required by S&P Dow Jones Indices for non-personal use",
    "NASDAQCOM": "Copyrighted: pre-approval required by Nasdaq, Inc. for non-personal use",
    "DEXUSEU": "Federal Reserve H.10 series; check FRED terms for use requirements",
}


def fred_csv_url(series: str) -> str:
    return FRED_GRAPH_URL.format(series=series)


def fetch_fred_series(series: str, start: str, end: str, cache_dir: str | Path) -> Path:
    """Fetch a FRED series and store a dated raw cache copy plus normalized CSV.

    FRED's public graph endpoint is used without an API key. Observations marked
    '.' are omitted rather than filled, preserving missing values honestly.
    """
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    url = fred_csv_url(series) + f"&cosd={start}&coed={end}"
    req = Request(url, headers={"User-Agent": "curl/8.0"})
    try:
        with urlopen(req, timeout=30) as response:
            raw = response.read()
    except (URLError, TimeoutError) as exc:
        existing = sorted(cache.glob(f"{series}_*_{start}_{end}.csv"))
        if existing:
            return existing[-1]
        raise RuntimeError(
            f"Could not download {series}; no matching cache exists. Re-run online or import CSV."
        ) from exc
    frame = pd.read_csv(io.BytesIO(raw))
    if len(frame.columns) < 2:
        raise RuntimeError(f"Unexpected FRED response for {series}")
    value_col = frame.columns[1]
    out = pd.DataFrame({"date": frame.iloc[:, 0], "close": pd.to_numeric(frame[value_col], errors="coerce")})
    out = out.dropna(subset=["close"])
    today = date.today().isoformat()
    raw_path = cache / f"{series}_{today}_{start}_{end}.raw.csv"
    norm_path = cache / f"{series}_{today}_{start}_{end}.csv"
    raw_path.write_bytes(raw)
    out.to_csv(norm_path, index=False)
    meta = {
        "series": series,
        "description": DEFAULT_SERIES.get(series, "FRED series"),
        "source_url": FRED_SERIES_URL.format(series=series),
        "download_url": url,
        "downloaded_on": today,
        "requested_start": start,
        "requested_end": end,
        "rows": int(len(out)),
        "rights_note": SERIES_RIGHTS.get(series, "Check the series owner and FRED terms before redistribution or non-personal use."),
        "limitations": "Daily close/observation only; missing observations omitted, never forward-filled.",
    }
    norm_path.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    return norm_path


def fetch_default_assets(start: str, end: str, cache_dir: str | Path) -> dict[str, Path]:
    return {series: fetch_fred_series(series, start, end, cache_dir) for series in DEFAULT_SERIES}
