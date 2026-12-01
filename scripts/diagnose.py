"""scripts/diagnose.py - find out why same-person and different-person scores overlap.

Usage (from the project root):
    python scripts/diagnose.py            # uses Facenet
    python scripts/diagnose.py SFace      # or another DeepFace model name

Reads data/frames/<person>_<condition>/*.png (made by capture_frames.py).
Writes contact sheets to data/diagnose/ (they show faces: keep them private, never commit).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2
import numpy as np
from deepface import DeepFace

from face.detect import analyze_frame

FRAMES_DIR = ROOT / "data" / "frames"
OUT_DIR = ROOT / "data" / "diagnose"
MODEL = sys.argv[1] if len(sys.argv) > 1 else "Facenet"
FONT = cv2.FONT_HERSHEY_SIMPLEX


def person(name):
    return name.split("_")[0]


def condition(name):
    return name.split("_", 1)[1]


def embed(crop):
    result = DeepFace.represent(img_path=crop, model_name=MODEL, detector_backend="skip",
                                enforce_detection=False, align=False)
    first = result[0]
    if isinstance(first, list):
        first = first[0]
    v = np.asarray(first["embedding"], dtype=np.float64)
    return v / np.linalg.norm(v)


def load_sessions():
    sessions = {}
    if not FRAMES_DIR.exists():
        raise SystemExit("No data/frames/ folder. Run capture_frames.py first.")
    for folder in sorted(p for p in FRAMES_DIR.iterdir() if p.is_dir() and "_" in p.name):
        crops, bright, sharp, width = [], [], [], []
        for path in sorted(folder.glob("*.png")):
            frame = cv2.imread(str(path))
            if frame is None:
                continue
            info = analyze_frame(frame)
            if not info["ok"]:
                continue
            x1, y1, x2, y2 = info["box"]
            crops.append(frame[y1:y2, x1:x2].copy())
            bright.append(info["brightness"])
            sharp.append(info["sharpness"])
            width.append(x2 - x1)
        if len(crops) >= 5:
            sessions[folder.name] = {"crops": crops, "bright": bright, "sharp": sharp, "width": width}
        else:
            print(f"{folder.name}: skipped (fewer than 5 usable frames)")
    return sessions


def tile(crops, cols, labels=None, size=160):
    tiles = []
    for i, c in enumerate(crops):
        t = cv2.resize(c, (size, size))
        if labels:
            cv2.putText(t, labels[i], (4, 16), FONT, 0.45, (0, 255, 255), 1)
        tiles.append(t)
    while len(tiles) % cols:
        tiles.append(np.zeros((size, size, 3), np.uint8))
    rows = [np.hstack(tiles[r:r + cols]) for r in range(0, len(tiles), cols)]
    return np.vstack(rows)


def save_sheets(sessions):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    names = list(sessions)
    overview = tile([sessions[n]["crops"][0] for n in names], 5, labels=names)
    cv2.imwrite(str(OUT_DIR / "overview.jpg"), overview)
    for n in names:
        cv2.imwrite(str(OUT_DIR / f"{n}_sheet.jpg"), tile(sessions[n]["crops"][:10], 5))
    print(f"Contact sheets saved in {OUT_DIR}  (open overview.jpg first)")


def unit_rows(m):
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def evaluate(embs):
    genuine, impostor = [], []
    for enrol, e in embs.items():
        if not condition(enrol).startswith("normal"):
            continue
        t = e.mean(axis=0)
        t /= np.linalg.norm(t)
        for test, te in embs.items():
            if test == enrol:
                continue
            sims = te @ t
            (genuine if person(test) == person(enrol) else impostor).extend(sims.tolist())
    return np.array(genuine), np.array(impostor)


def summarise(label, genuine, impostor):
    if len(genuine) == 0 or len(impostor) == 0:
        print(f"{label}: not enough genuine or impostor pairs")
        return
    dprime = (genuine.mean() - impostor.mean()) / np.sqrt(0.5 * (genuine.var() + impostor.var()))
    best = None
    for t in np.arange(-1.0, 1.001, 0.01):
        frr, far = float(np.mean(genuine < t)), float(np.mean(impostor >= t))
        if best is None or frr + far < best[1] + best[2]:
            best = (float(t), frr, far)
    print(f"{label:<22} n_gen={len(genuine):>4} n_imp={len(impostor):>4} "
          f"mean_G={genuine.mean():.3f} mean_I={impostor.mean():.3f} d-prime={dprime:.2f} "
          f"best_t={best[0]:.2f} FRR={100 * best[1]:.1f}% FAR={100 * best[2]:.1f}%")


def template_matrix(title, embs):
    names = list(embs)
    temps = []
    for n in names:
        t = embs[n].mean(axis=0)
        temps.append(t / np.linalg.norm(t))
    print(f"\n{title}")
    width = max(len(n) for n in names) + 2
    print(" " * width + "".join(f"{n[:12]:>14}" for n in names))
    for i, a in enumerate(names):
        print(f"{a:<{width}}" + "".join(f"{float(temps[i] @ temps[j]):>14.3f}" for j in range(len(names))))


def main():
    sessions = load_sessions()
    if len(sessions) < 2:
        raise SystemExit("Need at least two usable sessions.")
    print(f"Model: {MODEL}\n")

    print("Per-session image stats (mean over usable frames)")
    print(f"{'session':<22}{'frames':>7}{'brightness':>12}{'sharpness':>11}{'face width px':>15}")
    for n, s in sessions.items():
        print(f"{n:<22}{len(s['crops']):>7}{np.mean(s['bright']):>12.0f}"
              f"{np.mean(s['sharp']):>11.0f}{np.mean(s['width']):>15.0f}")

    save_sheets(sessions)

    print("\nComputing embeddings ...")
    embs = {n: np.stack([embed(c) for c in s["crops"]]) for n, s in sessions.items()}

    template_matrix("Template-to-template cosine similarity (raw)", embs)

    mu = np.vstack(list(embs.values())).mean(axis=0)
    centred = {n: unit_rows(e - mu) for n, e in embs.items()}
    template_matrix("Template-to-template cosine similarity (mean-centred)", centred)

    print("\nFrame-vs-template evaluation (templates from 'normal' sessions only)")
    summarise("raw", *evaluate(embs))
    summarise("mean-centred", *evaluate(centred))
    print("\nCentring uses the average of ALL frames, including the test frames, so its result is"
          " optimistic. It is only a clue about where the problem is.")


if __name__ == "__main__":
    main()