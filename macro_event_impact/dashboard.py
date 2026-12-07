"""Local Streamlit dashboard. Run: streamlit run macro_event_impact/dashboard.py"""
from __future__ import annotations

import sys
from pathlib import Path

# Streamlit executes this file with the package directory rather than the
# project root on sys.path; make the local package importable without install.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import plotly.express as px
import streamlit as st

from macro_event_impact.analytics import AssetSpec, cross_asset_summary, daily_event_metrics, rank_daily_events
from macro_event_impact.schema import SchemaError, load_daily_csv

st.set_page_config(page_title="Macro Event Impact Lab", layout="wide")
st.title("Macro Event Impact Lab")
st.caption("Descriptive historical event windows only — no causal claims, no trading or order functionality.")

root = PROJECT_ROOT
fixtures = root / "data" / "fixtures"
default_events = fixtures / "macro_events_2024.csv"
default_cache = root / "data" / "cache"
cache_by_series: dict[str, Path] = {}
for cached in sorted(default_cache.glob("*.csv"), key=lambda path: (path.stat().st_mtime_ns, path.name)):
    if not cached.name.endswith(".raw.csv"):
        cache_by_series[cached.name.split("_", 1)[0]] = cached

with st.sidebar:
    st.header("Inputs")
    source = st.radio(
        "Data source", ["Synthetic demo", "Local cache or CSVs"],
        index=int(bool(cache_by_series)),
    )
    is_demo = source == "Synthetic demo"
    if not is_demo:
        event_file = st.file_uploader("Events CSV", type=["csv"])
        uploads = st.file_uploader("Daily asset CSV files (date,close)", type=["csv"], accept_multiple_files=True)
    pre_days = st.slider("Pre-event trading days", 1, 20, 5)
    post_days = st.slider("Post-event trading days", 1, 20, 5)
    exclude = st.checkbox("Exclude overlapping event windows", value=False)

try:
    if is_demo:
        st.warning("Synthetic demo: the prices and events below are simulated, not market observations.")
        event_path = fixtures / "synthetic_events.csv"
        assets = [AssetSpec("SYNTH", fixtures / "synthetic_daily.csv")]
    else:
        event_path = default_events if event_file is None else event_file
        if uploads:
            # Read uploads in memory. A filename is a label, not a filesystem path.
            assets = [AssetSpec(Path(upload.name).stem.upper(), upload) for upload in uploads]
            if len({asset.asset_id for asset in assets}) != len(assets):
                raise ValueError("Daily CSV filenames must have distinct asset names.")
        else:
            assets = [AssetSpec(series, path) for series, path in sorted(cache_by_series.items())]
        if not assets:
            st.warning("No cached or uploaded assets found. Download data, upload CSV files, or select Synthetic demo.")
            st.stop()
    daily = daily_event_metrics(event_path, assets, pre_days=pre_days, post_days=post_days, exclude_overlaps=exclude)
    ca = cross_asset_summary(daily)
    rankings = rank_daily_events(daily)
except (SchemaError, ValueError, FileNotFoundError) as exc:
    st.error(str(exc))
    st.stop()

left, right = st.columns([2, 1])
with left:
    st.subheader("Event-window metrics")
    st.dataframe(daily, width="stretch", hide_index=True)
with right:
    complete = daily["post_return"].notna().sum()
    st.metric("Complete event/asset windows", f"{complete}/{len(daily)}")
    st.metric("Assets", len(assets))
    st.metric("Overlapping windows flagged", int(daily["overlap_flag"].sum()))

st.subheader("Descriptive daily rankings")
st.caption("Ranked by absolute day-level post-window close return within each asset; not significance or causality.")
st.dataframe(rankings, width="stretch", hide_index=True)

st.subheader("Cross-asset event alignment")
st.dataframe(ca, width="stretch", hide_index=True)

usable = daily.dropna(subset=["post_return"])
if not usable.empty:
    selected = st.selectbox("Event for detail chart", usable["event_id"].unique())
    detail = usable[usable["event_id"] == selected].copy()
    fig = px.bar(detail, x="asset", y="post_return", color="asset", title=f"Post-window close-to-close return: {selected}")
    fig.update_layout(yaxis_tickformat=".1%", showlegend=False)
    st.plotly_chart(fig, width="stretch")

    st.subheader("Normalized daily closes around selected event")
    series_frames = []
    date_by_asset = dict(zip(detail["asset"], detail["event_trading_date"]))
    for spec in assets:
        event_date = pd.Timestamp(date_by_asset.get(spec.asset_id, detail.iloc[0]["event_trading_date"])).date()
        frame = load_daily_csv(spec.path)
        positions = frame.index[frame["date"] == event_date].tolist()
        if not positions:
            continue
        pos = positions[0]
        lo, hi = max(0, pos - pre_days - 1), min(len(frame), pos + post_days + 1)
        w = frame.iloc[lo:hi].copy()
        base = float(frame.iloc[pos - 1 if pos else pos]["close"])
        w["relative_day"] = range(-(pos - lo), hi - pos)
        w["normalized_close"] = w["close"] / base
        w["asset"] = spec.asset_id
        series_frames.append(w)
    if series_frames:
        lines = pd.concat(series_frames)
        fig2 = px.line(lines, x="relative_day", y="normalized_close", color="asset", markers=True)
        fig2.add_vline(x=0, line_dash="dash", line_color="white" if st.get_option("theme.base") == "dark" else "black")
        st.plotly_chart(fig2, width="stretch")

st.download_button("Download metrics CSV", daily.to_csv(index=False), file_name="daily_event_metrics.csv", mime="text/csv")
st.info("Daily bars are close-level observations. They cannot measure minute-level first response; import validated timestamped intraday CSV through the CLI for threshold timing.")
