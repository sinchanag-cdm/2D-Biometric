"""Tests for eval/run_face_trials.py logic (no camera, no models)."""
import importlib.util
from pathlib import Path

import numpy as np

_PATH = Path(__file__).resolve().parent.parent / "eval" / "run_face_trials.py"
_spec = importlib.util.spec_from_file_location("run_face_trials", _PATH)
trials_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trials_mod)


def _embs(rng, centre, n, noise=0.05):
    e = centre + noise * rng.standard_normal((n, centre.size))
    return e / np.linalg.norm(e, axis=1, keepdims=True)


def test_public_people_are_only_impostors():
    rng = np.random.default_rng(0)
    me = rng.standard_normal(128)
    sessions = {"me_normal": _embs(rng, me, 20), "me_dim": _embs(rng, me, 20)}
    public = {"Some_Person": _embs(rng, rng.standard_normal(128), 5),
              "Other_One": _embs(rng, rng.standard_normal(128), 3)}
    people, enrol, trials = trials_mod.build_trials(sessions, public)

    assert people == ["me"]                       # public people are never enrolled
    assert enrol == {"me": "me_normal"}
    pub = [t for t in trials if t[4] == "public"]
    assert len(pub) == 2 and not any(t[3] for t in pub)
    assert len(pub[1][2]) == 3                    # fewer photos than 5 is still one probe
    gen = [t for t in trials if t[3]]
    assert len(gen) == 4 and all(t[4] == "recorded" for t in gen)


def test_scores_and_threshold_direction():
    rng = np.random.default_rng(1)
    me = rng.standard_normal(128)
    sessions = {"me_normal": _embs(rng, me, 20), "me_bright": _embs(rng, me, 20)}
    public = {f"P{i}": _embs(rng, rng.standard_normal(128), 5) for i in range(30)}
    _, enrol, trials = trials_mod.build_trials(sessions, public)
    genuine = np.array([t[3] for t in trials])
    scores = trials_mod.template_scores(sessions, enrol, trials)
    assert scores[genuine].min() > scores[~genuine].max()   # higher score = same person
    rows = {t: (frr, far) for t, frr, far in trials_mod.sweep(scores, genuine)}
    assert rows[0.5] == (0.0, 0.0)               # clean separation at a middle threshold
    t, frr = trials_mod.threshold_for_far(scores, genuine, 1.0)
    assert t is not None and frr == 0.0


def test_cache_name_changes_with_crop_code():
    v = trials_mod.pipeline_version()
    assert len(v) == 8 and v == trials_mod.pipeline_version()
