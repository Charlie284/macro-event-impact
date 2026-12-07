"""CSV and markdown report generation."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def write_csvs(daily: pd.DataFrame, cross_asset: pd.DataFrame, out_dir: str | Path, *, intraday: pd.DataFrame | None = None, rankings: pd.DataFrame | None = None) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "daily": out / "daily_event_metrics.csv",
        "cross_asset": out / "cross_asset_event_summary.csv",
    }
    daily.to_csv(paths["daily"], index=False)
    cross_asset.to_csv(paths["cross_asset"], index=False)
    if rankings is not None:
        paths["rankings"] = out / "daily_event_rankings.csv"
        rankings.to_csv(paths["rankings"], index=False)
    if intraday is not None:
        paths["intraday"] = out / "intraday_event_metrics.csv"
        intraday.to_csv(paths["intraday"], index=False)
    return paths


def _fmt_pct(x: float) -> str:
    return "" if pd.isna(x) else f"{x:.2%}"


def markdown_report(
    daily: pd.DataFrame,
    cross_asset: pd.DataFrame,
    out_path: str | Path,
    rankings: pd.DataFrame | None = None,
    *,
    title: str = "Macro Event Impact Lab report",
    provenance: str = "",
) -> Path:
    lines = [
        f"# {title}",
        "",
        f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
        "## Scope and interpretation",
        "",
        "These are descriptive event-window statistics. They do not establish causality, do not support trading or order generation, and do not control for confounding news. Daily data cannot measure the intraday first response. Missing observations are omitted rather than forward-filled.",
        "",
    ]
    if provenance:
        lines.extend(["## Data provenance", "", provenance, ""])
    usable = daily.dropna(subset=["post_return"])
    lines.extend(["## Daily event metrics", ""])
    if usable.empty:
        lines.append("No complete daily event windows were available.")
    else:
        show = usable[["event_id", "event_type", "asset", "event_trading_date", "pre_return", "day0_close_return", "post_return", "post_realized_vol", "window_max_drawdown", "overlap_flag"]].copy()
        for col in ["pre_return", "day0_close_return", "post_return", "post_realized_vol", "window_max_drawdown"]:
            show[col] = show[col].map(_fmt_pct)
        lines.append(show.to_markdown(index=False))
    lines.extend(["", "## Descriptive daily rankings", ""])
    if rankings is None or rankings.empty:
        lines.append("No complete daily windows were available to rank.")
    else:
        top = rankings.sort_values(["asset", "asset_abs_post_rank"]).groupby("asset").head(5).copy()
        top = top[["asset", "asset_abs_post_rank", "event_id", "event_trading_date", "post_return", "cross_asset_abs_rank", "overlap_flag"]]
        top["post_return"] = top["post_return"].map(_fmt_pct)
        lines.append("Top five rows per asset by absolute day-level post-window close return. Rank position is descriptive only.")
        lines.append("")
        lines.append(top.to_markdown(index=False))
    lines.extend(["", "## Cross-asset alignment", ""])
    if cross_asset.empty:
        lines.append("No complete cross-event comparison was available.")
    else:
        ca = cross_asset.copy()
        for col in ca.columns:
            if col.endswith("_post_return") or col == "cross_asset_dispersion":
                ca[col] = ca[col].map(_fmt_pct)
        lines.append(ca.to_markdown(index=False))
    lines.extend([
        "",
        "## Method notes",
        "",
        "- Day 0 is the first observed regular trading session able to incorporate the event; after-close, weekend, and holiday events roll to the next observed session.",
        "- Returns are close-to-close because cached public histories are daily close series. Premarket CPI releases and intraday FOMC announcements therefore have different information exposure within day 0, which this report cannot separate.",
        "- Realized-volatility proxy is the sample standard deviation of observed daily close returns in each window, annualized by sqrt(252).",
        "- Overlap flags mean event windows intersect. They are descriptive warnings, not proof of contamination.",
    ])
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return path
