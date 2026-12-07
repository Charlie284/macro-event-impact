"""Input schemas and timezone/session validation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta
from pathlib import Path
from typing import BinaryIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

EVENT_COLUMNS = {"event_id", "event_type", "timestamp", "timezone", "label", "source_url"}
DAILY_COLUMNS = {"date", "close"}
INTRADAY_COLUMNS = {"timestamp", "close"}
REGULAR_OPEN = time(9, 30)
REGULAR_CLOSE = time(16, 0)


@dataclass(frozen=True)
class Events:
    frame: pd.DataFrame


class SchemaError(ValueError):
    pass


def _missing(required: set[str], frame: pd.DataFrame, name: str) -> None:
    missing = required - set(frame.columns)
    if missing:
        raise SchemaError(f"{name} is missing required columns: {sorted(missing)}")


def load_events(path: str | Path | BinaryIO) -> Events:
    """Load event timestamps with explicit IANA time zones.

    Required CSV columns: event_id,event_type,timestamp,timezone,label,source_url.
    `timestamp` is local wall time in the row's IANA zone (YYYY-MM-DD HH:MM:SS).
    """
    if hasattr(path, "seek"):
        path.seek(0)
    frame = pd.read_csv(path)
    _missing(EVENT_COLUMNS, frame, "events CSV")
    if frame.empty:
        raise SchemaError("events CSV contains no rows")
    if frame["event_id"].duplicated().any():
        raise SchemaError("event_id values must be unique")
    stamps: list[pd.Timestamp] = []
    for row in frame.itertuples(index=False):
        try:
            tz = ZoneInfo(str(row.timezone))
        except ZoneInfoNotFoundError as exc:
            raise SchemaError(f"unknown IANA timezone {row.timezone!r} for {row.event_id}") from exc
        try:
            naive = pd.Timestamp(str(row.timestamp))
        except ValueError as exc:
            raise SchemaError(f"invalid timestamp {row.timestamp!r} for {row.event_id}") from exc
        if naive.tzinfo is not None:
            raise SchemaError("timestamp must be local wall time; put the zone in the timezone column")
        stamps.append(naive.tz_localize(tz))
    frame = frame.copy()
    frame["event_ts"] = stamps
    frame["event_utc"] = [x.tz_convert("UTC") for x in stamps]
    return Events(frame.sort_values("event_utc").reset_index(drop=True))


def load_daily_csv(path: str | Path | BinaryIO) -> pd.DataFrame:
    if hasattr(path, "seek"):
        path.seek(0)
    frame = pd.read_csv(path)
    _missing(DAILY_COLUMNS, frame, "daily price CSV")
    out = frame.copy()
    out["date"] = pd.to_datetime(out["date"], errors="raise").dt.date
    out["close"] = pd.to_numeric(out["close"], errors="raise")
    for col in ("open", "high", "low", "volume"):
        if col in out:
            out[col] = pd.to_numeric(out[col], errors="raise")
    if out["date"].duplicated().any():
        raise SchemaError(f"{path}: duplicate dates")
    if (out["close"] <= 0).any():
        raise SchemaError(f"{path}: close prices must be positive")
    return out.sort_values("date").reset_index(drop=True)


def load_intraday_csv(
    path: str | Path,
    timezone: str,
    *,
    allow_extended: bool = False,
    reject_weekends: bool = True,
) -> pd.DataFrame:
    """Load timestamped bars and validate zone, sessions, ordering, and duplicates.

    Timestamps are wall times in `timezone` unless they already carry an offset.
    No bars are forward-filled or synthesized.
    """
    frame = pd.read_csv(path)
    _missing(INTRADAY_COLUMNS, frame, "intraday price CSV")
    try:
        tz = ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise SchemaError(f"unknown IANA timezone {timezone!r}") from exc
    raw = pd.to_datetime(frame["timestamp"], errors="raise")
    stamps = []
    for value in raw:
        stamps.append(value.tz_convert(tz) if value.tzinfo else value.tz_localize(tz))
    out = frame.copy()
    out["ts"] = stamps
    out["close"] = pd.to_numeric(out["close"], errors="raise")
    if (out["close"] <= 0).any():
        raise SchemaError(f"{path}: close prices must be positive")
    if out["ts"].duplicated().any():
        raise SchemaError(f"{path}: duplicate timestamps")
    out = out.sort_values("ts").reset_index(drop=True)
    local_dates = pd.Series([x.date() for x in out["ts"]])
    if reject_weekends and any(d.weekday() >= 5 for d in local_dates):
        raise SchemaError(f"{path}: weekend bars are present; import is rejected by default")
    if not allow_extended:
        bad = [x for x in out["ts"] if not (REGULAR_OPEN <= x.time() <= REGULAR_CLOSE)]
        if bad:
            raise SchemaError(
                f"{path}: {len(bad)} bars fall outside the regular session; "
                "pass allow_extended=True for validated extended-hours data"
            )
    return out


def session_aware_event_date(event_ts: pd.Timestamp) -> pd.Timestamp:
    """Nominal trading date for an event under regular-session daily data.

    Events at or after 16:00 local time belong to the next trading date; premarket
    and regular-session events stay on their calendar date. Weekends advance to
    Monday. Holiday closure is handled later by rolling to the next observed bar.
    """
    candidate = event_ts.date()
    if event_ts.time() >= REGULAR_CLOSE:
        candidate += timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def next_regular_open(event_ts: pd.Timestamp) -> pd.Timestamp:
    """Next regular-session open at or after an event timestamp."""
    candidate = event_ts
    if candidate.weekday() >= 5:
        candidate = (candidate + timedelta(days=1)).replace(hour=9, minute=30, second=0, microsecond=0)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        return candidate
    if candidate.time() < REGULAR_OPEN:
        candidate = candidate.replace(hour=9, minute=30, second=0, microsecond=0)
    elif candidate.time() >= REGULAR_CLOSE:
        candidate = (candidate + timedelta(days=1)).replace(hour=9, minute=30, second=0, microsecond=0)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
    return candidate


def infer_bar_gap_flags(ts: pd.Series) -> pd.Series:
    """Flag unusually large observed gaps without filling them."""
    if len(ts) < 3:
        return pd.Series(False, index=ts.index)
    deltas = ts.diff().dropna()
    # Bars are expected to be on a regular grid. The shortest observed spacing
    # is the grid estimate; medians are misleading for very sparse fixtures.
    typical = deltas.min()
    threshold = typical * 4
    flags = ts.diff().gt(threshold)
    flags.iloc[0] = False
    return flags
