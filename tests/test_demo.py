import csv

from macro_event_impact.cli import main


def test_demo_runs_offline_from_another_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "demo"
    assert main(["demo", "--out-dir", str(out_dir)]) == 0
    assert (out_dir / "daily_event_metrics.csv").is_file()
    with (out_dir / "intraday_event_metrics.csv").open(newline="") as csv_file:
        row, = csv.DictReader(csv_file)
    assert row["asset"] == "SYNTH"
    assert row["status"] == "ok"
    assert float(row["time_to_threshold_minutes"]) == 10
    assert "Synthetic" in (out_dir / "report.md").read_text()
