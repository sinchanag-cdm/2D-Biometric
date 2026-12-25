"""Tests for eval/run_timing.py in stub mode using temporary directories only."""
import csv

from eval import run_timing


def test_run_timing_stub_mode_two_runs(tmp_path):
    rc = run_timing.main(["--runs", "2", "--out-dir", str(tmp_path)])
    assert rc == 0

    csv_file = tmp_path / "timing.csv"
    md_file = tmp_path / "timing.md"
    assert csv_file.is_file()
    assert md_file.is_file()

    md_text = md_file.read_text(encoding="utf-8")
    assert "# FaceVault Timing Evaluation" in md_text
    assert "File lock (100 KB)" in md_text
    assert "File unlock (50 MB)" in md_text
    assert "HOTP generate" in md_text
    assert "TOTP verify" in md_text

    data_lines = [ln for ln in csv_file.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    rows = list(csv.DictReader(data_lines))
    assert len(rows) >= 15
    assert all(r["warm_runs"] == "2" for r in rows)
