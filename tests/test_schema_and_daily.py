from pathlib import Path

import pandas as pd
import pytest

from macro_event_impact.analytics import AssetSpec, daily_event_metrics, rank_daily_events
from macro_event_impact.schema import SchemaError, load_events, next_regular_open, session_aware_event_date

FIX = Path(__file__).parents[1] / "data" / "fixtures"


def test_event_schema_rejects_duplicate_ids(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text(
        "event_id,event_type,timestamp,timezone,label,source_url\n"
        "A,CPI,2024-01-10 08:30:00,America/New_York,a,x\n"
        "A,CPI,2024-01-11 08:30:00,America/New_York,b,x\n"
    )
    with pytest.raises(SchemaError, match="unique"):
        load_events(p)


def test_event_schema_rejects_bad_timezone(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text("event_id,event_type,timestamp,timezone,label,source_url\nA,CPI,2024-01-10 08:30:00,Not/AZone,a,x\n")
    with pytest.raises(SchemaError, match="timezone"):
        load_events(p)


def test_daily_session_assignment_premarket_afterclose_weekend():
    out = daily_event_metrics(
        FIX / "synthetic_events.csv",
        [AssetSpec("SYN", FIX / "synthetic_daily.csv")],
        pre_days=1,
        post_days=1,
    ).set_index("event_id")
    assert out.loc["PREMKT", "event_trading_date"] == "2024-01-10"
    assert out.loc["AFTER", "event_trading_date"] == "2024-01-11"
    # Jan 15 2024 was MLK Day and absent from the synthetic bars, so no forward-fill:
    # the event rolls to the next observed trading day, Jan 16.
    assert out.loc["WEEKEND", "event_trading_date"] == "2024-01-16"


def test_daily_returns_use_observed_closes_and_overlap_flags():
    out = daily_event_metrics(
        FIX / "synthetic_events.csv",
        [AssetSpec("SYN", FIX / "synthetic_daily.csv")],
        pre_days=1,
        post_days=1,
    ).set_index("event_id")
    premarket = out.loc["PREMKT"]
    assert premarket["pre_return"] == pytest.approx(105 / 104 - 1)
    assert premarket["day0_close_return"] == pytest.approx(107 / 105 - 1)
    assert premarket["post_return"] == pytest.approx(109 / 105 - 1)
    assert bool(out.loc["OVERLAP_A", "overlap_flag"])
    assert bool(out.loc["OVERLAP_B", "overlap_flag"])
    # With one-day windows, Jan 16 touches the Jan 12 event window.
    assert bool(out.loc["WEEKEND", "overlap_flag"])


def test_exclude_overlap_leaves_metrics_empty_for_overlap():
    out = daily_event_metrics(
        FIX / "synthetic_events.csv",
        [AssetSpec("SYN", FIX / "synthetic_daily.csv")],
        pre_days=1,
        post_days=1,
        exclude_overlaps=True,
    ).set_index("event_id")
    assert pd.isna(out.loc["OVERLAP_A", "post_return"])
    assert bool(out.loc["OVERLAP_A", "excluded_overlap"])


def test_next_regular_open_weekend_goes_to_open_not_event_walltime():
    ts = pd.Timestamp("2024-01-13 10:00:00", tz="America/New_York")
    mapped = next_regular_open(ts)
    assert str(mapped.date()) == "2024-01-15"
    assert mapped.time().isoformat() == "09:30:00"


def test_daily_ranking_is_day_level_descriptive():
    metrics = daily_event_metrics(
        FIX / "synthetic_events.csv",
        [AssetSpec("SYN", FIX / "synthetic_daily.csv")],
        pre_days=1,
        post_days=1,
    )
    ranked = rank_daily_events(metrics)
    assert {"abs_post_return", "asset_abs_post_rank", "cross_asset_abs_rank"}.issubset(ranked.columns)
    assert ranked["asset_abs_post_rank"].min() == 1
    assert ranked["post_return"].abs().max() == ranked["abs_post_return"].max()
