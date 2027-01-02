"""The same person with other glasses or other hair, made from ONE normal face scan.

At registration FaceVault draws glasses and a fringe on the aligned face pictures (in memory, never
saved) and keeps the numbers of those too, encrypted like the rest. So somebody who registers without glasses
is recognised with them, without a second scan. At a check that is almost good enough it also
draws glasses on the new pictures. That helps people who registered WITH glasses and took them off.

The similarity that is needed is the same as always: a stranger has to be as similar as before.
How much it helps, and that strangers stay out: eval/results/LOOKS.md.
"""
import cv2
import numpy as np

# Where face/match_model.py puts the eyes in its 112x112 picture, and the distance between them.
LEFT, RIGHT, EYES = np.array([38.3, 51.7]), np.array([73.5, 51.5]), 35.2
GLASSES = ("thin round", "thick square")
STYLES = (*GLASSES, "fringe", "fringe and glasses")
_ZOOM = 4                    # draw larger, then make it smaller: smooth thin lines


def _glasses(face, round_: bool, thick: float):
    big = cv2.resize(face, None, fx=_ZOOM, fy=_ZOOM, interpolation=cv2.INTER_CUBIC)
    wide, high = (0.36, 0.36) if round_ else (0.43, 0.27)
    corner = 1.0 if round_ else 0.35
    t = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    shape = np.stack([wide * np.sign(np.cos(t)) * np.abs(np.cos(t)) ** corner,
                      high * np.sign(np.sin(t)) * np.abs(np.sin(t)) ** corner + 0.05], axis=1) * EYES
    width, colour = max(1, round(thick * EYES * _ZOOM)), (30, 30, 30)

    def line(a, b):
        cv2.line(big, tuple(int(v * _ZOOM) for v in a), tuple(int(v * _ZOOM) for v in b), colour, width, cv2.LINE_AA)
    for eye in (LEFT, RIGHT):
        cv2.polylines(big, [((eye + shape) * _ZOOM).astype(np.int32)], True, colour, width, cv2.LINE_AA)
    side = np.array([wide * EYES, 0])
    line(LEFT + side, RIGHT - side)                                  # over the nose
    line(LEFT - side, (0, LEFT[1] - 2))                              # to the ears
    line(RIGHT + side, (face.shape[1], RIGHT[1] - 2))
    return cv2.resize(big, face.shape[1::-1], interpolation=cv2.INTER_AREA)


def _fringe(face):
    h, w = face.shape[:2]
    mask = np.zeros((h, w), np.float32)
    edge = [(0, 50), (12, 44), (25, 39), (40, 37), (56, 38), (72, 37), (87, 39), (100, 44), (w, 50)]
    cv2.fillPoly(mask, [np.array([(0, 0), *edge, (w, 0)], np.int32)], 1.0)
    mask = cv2.GaussianBlur(mask, (0, 0), 1)[..., None]
    strands = cv2.GaussianBlur(np.random.default_rng(3).normal(size=(h, w)).astype(np.float32), (0, 0), sigmaX=0.6, sigmaY=5)
    hair = np.array([25, 32, 42]) + strands[..., None] * 60
    return np.clip(face * (1 - mask) + hair * mask, 0, 255).astype(np.uint8)


def draw(face, style: str):
    """face: a picture of match_model.align(). Returns a new one."""
    if style == "thin round":
        return _glasses(face, True, 0.035)
    if style == "thick square":
        return _glasses(face, False, 0.07)
    if style == "fringe":
        return _fringe(face)
    if style == "fringe and glasses":
        return _glasses(_fringe(face), False, 0.05)
    raise ValueError(style)
