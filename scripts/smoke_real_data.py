"""End-to-end smoke check against cached real public FRED histories.

This is deliberately cache-first: it proves downloaded data kept out of Git can run
offline through the normal analytics entry point. It does not refresh data.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from macro_event_impact.analytics import AssetSpec, cross_asset_summary, daily_event_metrics, rank_daily_events
from macro_event_impact.reporting import markdown_report, write_csvs

OUT = ROOT / "reports" / "smoke_real_data"


def main() -> int:
    assets = []
    for series in ("SP500", "NASDAQCOM", "DEXUSEU"):
        paths = sorted((ROOT / "data" / "cache").glob(f"{series}_*_2023-12-01_2025-01-15.csv"))
        paths = [p for p in paths if not p.name.endswith(".raw.csv")]
        if not paths:
            raise SystemExit(f"missing cached real data for {series}; run the fetch command in README.md")
        assets.append(AssetSpec(series, paths[-1]))
    events = ROOT / "data" / "fixtures" / "real_smoke_event.csv"
    daily = daily_event_metrics(events, assets, pre_days=5, post_days=5)
    cross = cross_asset_summary(daily)
    rankings = rank_daily_events(daily)
    paths = write_csvs(daily, cross, OUT, rankings=rankings)
    report = markdown_report(
        daily,
        cross,
        OUT / "smoke_report.md",
        rankings=rankings,
        title="Real-data smoke check: FOMC 2024-09-18",
        provenance="Cached FRED downloads listed in data/cache/*.meta.json; event timestamp from the Federal Reserve FOMC calendar URL in the fixture.",
    )
    complete = daily.dropna(subset=["post_return"])
    assert len(complete) == len(assets), daily.to_string(index=False)
    assert set(complete["asset"]) == {"SP500", "NASDAQCOM", "DEXUSEU"}
    assert not complete["missing_bar_flag"].any()
    result = {
        "status": "pass",
        "event": "FOMC_2024_09_18",
        "assets": [a.asset_id for a in assets],
        "complete_windows": int(len(complete)),
        "post_returns": {r.asset: round(float(r.post_return), 8) for r in complete.itertuples()},
        "outputs": {k: str(v) for k, v in paths.items()} | {"report": str(report)},
    }
    (OUT / "smoke_result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
