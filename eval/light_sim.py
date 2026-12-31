"""eval/light_sim.py - make a normal face photo look like bad webcam light (for testing).

A laptop webcam sets ONE exposure for the whole picture. With a window or lamp behind you
it turns the exposure down, so the background is white and the face goes dark, grainy and
washed out. relight() does the same to a photo, in linear light:

  1. find the person (MediaPipe selfie segmentation, or an oval around the face)
  2. darken the person, make the background very bright
  3. add glare (light spilling from the background over the face) and sensor noise

These are SIMULATED pictures. Use eval/light_test.py for real numbers from your webcam.
"""
import cv2
import numpy as np

# name: (face exposure, background brightness, glare, one side only)
LIGHTS = {
    "normal light": None,
    "background light, mild": (0.45, 1.2, 0.02, False),
    "background light, strong": (0.18, 2.5, 0.03, False),
    "background light, extreme": (0.07, 4.0, 0.04, False),
    "light from one side": (0.15, 0.5, 0.01, True),
    "dim room": (0.12, 0.12, 0.0, False),
}


def face_oval_mask(shape, landmarks):
    """Rough head-and-shoulders mask, used when no segmentation model is given."""
    h, w = shape[:2]
    pts = landmarks[:, :2] * [w, h]
    (x1, y1), (x2, y2) = pts.min(axis=0), pts.max(axis=0)
    cx, cy, fw, fh = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
    mask = np.zeros((h, w), np.uint8)
    cv2.ellipse(mask, (int(cx), int(cy - 0.08 * fh)), (int(0.62 * fw), int(0.70 * fh)), 0, 0, 360, 255, -1)
    cv2.ellipse(mask, (int(cx), int(y2 + 0.9 * fh)), (int(1.3 * fw), int(0.95 * fh)), 0, 0, 360, 255, -1)
    return mask.astype(np.float32) / 255


def relight(frame, landmarks, light, rng, mask=None):
    """Return `frame` as a webcam would see it in the given light (a key of LIGHTS)."""
    if LIGHTS[light] is None:
        return frame
    exposure, background, glare, one_side = LIGHTS[light]
    h, w = frame.shape[:2]
    mask = face_oval_mask(frame.shape, landmarks) if mask is None else mask
    mask = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 3)[..., None]
    lin = (frame.astype(np.float32) / 255) ** 2.2
    gain = np.full((h, w, 1), exposure, np.float32)
    if one_side:                                  # bright on one cheek, dark on the other
        xs = landmarks[:, 0] * w
        ramp = np.clip((np.arange(w) - xs.min()) / max(xs.max() - xs.min(), 1), 0, 1)
        gain = (exposure + (1.1 - exposure) * ramp ** 2).astype(np.float32)[None, :, None].repeat(h, 0)
    dim = background < 0.3
    back = lin * background if dim or one_side else 0.35 * background + 0.65 * lin * background
    out = lin * gain * mask + back * (1 - mask)
    if glare:
        out = out + glare * cv2.GaussianBlur(np.clip(out, 0, 4), (0, 0), 40)
    out = np.clip(out, 0, 1)
    out = out + rng.normal(size=out.shape).astype(np.float32) * np.sqrt(out * 4e-4 + 4e-6)
    out = (np.clip(out, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)
    ok, jpg = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 85])   # webcams send JPEG
    return cv2.imdecode(jpg, cv2.IMREAD_COLOR) if ok else out
