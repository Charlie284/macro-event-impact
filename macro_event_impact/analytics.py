"""Event-window analytics. All outputs are descriptive, not causal estimates."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import pandas as pd

from .schema import infer_bar_gap_flags, load_daily_csv, load_events, load_intraday_csv, next_regular_open, session_aware_event_date


@dataclass(frozen=True)
class AssetSpec:
    asset_id: str
    path: Path | BinaryIO


def _roll_event_position(dates: list, nominal_date) -> int | None:
    positions = [i for i, d in enumerate(dates) if d >= nominal_date]
    return positions[0] if positions else None


def daily_event_metrics(
    events_csv: str | Path | BinaryIO,
    assets: list[AssetSpec],
    *,
    pre_days: int = 5,
    post_days: int = 5,
    exclude_overlaps: bool = False,
) -> pd.DataFrame:
    """Compute day-level event-window statistics for close-only or OHLC data.

    Returns use observed bars only. Missing days are never forward-filled. Day 0
    is the first observed trading session whose regular close can incorporate a
    premarket/intraday event; events after the close or on weekends roll forward.
    """
    if pre_days < 1 or post_days < 1:
        raise ValueError("pre_days and post_days must be positive")
    events = load_events(events_csv).frame.copy()
    nominal_dates = [session_aware_event_date(ts) for ts in events["event_ts"]]
    events["nominal_date"] = nominal_dates

    rows = []
    for spec in assets:
        prices = load_daily_csv(spec.path)
        dates = list(prices["date"])
        event_positions = []
        for event in events.itertuples(index=False):
            event_positions.append(_roll_event_position(dates, event.nominal_date))

        # Actual trading-window overlap: reject only when configured.
        position_by_id = {str(e.event_id): p for e, p in zip(events.itertuples(index=False), event_positions)}
        overlapping_ids = set()
        ids = list(position_by_id)
        for i, aid in enumerate(ids):
            pa = position_by_id[aid]
            if pa is None:
                continue
            for bid in ids[i + 1 :]:
                pb = position_by_id[bid]
                if pb is None:
                    continue
                if (pa - pre_days <= pb + post_days) and (pb - pre_days <= pa + post_days):
                    overlapping_ids.update((aid, bid))

        closes = prices["close"].astype(float).tolist()
        returns = prices["close"].pct_change()
        for event, pos in zip(events.itertuples(index=False), event_positions):
            event_id = str(event.event_id)
            base = {
                "event_id": event_id,
                "event_type": event.event_type,
                "label": event.label,
                "event_time_local": str(event.event_ts),
                "timezone": str(event.timezone),
                "asset": spec.asset_id,
                "event_trading_date": None,
                "pre_return": math.nan,
                "day0_close_return": math.nan,
                "post_return": math.nan,
                "pre_realized_vol": math.nan,
                "post_realized_vol": math.nan,
                "window_max_drawdown": math.nan,
                "observed_bars": 0,
                "missing_bar_flag": True,
                "overlap_flag": event_id in overlapping_ids,
                "excluded_overlap": False,
                "limitation": "daily close-only observations; no intraday first response or causal inference",
            }
            if pos is None or pos - pre_days - 1 < 0 or pos + post_days >= len(prices):
                rows.append(base)
                continue
            if exclude_overlaps and event_id in overlapping_ids:
                base["excluded_overlap"] = True
                rows.append(base)
                continue
            window = prices.iloc[pos - pre_days - 1 : pos + post_days + 1].copy()
            c0 = closes[pos]
            cprebase = closes[pos - 1]
            base.update(
                {
                    "event_trading_date": str(dates[pos]),
                    "pre_return": cprebase / closes[pos - pre_days - 1] - 1,
                    "day0_close_return": c0 / cprebase - 1,
                    "post_return": closes[pos + post_days] / cprebase - 1,
                    # Pre-event volatility ends at the pre-event close; day 0 is
                    # assigned to the post/event window because only close data exists.
                    "pre_realized_vol": float(returns.iloc[pos - pre_days : pos].std(ddof=1) * math.sqrt(252)),
                    "post_realized_vol": float(returns.iloc[pos : pos + post_days + 1].std(ddof=1) * math.sqrt(252)),
                    "window_max_drawdown": float((window["close"] / window["close"].cummax() - 1).min()),
                    "observed_bars": int(len(window)),
                    "missing_bar_flag": bool((pd.to_datetime(window["date"]).diff().dt.days.fillna(1) > 5).any()),
                }
            )
            rows.append(base)
    return pd.DataFrame(rows)


def intraday_event_metrics(
    events_csv: str | Path,
    intraday_csv: str | Path,
    asset_id: str,
    timezone: str,
    *,
    threshold: float = 0.005,
    pre_minutes: int = 60,
    post_minutes: int = 240,
    allow_extended: bool = False,
) -> pd.DataFrame:
    """Compute intraday threshold response times using timestamped bars only."""
    if threshold <= 0:
        raise ValueError("threshold must be positive")
    events = load_events(events_csv).frame
    bars = load_intraday_csv(intraday_csv, timezone, allow_extended=allow_extended)
    bars = bars.copy()
    bars["large_gap_before"] = infer_bar_gap_flags(bars["ts"])
    rows = []
    for event in events.itertuples(index=False):
        event_ts = event.event_ts.tz_convert(timezone)
        # Extended-hours permission does not make weekends trading sessions.
        effective_ts = next_regular_open(event_ts) if (not allow_extended or event_ts.weekday() >= 5) else event_ts
        before = bars[bars["ts"] < effective_ts]
        after = bars[bars["ts"] >= effective_ts]
        result = {
            "event_id": str(event.event_id),
            "event_type": event.event_type,
            "label": event.label,
            "asset": asset_id,
            "event_time_local": str(event_ts),
            "effective_measure_time": str(effective_ts),
            "premapped_for_session": effective_ts != event_ts,
            "baseline_time": None,
            "first_threshold_time": None,
            "time_to_threshold_minutes": math.nan,
            "threshold": threshold,
            "threshold_direction": None,
            "window_return": math.nan,
            "large_gap_flag": False,
            "status": "ok",
        }
        if before.empty and after.empty:
            result["status"] = "no_bars"
            rows.append(result)
            continue
        if before.empty:
            baseline = after.iloc[0]
        else:
            baseline = before.iloc[-1]
        start_window = effective_ts - pd.Timedelta(minutes=pre_minutes)
        end_window = effective_ts + pd.Timedelta(minutes=post_minutes)
        window = bars[(bars["ts"] >= start_window) & (bars["ts"] <= end_window)]
        eligible = after[after["ts"] > baseline["ts"]]
        hit = None
        for bar in eligible.itertuples(index=False):
            if bar.ts > end_window:
                break
            change = bar.close / baseline.close - 1
            if abs(change) >= threshold:
                hit = (bar.ts, change)
                break
        result["baseline_time"] = str(baseline.ts)
        after_window_gap = bool(bars.loc[bars["ts"] > end_window, "large_gap_before"].head(1).any())
        result["large_gap_flag"] = (bool(window["large_gap_before"].any()) if not window.empty else True) or after_window_gap
        if not window.empty:
            first = window.iloc[0]
            last = window.iloc[-1]
            result["window_return"] = float(last.close / first.close - 1)
        if hit:
            result["first_threshold_time"] = str(hit[0])
            result["time_to_threshold_minutes"] = (hit[0] - effective_ts).total_seconds() / 60
            result["threshold_direction"] = "up" if hit[1] > 0 else "down"
        else:
            result["status"] = "threshold_not_reached_or_missing_bars"
        rows.append(result)
    return pd.DataFrame(rows)


def rank_daily_events(metrics: pd.DataFrame) -> pd.DataFrame:
    """Rank complete daily windows by absolute close-to-close post-window return.

    The rank is descriptive and strictly day-level; it is not a measure of
    statistical significance, causality, or intraday first response.
    """
    usable = metrics.dropna(subset=["post_return"]).copy()
    if usable.empty:
        return pd.DataFrame()
    usable["abs_post_return"] = usable["post_return"].abs()
    usable["asset_abs_post_rank"] = usable.groupby("asset")["abs_post_return"].rank(ascending=False, method="min")
    cross = usable.groupby(["event_id", "event_type", "label"], as_index=False)["abs_post_return"].mean()
    cross = cross.rename(columns={"abs_post_return": "mean_abs_post_return"})
    cross["cross_asset_abs_rank"] = cross["mean_abs_post_return"].rank(ascending=False, method="min")
    cols = [
        "event_id", "event_type", "label", "asset", "event_trading_date",
        "post_return", "abs_post_return", "asset_abs_post_rank", "overlap_flag",
    ]
    asset_rankings = usable[cols].sort_values(["asset", "asset_abs_post_rank", "event_id"])
    return asset_rankings.merge(cross, on=["event_id", "event_type", "label"], how="left")


def cross_asset_summary(metrics: pd.DataFrame) -> pd.DataFrame:
    """Compact event-level comparison across assets."""
    usable = metrics.dropna(subset=["post_return"]).copy()
    if usable.empty:
        return pd.DataFrame()
    index = ["event_id", "event_type", "label"]
    returns = usable.pivot_table(index=index, columns="asset", values="post_return", aggfunc="first")
    returns.columns = [f"{c}_post_return" for c in returns.columns]
    dates = usable.pivot_table(index=index, columns="asset", values="event_trading_date", aggfunc="first")
    dates.columns = [f"{c}_event_date" for c in dates.columns]
    out = returns.join(dates).reset_index()
    numeric = [c for c in out.columns if c.endswith("_post_return")]
    if len(numeric) >= 2:
        out["cross_asset_dispersion"] = out[numeric].std(axis=1, ddof=1)
    return out
