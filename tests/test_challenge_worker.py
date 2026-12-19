"""tests/test_challenge_worker.py - the background worker used by the screens (Member 4).

Uses a fake camera and fake landmarks, so no webcam or window is needed.
Run from the repo root:   python -m pytest tests -v
"""
import queue
import sys
import types

import numpy as np
import pytest

from liveness import challenges as ch

cv2 = pytest.importorskip("cv2")


def _fake_metrics_module(script):
    """Replace liveness.metrics.all_metrics with one that follows a script of poses."""
    state = {"i": 0}

    def all_metrics(lm, shape):
        i = state["i"]
        state["i"] += 1
        return script(i)

    mod = types.ModuleType("liveness.metrics")
    mod.all_metrics = all_metrics
    return mod


def _run_worker(monkeypatch, script, actions, capture_after=0, max_frames=600):
    monkeypatch.setitem(sys.modules, "liveness.metrics", _fake_metrics_module(script))
    from ui.screens.challenge_worker import ChallengeWorker

    t = {"now": 0.0}
    monkeypatch.setattr(ch.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr("ui.screens.challenge_worker.time.sleep", lambda s: None)

    frames = {"n": 0}

    def source():
        frames["n"] += 1
        t["now"] += 1 / 15
        if frames["n"] > max_frames:
            raise RuntimeError("too many frames")
        return np.zeros((48, 64, 3), np.uint8)

    q = queue.Queue()
    w = ChallengeWorker(q, actions=actions, capture_after=capture_after,
                        frame_source=source, landmark_fn=lambda f: np.zeros((478, 3)))
    w.run()  # run in this thread for the test
    msgs = []
    while not q.empty():
        msgs.append(q.get())
    return msgs


N = {"eye": 0.30, "mouth": 0.02, "yaw": 0.50, "pitch": 0.50}


def test_worker_passes_and_captures_enrol_frames(monkeypatch):
    def script(i):
        if 40 <= i < 50:
            return dict(N, yaw=0.75)      # turn left
        if 60 <= i < 70:
            return dict(N, mouth=0.5)     # open mouth
        return N

    msgs = _run_worker(monkeypatch, script, ["turn_left", "open_mouth"], capture_after=10)
    kinds = [m[0] for m in msgs]
    assert kinds[-1] == "done"
    result = msgs[-1][1]
    assert result.passed
    assert len(result.frames) >= 10
    assert "frame" in kinds


def test_worker_reports_failure(monkeypatch):
    msgs = _run_worker(monkeypatch, lambda i: N, ["blink", "turn_left"])
    result = msgs[-1][1]
    assert msgs[-1][0] == "done" and not result.passed and result.reason == "timeout"


def test_worker_reports_camera_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "liveness.metrics", _fake_metrics_module(lambda i: N))
    from ui.screens.challenge_worker import ChallengeWorker

    def broken():
        raise RuntimeError("Could not open the webcam")

    q = queue.Queue()
    ChallengeWorker(q, actions=["blink"], frame_source=broken, landmark_fn=lambda f: None).run()
    kind, message = q.get()
    assert kind == "error" and "webcam" in message
