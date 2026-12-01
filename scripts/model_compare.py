"""scripts/model_compare.py - compare embedding models and alignment on saved frames.

Usage (from the project root):   python scripts/model_compare.py

Reads data/frames/<person>_<condition>/*.png (made by capture_frames.py).
- Templates are built only from sessions whose condition starts with "normal".
- Every other session (any person, any condition) is tested against each template.
- Same person = genuine, different person = impostor.
The first run of each model downloads its weights (internet needed once).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2
import numpy as np
from deepface import DeepFace

from face.detect import analyze_frame, face_box

FRAMES_DIR = ROOT / "data" / "frames"

# (model name, use eye-level alignment)
CONFIGS = [
    ("Facenet", False),
    ("Facenet", True),
    ("Facenet512", False),
    ("Facenet512", True),
    ("ArcFace", True),
    ("SFace", True),
]

RIGHT_EYE_OUTER = 33    # MediaPipe landmark indices
LEFT_EYE_OUTER = 263


def person(name):
    return name.split("_")[0]


def condition(name):
    return name.split("_", 1)[1]


def aligned_crop(frame, landmarks):
    """Rotate the frame so the eyes are level, then crop around the rotated landmarks."""
    h, w = frame.shape[:2]
    pts = landmarks[:, :2] * np.array([w, h], dtype=np.float32)
    p1, p2 = pts[RIGHT_EYE_OUTER], pts[LEFT_EYE_OUTER]
    angle = float(np.degrees(np.arctan2(p2[1] - p1[1], p2[0] - p1[0])))
    cx, cy = pts.mean(axis=0)
    m = cv2.getRotationMatrix2D((float(cx), float(cy)), angle, 1.0)
    rotated = cv2.warpAffine(frame, m, (w, h))
    pts_rot = np.hstack([pts, np.ones((len(pts), 1), dtype=np.float32)]) @ m.T
    x1, y1, x2, y2 = face_box(pts_rot / np.array([w, h], dtype=np.float32), frame.shape)
    crop = rotated[y1:y2, x1:x2]
    return crop if crop.size else None


def load_crops():
    """Return {session: [(plain_crop, aligned_crop), ...]} for frames that pass the checks."""
    sessions = {}
    for folder in sorted(p for p in FRAMES_DIR.iterdir() if p.is_dir() and "_" in p.name):
        crops = []
        for path in sorted(folder.glob("*.png")):
            frame = cv2.imread(str(path))
            if frame is None:
                continue
            info = analyze_frame(frame)
            if not info["ok"]:
                continue
            x1, y1, x2, y2 = info["box"]
            plain = frame[y1:y2, x1:x2].copy()
            aligned = aligned_crop(frame, info["landmarks"])
            if aligned is None:
                continue
            crops.append((plain, aligned))
        if len(crops) >= 5:
            sessions[folder.name] = crops
            print(f"{folder.name}: {len(crops)} usable frames")
        else:
            print(f"{folder.name}: skipped (fewer than 5 usable frames)")
    return sessions


def embed(crop, model):
    result = DeepFace.represent(img_path=crop, model_name=model, detector_backend="skip",
                                enforce_detection=False, align=False)
    first = result[0]
    if isinstance(first, list):
        first = first[0]
    v = np.asarray(first["embedding"], dtype=np.float64)
    return v / np.linalg.norm(v)


def evaluate(embs):
    genuine, impostor = [], []          # genuine entries are (score, condition of tested session)
    for enrol, enrol_embs in embs.items():
        if not condition(enrol).startswith("normal"):
            continue
        template = enrol_embs.mean(axis=0)
        template /= np.linalg.norm(template)
        for test, test_embs in embs.items():
            if test == enrol:
                continue
            sims = test_embs @ template
            if person(test) == person(enrol):
                genuine.extend((float(s), condition(test)) for s in sims)
            else:
                impostor.extend(float(s) for s in sims)
    return genuine, impostor


def main():
    if not FRAMES_DIR.exists():
        raise SystemExit("No data/frames/ folder. Run capture_frames.py first.")
    sessions = load_crops()
    if len({person(n) for n in sessions}) < 2:
        raise SystemExit("Need sessions from at least two different people.")
    if not any(condition(n).startswith("normal") for n in sessions):
        raise SystemExit("Need at least one session whose condition starts with 'normal'.")

    rows = []
    for model, aligned in CONFIGS:
        label = f"{model}{' + align' if aligned else ''}"
        print(f"\nRunning {label} ...")
        try:
            embs = {n: np.stack([embed(c[1 if aligned else 0], model) for c in crops])
                    for n, crops in sessions.items()}
        except Exception as exc:
            print(f"  skipped ({type(exc).__name__}: {exc})")
            continue
        genuine, impostor = evaluate(embs)
        if not genuine or not impostor:
            print("  not enough genuine or impostor pairs")
            continue
        g = np.array([s for s, _ in genuine])
        i = np.array(impostor)
        best = None
        for t in np.arange(-0.2, 1.001, 0.01):
            frr = float(np.mean(g < t))
            far = float(np.mean(i >= t))
            if best is None or frr + far < best[1] + best[2]:
                best = (float(t), frr, far)
        dprime = (g.mean() - i.mean()) / np.sqrt(0.5 * (g.var() + i.var()))
        rows.append((label, len(g), len(i), g.mean(), i.mean(), dprime, *best))
        by_cond = {}
        for score, cond in genuine:
            by_cond.setdefault(cond, []).append(score < best[0])
        print("  FRR by test condition at the best threshold: " +
              ", ".join(f"{c} {100 * np.mean(v):.0f}%" for c, v in sorted(by_cond.items())))

    print("\n" + "=" * 92)
    print(f"{'config':<22}{'n_gen':>6}{'n_imp':>6}{'mean_G':>8}{'mean_I':>8}{'d-prime':>9}"
          f"{'best_t':>8}{'FRR%':>7}{'FAR%':>7}")
    for r in rows:
        print(f"{r[0]:<22}{r[1]:>6}{r[2]:>6}{r[3]:>8.3f}{r[4]:>8.3f}{r[5]:>9.2f}"
              f"{r[6]:>8.2f}{100 * r[7]:>7.1f}{100 * r[8]:>7.1f}")
    print("\nHigher d-prime = better separation. best_t = the threshold with the lowest FRR+FAR.")


if __name__ == "__main__":
    main()