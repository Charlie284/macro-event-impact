"""Cached real-data end-to-end smoke test.

The CSV inputs are dated downloads from public FRED series, not synthetic fixtures.
"""
import os
from pathlib import Path

import pytest

from macro_event_impact.analytics import AssetSpec, daily_event_metrics

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_REAL_DATA_SMOKE") != "1",
    reason="opt-in cached FRED test; follow README to populate the cache",
)

ROOT = Path(__file__).resolve().parents[1]


def _cached(series: str) -> Path:
    paths = sorted((ROOT / "data" / "cache").glob(f"{series}_*_2023-12-01_2025-01-15.csv"))
    paths = [p for p in paths if not p.name.endswith(".raw.csv")]
    assert paths, f"missing cached real data for {series}"
    return paths[-1]


def test_real_fomc_event_across_two_public_asset_histories():
    assets = [AssetSpec(s, _cached(s)) for s in ("SP500", "NASDAQCOM", "DEXUSEU")]
    out = daily_event_metrics(ROOT / "data" / "fixtures" / "real_smoke_event.csv", assets, pre_days=5, post_days=5)
    complete = out.dropna(subset=["post_return"])
    assert len(complete) == 3
    assert set(complete["asset"]) == {"SP500", "NASDAQCOM", "DEXUSEU"}
    assert set(complete["event_trading_date"]) == {"2024-09-18"}
    assert not complete["missing_bar_flag"].any()
