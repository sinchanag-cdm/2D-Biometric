"""eval/simulated_light_test.py - tries and successes in bad light, on public photos.

SIMULATED: the bad light is painted onto Labeled Faces in the Wild (LFW) photos by
eval/light_sim.py. For real numbers from your own webcam use eval/light_test.py.

    python eval/simulated_light_test.py --photos <folder with one sub-folder per person>

For each person with at least 8 clear photos: 5 photos register the face, the other 3 are
unlock tries. Each of those 3 is tested in every light. A try is a success only if the
picture passes the app's quality check AND the match reaches MATCH_THRESHOLD.
Each try is also compared with every OTHER person, to count strangers let in.
"""
import argparse
import json
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from eval.light_sim import LIGHTS, relight  # noqa: E402

REGISTER, TRIES = 5, 3
SEGMENTER = ROOT / "models" / "selfie_segmenter.tflite"


def as_webcam(path):
    """A 250x250 photo placed in a 640x480 frame, like somebody sitting at a laptop."""
    img = cv2.resize(cv2.imread(str(path)), (480, 480), interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(img, 0, 0, 80, 80, cv2.BORDER_REPLICATE)


def person_mask(frame, _cache={}):
    if not SEGMENTER.exists():
        return None
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision
    if "s" not in _cache:
        _cache["s"] = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=BaseOptions(model_asset_path=str(SEGMENTER)), output_confidence_masks=True))
    rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    result = _cache["s"].segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    return result.confidence_masks[-1].numpy_view().squeeze().copy()


def one_person(args):
    """(name, photo names, template, [(light, reason, embedding or None), ...]) or None."""
    from face import match_model
    from face.detect import analyze_frame
    folder, wanted = args
    files = [folder / w for w in wanted] if wanted else sorted(folder.glob("*.jpg"))[:40]
    good = []
    for f in files:
        frame = as_webcam(f)
        info = analyze_frame(frame)
        if info["ok"]:
            good.append((f.name, frame, info["landmarks"]))
        if len(good) == REGISTER + TRIES:
            break
    if len(good) < REGISTER + TRIES:
        return None
    template = np.mean(match_model.embed_faces([match_model.align(f, lm) for _, f, lm in good[:REGISTER]]), axis=0)
    template /= np.linalg.norm(template)
    tries, crops = [], []
    for name, frame, lm in good[REGISTER:]:
        mask = person_mask(frame)
        for light in LIGHTS:
            rng = np.random.default_rng(zlib.crc32((name + light).encode()))
            dark = relight(frame, lm, light, rng, mask)
            info = analyze_frame(dark)
            if info["ok"]:
                crops.append(match_model.align(dark, info["landmarks"]))
            tries.append([light, info["reason"], None])
    embs = iter(match_model.embed_faces(crops) if crops else [])
    for t in tries:
        if t[1] == "ok":
            t[2] = next(embs)
    return folder.name, [g[0] for g in good], template, tries


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--photos", type=Path, required=True)
    ap.add_argument("--list", type=Path, help="JSON file: use exactly these photos (made if missing)")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--threshold", type=float)
    ap.add_argument("--out", type=Path, default=ROOT / "eval" / "results" / "simulated_light_test.csv")
    args = ap.parse_args()
    from face.face_key import MATCH_THRESHOLD
    threshold = args.threshold or MATCH_THRESHOLD

    if args.list and args.list.exists():
        jobs = [(args.photos / p, names) for p, names in json.loads(args.list.read_text()).items()]
    else:
        jobs = [(d, None) for d in sorted(args.photos.iterdir())
                if d.is_dir() and len(list(d.glob("*.jpg"))) >= REGISTER + TRIES]
    with ProcessPoolExecutor(args.jobs) as pool:
        people = [r for r in pool.map(one_person, jobs, chunksize=4) if r]
    if args.list and not args.list.exists():
        args.list.write_text(json.dumps({p[0]: p[1] for p in people}))

    templates = np.stack([p[2] for p in people])
    print(f"{len(people)} people, match threshold {threshold}, SIMULATED light on public photos\n")
    lines = ["light,tries,successes,success_%,refused_picture_not_usable,refused_no_match,"
             "stranger_tries,strangers_let_in"]
    print(f"{'light':<28}{'tries':>6}{'success':>9}{'%':>7}{'bad picture':>13}{'no match':>10}"
          f"{'stranger tries':>16}{'let in':>8}")
    for light in LIGHTS:
        tries = ok = bad = s_tries = s_in = 0
        for i, (_, _, _, results) in enumerate(people):
            for name, _reason, emb in results:
                if name != light:
                    continue
                tries += 1
                s_tries += len(people) - 1
                if emb is None:
                    bad += 1
                    continue
                accepted = templates @ emb >= threshold
                ok += bool(accepted[i])
                s_in += int(accepted.sum() - accepted[i])
        pct = 100 * ok / tries
        print(f"{light:<28}{tries:>6}{ok:>9}{pct:>7.1f}{bad:>13}{tries - ok - bad:>10}{s_tries:>16}{s_in:>8}")
        lines.append(f'"{light}",{tries},{ok},{pct:.1f},{bad},{tries - ok - bad},{s_tries},{s_in}')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n")
    print(f"\nSaved in {args.out}")


if __name__ == "__main__":
    main()
