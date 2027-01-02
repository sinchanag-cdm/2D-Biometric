"""eval/light_sim.py - paint different light onto a normal face photo (for testing only).

A laptop webcam sets ONE exposure for the whole picture. With a window or lamp behind you it
turns the exposure down, so the face goes dark and grainy. Bulbs and LEDs also change the
colours. relight() does this to a photo in linear light: exposure and colour of the person,
brightness of the background, glare, one-sided light, sensor noise and JPEG.

These pictures are SIMULATED. Only tries in front of your own webcam show how it does there.
"""
import cv2
import numpy as np

# exposure of the face, brightness behind it, glare, from one side only, (blue, green, red), contrast
LIGHTS = {
    "normal": None,
    "morning sun from the side": (0.25, 0.8, 0.02, True, (0.80, 0.97, 1.12), 1.0),
    "warm bulb": (0.55, 0.45, 0.0, False, (0.38, 0.78, 1.20), 1.0),
    "white LED": (1.15, 1.10, 0.0, False, (1.18, 1.03, 0.88), 1.0),
    "evening, dim": (0.16, 0.10, 0.0, False, (0.70, 0.90, 1.08), 1.0),
    "very dim": (0.07, 0.06, 0.0, False, (0.80, 0.95, 1.05), 1.0),
    "window behind": (0.18, 2.5, 0.03, False, (1, 1, 1), 1.0),
    "too bright": (2.2, 2.0, 0.02, False, (1, 1, 1), 1.0),
    "low contrast": (0.70, 0.70, 0.0, False, (1, 1, 1), 0.45),
}


def face_oval_mask(shape, landmarks):
    """Rough head-and-shoulders mask."""
    h, w = shape[:2]
    pts = landmarks[:, :2] * [w, h]
    (x1, y1), (x2, y2) = pts.min(axis=0), pts.max(axis=0)
    cx, cy, fw, fh = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
    mask = np.zeros((h, w), np.uint8)
    cv2.ellipse(mask, (int(cx), int(cy - 0.08 * fh)), (int(0.62 * fw), int(0.70 * fh)), 0, 0, 360, 255, -1)
    cv2.ellipse(mask, (int(cx), int(y2 + 0.9 * fh)), (int(1.3 * fw), int(0.95 * fh)), 0, 0, 360, 255, -1)
    return mask.astype(np.float32) / 255


def relight(frame, landmarks, light, rng):
    """`frame` as a webcam would see it in the given light (a key of LIGHTS)."""
    if LIGHTS[light] is None:
        return frame
    exposure, behind, glare, one_side, colour, contrast = LIGHTS[light]
    h, w = frame.shape[:2]
    mask = cv2.GaussianBlur(face_oval_mask(frame.shape, landmarks), (0, 0), 3)[..., None]
    lin = (frame.astype(np.float32) / 255) ** 2.2
    gain = np.full((h, w, 1), exposure, np.float32)
    if one_side:                                  # bright on one cheek, dark on the other
        xs = landmarks[:, 0] * w
        ramp = np.clip((np.arange(w) - xs.min()) / max(xs.max() - xs.min(), 1), 0, 1)
        gain = (exposure + (1.3 - exposure) * ramp ** 2).astype(np.float32)[None, :, None].repeat(h, 0)
    back = lin * behind if behind < 1.5 else 0.35 * behind + 0.65 * lin * behind
    out = (lin * gain * mask + back * (1 - mask)) * np.array(colour, np.float32)
    if glare:
        out = out + glare * cv2.GaussianBlur(np.clip(out, 0, 4), (0, 0), 40)
    out = np.clip(out, 0, 1)
    out = np.clip(out + rng.normal(size=out.shape).astype(np.float32) * np.sqrt(out * 4e-4 + 4e-6), 0, 1)
    shown = out ** (1 / 2.2)
    if contrast != 1:
        shown = 0.5 + (shown - 0.5) * contrast
    ok, jpg = cv2.imencode(".jpg", (np.clip(shown, 0, 1) * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return cv2.imdecode(jpg, cv2.IMREAD_COLOR) if ok else frame
