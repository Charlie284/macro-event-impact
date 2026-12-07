"""Command line interface for Macro Event Impact Lab."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .analytics import AssetSpec, cross_asset_summary, daily_event_metrics, intraday_event_metrics, rank_daily_events
from .data import DEFAULT_SERIES, fetch_fred_series
from .reporting import markdown_report, write_csvs


FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="macro-event-lab", description="Descriptive macro event impact analysis on local/public historical data")
    sub = parser.add_subparsers(dest="command", required=True)

    fetch = sub.add_parser("fetch", help="download/cache public FRED daily histories")
    fetch.add_argument("--series", nargs="+", default=list(DEFAULT_SERIES))
    fetch.add_argument("--start", required=True)
    fetch.add_argument("--end", required=True)
    fetch.add_argument("--cache-dir", default="data/cache")

    analyze = sub.add_parser("analyze", help="run event-window analysis and write CSV/report outputs")
    analyze.add_argument("--events", required=True)
    analyze.add_argument("--assets", nargs="+", required=True, help="asset_id=path/to/daily.csv entries")
    analyze.add_argument("--pre-days", type=int, default=5)
    analyze.add_argument("--post-days", type=int, default=5)
    analyze.add_argument("--exclude-overlaps", action="store_true")
    analyze.add_argument("--intraday", help="optional asset_id=path/to/intraday.csv")
    analyze.add_argument("--intraday-timezone", default="America/New_York")
    analyze.add_argument("--intraday-threshold", type=float, default=0.005)
    analyze.add_argument("--allow-extended-hours", action="store_true")
    analyze.add_argument("--out-dir", default="reports/latest")
    analyze.add_argument("--report", default=None)
    demo = sub.add_parser("demo", help="run the offline synthetic daily and intraday example")
    demo.add_argument("--out-dir", default="reports/demo")
    return parser


def _parse_asset(value: str) -> AssetSpec:
    if "=" not in value:
        raise argparse.ArgumentTypeError("assets must use asset_id=path")
    asset_id, path = value.split("=", 1)
    if not asset_id or not Path(path).exists():
        raise argparse.ArgumentTypeError(f"asset file does not exist: {value}")
    return AssetSpec(asset_id, Path(path))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "fetch":
        result = {series: str(fetch_fred_series(series, args.start, args.end, args.cache_dir)) for series in args.series}
        print(json.dumps(result, indent=2))
        return 0

    demo = args.command == "demo"
    if demo:
        # Use the same validation and analysis path as a custom research run.
        args = build_parser().parse_args([
            "analyze", "--events", str(FIXTURES / "synthetic_intraday_events.csv"),
            "--assets", f"SYNTH={FIXTURES / 'synthetic_daily.csv'}",
            "--pre-days", "1", "--post-days", "1",
            "--intraday", f"SYNTH={FIXTURES / 'synthetic_intraday.csv'}",
            "--out-dir", args.out_dir,
        ])
        print("Synthetic demo: simulated prices and events; not market observations.")

    assets = [_parse_asset(x) for x in args.assets]
    daily = daily_event_metrics(
        args.events,
        assets,
        pre_days=args.pre_days,
        post_days=args.post_days,
        exclude_overlaps=args.exclude_overlaps,
    )
    ca = cross_asset_summary(daily)
    rankings = rank_daily_events(daily)
    intraday = None
    if args.intraday:
        asset_id, path = args.intraday.split("=", 1)
        intraday = intraday_event_metrics(
            args.events,
            path,
            asset_id,
            args.intraday_timezone,
            threshold=args.intraday_threshold,
            allow_extended=args.allow_extended_hours,
        )
    paths = write_csvs(daily, ca, args.out_dir, intraday=intraday, rankings=rankings)
    report_path = Path(args.report) if args.report else Path(args.out_dir) / "report.md"
    provenance = "Assets: " + ", ".join(f"{a.asset_id}={a.path}" for a in assets) + f". Events: {args.events}."
    if demo:
        provenance = "Synthetic fixtures only: data/fixtures/synthetic_daily.csv, synthetic_intraday.csv, and synthetic_intraday_events.csv."
    markdown_report(
        daily, ca, report_path, rankings=rankings, provenance=provenance,
        title="Synthetic macro event demo" if demo else "Macro Event Impact Lab report",
    )
    print(f"wrote {paths['daily']}")
    print(f"wrote {paths['cross_asset']}")
    print(f"wrote {paths['rankings']}")
    if intraday is not None:
        print(f"wrote {paths['intraday']}")
    print(f"wrote {report_path}")
    complete = int(daily["post_return"].notna().sum())
    print(f"complete daily event/asset windows: {complete}/{len(daily)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
