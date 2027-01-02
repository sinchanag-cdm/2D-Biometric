"""The picture check and fix_light in different light, and the rates of eval/run_face_trials.py."""
import cv2
import numpy as np
import pytest

from eval.run_face_trials import rates
from face import detect


def _face(level=150.0, contrast=1.0):
    """A drawn face with landmarks that cover it. Enough for the picture check, not for recognition."""
    img = np.full((480, 640, 3), 110, np.uint8)
    cv2.ellipse(img, (320, 240), (110, 140), 0, 0, 360, (165, 185, 215), -1)
    for x in (280, 360):
        cv2.ellipse(img, (x, 210), (18, 9), 0, 0, 360, (30, 30, 30), -1)
    cv2.ellipse(img, (320, 310), (34, 10), 0, 0, 360, (60, 50, 120), -1)
    noise = np.random.default_rng(1).normal(0, 9, img.shape)
    img = np.clip(img + noise, 0, 255)
    img = img * level / 180
    img = img.mean() + (img - img.mean()) * contrast
    t = np.linspace(0, 2 * np.pi, 468, endpoint=False)
    marks = np.stack([(320 + 110 * np.cos(t)) / 640, (240 + 140 * np.sin(t)) / 480, np.zeros(468)], axis=1)
    return np.clip(img, 0, 255).astype(np.uint8), marks.astype(np.float32)


@pytest.mark.parametrize("level,contrast", [(180, 1), (110, 1), (60, 1), (35, 1), (150, 0.45)])
def test_reasonable_light_is_accepted(level, contrast):
    frame, marks = _face(level, contrast)
    assert detect.analyze_frame(frame, marks)["reason"] == "ok"


def test_darkness_and_blur_are_still_refused():
    frame, marks = _face(8)
    assert detect.analyze_frame(frame, marks)["reason"] == "too_dark"
    frame, marks = _face(180)
    assert detect.analyze_frame(cv2.GaussianBlur(frame, (0, 0), 9), marks)["reason"] == "too_blurry"


def test_fix_light_brightens_dark_faces_and_leaves_good_ones_alone():
    good, marks = _face(180)
    assert np.array_equal(detect.fix_light(good, marks), good)
    dark, _ = _face(35)
    fixed = detect.fix_light(dark, marks)
    assert detect._face_grey(fixed, marks).mean() > 2 * detect._face_grey(dark, marks).mean()


def test_rates():
    r = rates([0.9, 0.8, 0.7, 0.4], [0.1, 0.2, 0.3, 0.6], 0.5)
    assert (r["frr"], r["far"], r["accuracy"], r["tries"]) == (0.25, 0.25, 0.75, 4) and r["eer"] == 0.25
    perfect = rates([0.9, 0.8], [0.1, 0.2], 0.5)
    assert (perfect["frr"], perfect["far"], perfect["accuracy"]) == (0, 0, 1)
    assert rates([-1, 0.9], [0.1], 0.5)["frr"] == 0.5          # no face found counts as refused
