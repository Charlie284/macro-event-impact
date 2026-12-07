from pathlib import Path

import pandas as pd
import pytest

from macro_event_impact.analytics import intraday_event_metrics
from macro_event_impact.schema import SchemaError, load_intraday_csv

FIX = Path(__file__).parents[1] / "data" / "fixtures"


def write_intraday(path: Path, rows):
    path.write_text("timestamp,close\n" + "\n".join(f"{t},{c}" for t, c in rows) + "\n")


def test_intraday_threshold_timing_is_measured_from_real_bars(tmp_path):
    prices = tmp_path / "bars.csv"
    write_intraday(
        prices,
        [
            ("2024-01-10 09:30:00", 100),
            ("2024-01-10 13:59:00", 100.1),
            ("2024-01-10 14:00:00", 100.2),
            ("2024-01-10 14:05:00", 100.4),
            ("2024-01-10 14:10:00", 100.8),
        ],
    )
    events = tmp_path / "events.csv"
    events.write_text(
        "event_id,event_type,timestamp,timezone,label,source_url\n"
        "E,FOMC,2024-01-10 14:00:00,America/New_York,synthetic,synthetic\n"
    )
    out = intraday_event_metrics(events, prices, "SYN", "America/New_York", threshold=0.005, post_minutes=60)
    row = out.iloc[0]
    assert row["time_to_threshold_minutes"] == pytest.approx(10)
    assert row["threshold_direction"] == "up"
    assert row["baseline_time"].startswith("2024-01-10 13:59")


def test_intraday_premarket_maps_to_regular_open_without_extended(tmp_path):
    prices = tmp_path / "bars.csv"
    write_intraday(
        prices,
        [("2024-01-09 16:00:00", 100), ("2024-01-10 09:30:00", 100.2), ("2024-01-10 09:45:00", 101.0)],
    )
    events = tmp_path / "events.csv"
    events.write_text(
        "event_id,event_type,timestamp,timezone,label,source_url\n"
        "E,CPI,2024-01-10 08:30:00,America/New_York,synthetic,synthetic\n"
    )
    out = intraday_event_metrics(events, prices, "SYN", "America/New_York", threshold=0.005)
    row = out.iloc[0]
    assert bool(row["premapped_for_session"])
    assert row["time_to_threshold_minutes"] == pytest.approx(15)


def test_intraday_rejects_weekend_and_out_of_session_by_default(tmp_path):
    weekend = tmp_path / "weekend.csv"
    write_intraday(weekend, [("2024-01-13 10:00:00", 100)])
    with pytest.raises(SchemaError, match="weekend"):
        load_intraday_csv(weekend, "America/New_York")

    extended = tmp_path / "extended.csv"
    write_intraday(extended, [("2024-01-10 08:00:00", 100)])
    with pytest.raises(SchemaError, match="regular session"):
        load_intraday_csv(extended, "America/New_York")
    loaded = load_intraday_csv(extended, "America/New_York", allow_extended=True)
    assert len(loaded) == 1


def test_intraday_missing_bars_not_interpolated(tmp_path):
    prices = tmp_path / "bars.csv"
    write_intraday(
        prices,
        [("2024-01-10 13:59:00", 100), ("2024-01-10 14:00:00", 100.1), ("2024-01-10 15:00:00", 101.0)],
    )
    events = tmp_path / "events.csv"
    events.write_text(
        "event_id,event_type,timestamp,timezone,label,source_url\n"
        "E,FOMC,2024-01-10 14:00:00,America/New_York,synthetic,synthetic\n"
    )
    out = intraday_event_metrics(events, prices, "SYN", "America/New_York", threshold=0.005, post_minutes=30)
    row = out.iloc[0]
    assert row["status"] == "threshold_not_reached_or_missing_bars"
    assert bool(row["large_gap_flag"])


def test_intraday_weekend_event_maps_to_monday_open_even_with_extended(tmp_path):
    prices = tmp_path / "bars.csv"
    write_intraday(prices, [("2024-01-15 09:30:00", 100), ("2024-01-15 09:45:00", 101.0)])
    events = tmp_path / "events.csv"
    events.write_text(
        "event_id,event_type,timestamp,timezone,label,source_url\n"
        "E,CPI,2024-01-13 10:00:00,America/New_York,synthetic,synthetic\n"
    )
    # Monday bars are enough for validation even though Jan 15 was a market holiday;
    # the point under test is weekend wall-time handling, not a holiday calendar.
    out = intraday_event_metrics(events, prices, "SYN", "America/New_York", threshold=0.005, allow_extended=True)
    row = out.iloc[0]
    assert row["effective_measure_time"].startswith("2024-01-15 09:30")
    assert row["time_to_threshold_minutes"] == pytest.approx(15)
