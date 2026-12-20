"""tests/test_spoof_trials.py - the trial results script (Member 4)."""
from eval import run_spoof_trials as st

LOG = """2026-12-19 20:21:17  FAIL face_lost         turn_left,turn_right                failed during step 1 (turn_left)
2026-12-19 21:39:43  real   PASS                   turn_left,turn_right,blink
2026-12-19 21:40:03  real   PASS                   open_mouth,blink,look_down
2026-12-19 21:40:15  real   FAIL timeout           blink,look_down                     timed out on blink (progress 1/2)
2026-12-19 21:41:51  photo  FAIL timeout           open_mouth,blink,turn_right         timed out on open_mouth (progress 0/3)
2026-12-19 21:42:06  video  FAIL wrong_action      open_mouth,look_down                did look_up instead of open_mouth
"""


def test_parse_skips_old_unlabelled_lines(tmp_path):
    p = tmp_path / "log.txt"
    p.write_text(LOG)
    rows = st.parse(p)
    assert len(rows) == 5
    assert [r["label"] for r in rows] == ["real", "real", "real", "photo", "video"]
    assert rows[2]["reason"] == "timeout" and not rows[2]["passed"]


def test_summary_rates(tmp_path):
    p = tmp_path / "log.txt"
    p.write_text(LOG)
    text = st.summarise(st.parse(p))
    assert "1/3 = 33.3%" in text          # BPCER
    assert "0/2 = 0.0%" in text           # APCER


def test_main_writes_outputs(tmp_path):
    p = tmp_path / "log.txt"
    p.write_text(LOG)
    out = tmp_path / "results"
    assert st.main(p, out) == 0
    for name in ("liveness_summary.md", "liveness_trials.csv", "liveness_trials.png"):
        assert (out / name).exists()
