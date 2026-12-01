"""scripts/debug_embeddings.py - find out why same-person scores are low.

Usage (from the project root):
    python scripts/debug_embeddings.py data/me.jpeg data/me2.jpeg data/friend.jpeg
    python scripts/debug_embeddings.py --webcam

Method A = our landmark crop, DeepFace detection skipped (what embed.py does now).
Method B = DeepFace's own detector with alignment.
Crops used by method A are saved in data/crops/ so you can look at them.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np
from deepface import DeepFace

from face.detect import analyze_frame, get_face_crop
from face.embed import embed_crop, cosine_similarity, MODEL_NAME

CROPS_DIR = Path(__file__).resolve().parent.parent / "data" / "crops"


def method_a(img, name):
    """Our crop, no DeepFace detection."""
    crop = get_face_crop(img)
    if crop is None:
        print(f"  [A] {name}: {analyze_frame(img)['message']}")
        return None
    CROPS_DIR.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(CROPS_DIR / f"{Path(name).stem}_crop.jpg"), crop)
    return embed_crop(crop)


def method_b(img, name):
    """DeepFace's own detector and alignment."""
    try:
        results = DeepFace.represent(
            img_path=img,
            model_name=MODEL_NAME,
            detector_backend="opencv",
            enforce_detection=False,
            align=True,
        )
    except Exception as exc:
        print(f"  [B] {name}: failed ({exc})")
        return None
    if isinstance(results[0], list):
        results = results[0]
    # keep the largest detected face
    best = max(results, key=lambda r: r["facial_area"]["w"] * r["facial_area"]["h"])
    v = np.asarray(best["embedding"], dtype=np.float64)
    return v / np.linalg.norm(v)


def print_matrix(title, names, embs):
    print(f"\n{title}")
    width = max(len(n) for n in names) + 2
    print(" " * width + "".join(f"{n:>{width}}" for n in names))
    for i, a in enumerate(names):
        row = "".join(f"{cosine_similarity(embs[i], embs[j]):>{width}.3f}" for j in range(len(names)))
        print(f"{a:<{width}}" + row)


def load_inputs(args):
    if args == ["--webcam"]:
        from face.camera import open_camera, read_frame
        cap = open_camera()
        try:
            print("Look at the camera. Capturing frame 1 ...")
            time.sleep(1.0)
            f1 = read_frame(cap)
            print("Capturing frame 2 in 1 second ...")
            time.sleep(1.0)
            f2 = read_frame(cap)
        finally:
            cap.release()
        return ["webcam_1", "webcam_2"], [f1, f2]
    names, images = [], []
    for p in args:
        img = cv2.imread(p)
        if img is None:
            print(f"Skipping {p}: could not read the image")
            continue
        print(f"{Path(p).name}: {img.shape[1]}x{img.shape[0]} pixels")
        names.append(Path(p).name)
        images.append(img)
    return names, images


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit("Give image paths, or --webcam")
    names, images = load_inputs(args)
    if len(images) < 2:
        raise SystemExit("Need at least two usable images.")

    for label, fn in (("Method A (our crop)", method_a), ("Method B (DeepFace detector + align)", method_b)):
        kept_names, kept_embs = [], []
        for n, img in zip(names, images):
            e = fn(img, n)
            if e is not None:
                kept_names.append(n)
                kept_embs.append(e)
        if len(kept_embs) >= 2:
            print_matrix(label, kept_names, kept_embs)
        else:
            print(f"\n{label}: fewer than two usable images")
    print(f"\nCrops saved in {CROPS_DIR} (open them and check they show a full, front-facing face).")


if __name__ == "__main__":
    main()