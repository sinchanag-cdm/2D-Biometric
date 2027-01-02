"""eval/run_face_trials.py - how often is the right person recognised, and is a stranger refused?

    python eval/run_face_trials.py <folder with one sub-folder of photos per person>
    python eval/run_face_trials.py <folder> --part 1/4      several windows at once, then:
    python eval/run_face_trials.py --write                  write the results from all parts

It uses the same steps as the app: find the face, the picture check, align, the face model, an
average of 5 pictures as the registration, and the threshold of face/face_key.py. Made for the
public set "Labeled Faces in the Wild" (funneled). Nothing of your own accounts is used.

  light:       5 photos register a person, 3 OTHER photos are tried in 9 kinds of light (simulated,
               see light_sim.py).
  appearance:  photos taken on different days. Registered without a smile and tried with one, and so on.
               The glasses are drawn on.
  strangers:   1000 more people, each tried against every registered person.

FRR: the right person is refused.  FAR: a stranger is accepted.  EER: where both are the same.
"""
import argparse
import json
import pickle
import random
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

from eval.light_sim import LIGHTS, relight

OUT = ROOT / "eval" / "results"
REGISTER, TRY = 5, 3
MODELS = ("arcface", "facenet")


def webcam(path):
    """A photo with the size and shape of a webcam picture."""
    img = cv2.resize(cv2.imread(str(path)), (480, 480), interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(img, 0, 0, 80, 80, cv2.BORDER_REPLICATE)


def draw_glasses(frame, landmarks):
    """Dark frames, slightly grey lenses and a reflection."""
    out, (h, w) = frame.copy(), frame.shape[:2]
    pts = landmarks[:, :2] * [w, h]
    left, right = pts[[33, 133]].mean(axis=0), pts[[362, 263]].mean(axis=0)
    eye = np.linalg.norm(right - left)
    angle = float(np.degrees(np.arctan2(*(right - left)[::-1])))
    size, thick = (int(eye * 0.42), int(eye * 0.32)), max(2, int(eye * 0.06))
    lenses = out.copy()
    for c in (left, right):
        cv2.ellipse(lenses, tuple(int(v) for v in c), size, angle, 0, 360, (70, 60, 60), -1)
        cv2.ellipse(lenses, (int(c[0] - eye * .12), int(c[1] - eye * .1)), (int(eye * .13), int(eye * .05)), angle - 30,
                    0, 360, (255, 250, 245), -1)
    out = cv2.addWeighted(out, 0.78, lenses, 0.22, 0)
    for c in (left, right):
        cv2.ellipse(out, tuple(int(v) for v in c), size, angle, 0, 360, (25, 22, 20), thick, cv2.LINE_AA)
    way = (right - left) / eye
    for a, b in ((left + way * size[0], right - way * size[0]), (left - way * size[0], pts[127]),
                 (right + way * size[0], pts[356])):
        cv2.line(out, tuple(int(v) for v in a), tuple(int(v) for v in b), (25, 22, 20), thick, cv2.LINE_AA)
    return out


class Look:
    """Numbers of one picture, with the same code as the app."""
    def __init__(self):
        import mediapipe as mp
        import onnxruntime as ort
        from mediapipe.tasks import python as tasks
        from mediapipe.tasks.python import vision

        from face import detect, embed, match_model

        cv2.setNumThreads(1)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        match_model._session = ort.InferenceSession(str(match_model.MODEL_PATH), options,
                                                    providers=["CPUExecutionProvider"])
        self.detect, self.embed, self.match, self.mp = detect, embed, match_model, mp
        self.smiles = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=tasks.BaseOptions(model_asset_path=str(detect.MODEL_PATH)), output_face_blendshapes=True))

    def read(self, frame, old=True):
        landmarks = self.detect.get_landmarks(frame)
        if landmarks is None:
            return None
        check = self.detect.analyze_frame(frame, landmarks)
        row = {"ok": bool(check["ok"]), "reason": check["reason"],
               "arcface": self.match.embed_faces([self.match.align(frame, landmarks)])[0].astype("f4")}
        if old:
            row["facenet"] = self.embed.embed_crop(self.detect.aligned_crop(frame, landmarks)).astype("f4")
        return row

    def about(self, frame, landmarks):
        from liveness.liveness import head_angles

        picture = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                data=np.ascontiguousarray(frame[..., ::-1]))
        found = self.smiles.detect(picture).face_blendshapes
        smile = {c.category_name: c.score for c in found[0]} if found else {}
        return {"smile": (smile.get("mouthSmileLeft", 0) + smile.get("mouthSmileRight", 0)) / 2,
                "turn": float(head_angles(landmarks, frame.shape)[0])}


def measure(folder: Path, part: int, parts: int):
    people = [d for d in sorted(folder.iterdir()) if d.is_dir()]
    photos = {d: sorted(d.glob("*.jpg")) for d in people}
    many = [d for d in people if len(photos[d]) >= 9]
    lit = random.Random(3).sample(many, min(60, len(many)))
    rows = {"light": [], "appearance": [], "strangers": []}
    look = Look()

    for d in lit[part::parts]:
        good = []
        for p in photos[d][:20]:
            frame = webcam(p)
            landmarks = look.detect.get_landmarks(frame)
            if landmarks is not None and look.detect.analyze_frame(frame, landmarks)["ok"]:
                good.append((frame, landmarks))
            if len(good) == REGISTER + TRY:
                break
        if len(good) < REGISTER + TRY:
            continue
        for i, (frame, landmarks) in enumerate(good):
            for light in (LIGHTS if i >= REGISTER else ["normal"]):
                rng = np.random.default_rng(zlib.crc32(f"{d.name}{light}{i}".encode()))
                rows["light"].append({"who": d.name, "i": i, "light": light,
                                      "got": look.read(relight(frame, landmarks, light, rng))})

    for d in random.Random(4).sample(many, min(150, len(many)))[part::parts]:
        for i, p in enumerate(photos[d][:14]):
            frame = webcam(p)
            landmarks = look.detect.get_landmarks(frame)
            got = look.read(frame) if landmarks is not None else None
            if got is None or not got["ok"]:
                continue
            glasses = look.read(draw_glasses(frame, landmarks), old=False)
            rows["appearance"].append({"who": d.name, "i": i, "got": got, **look.about(frame, landmarks),
                                       "glasses": glasses})

    single = [d for d in people if len(photos[d]) == 1]
    for d in random.Random(5).sample(single, min(1000, len(single)))[part::parts]:
        got = look.read(webcam(photos[d][0]))
        if got is not None and got["ok"]:
            rows["strangers"].append({"who": d.name, "got": got})
    return rows


# ---------- from numbers to rates ----------
def _unit(v):
    return v / np.linalg.norm(v)


def _templates(rows, model):
    sets = {}
    for r in rows:
        sets.setdefault(r["who"], []).append(r["got"][model])
    return {who: _unit(np.mean(v, axis=0)) for who, v in sets.items()}


def rates(own, others, threshold) -> dict:
    """own / others: similarity of the right person / of strangers. A missing face counts as -1."""
    own, others = np.array(own, float), np.array(others, float)
    levels = np.unique(np.concatenate([own, others, [threshold]]))
    frr = np.searchsorted(np.sort(own), levels, side="left") / len(own)
    far = 1 - np.searchsorted(np.sort(others), levels, side="left") / len(others)
    at = int(np.argmin(np.abs(frr - far)))
    miss, let_in = float((own < threshold).mean()), float((others >= threshold).mean())
    return {"tries": len(own), "stranger_tries": len(others), "frr": miss, "far": let_in,
            "accuracy": 1 - (miss + let_in) / 2, "eer": float((frr[at] + far[at]) / 2),
            "typical": float(np.median(own)), "stranger_max": float(others.max())}


def _compare(templates, tries, model, threshold):
    """tries: [(who, row or None)]. A picture that the app's picture check refuses is a refusal."""
    names = list(templates)
    table = np.stack([templates[n] for n in names])
    own, others = [], []
    for who, got in tries:
        if got is None or not got["ok"]:
            if who in templates:
                own.append(-1.0)
            continue
        scores = table @ got[model]
        for name, score in zip(names, scores):
            (own if name == who else others).append(float(score))
    return own, others


def results(rows) -> dict:
    from face.face_key import MATCH_THRESHOLDS as need

    out = {"light": {}, "appearance": {}, "models": {}}
    light = rows["light"]
    everyone = {m: ([], []) for m in MODELS}
    for model in MODELS:
        templates = _templates([r for r in light if r["i"] < REGISTER], model)
        for name in LIGHTS:
            tries = [(r["who"], r["got"]) for r in light if r["i"] >= REGISTER and r["light"] == name]
            own, others = _compare(templates, tries, model, need[model])
            everyone[model][0].extend(own)
            everyone[model][1].extend(others)
            out["light"].setdefault(name, {})[model] = rates(own, others, need[model])
        far = _compare(templates, [(None, r["got"]) for r in rows["strangers"]], model, need[model])[1]
        everyone[model][1].extend(far)
        out["models"][model] = {**rates(*everyone[model], need[model]), "threshold": need[model]}
        if model == "arcface":                 # one odd photo is counted once per light, so name how many it were
            out["let_in"] = [
                {"photo": f'{r["who"]} {r["i"] + 1}', "like": who,
                 "similarity": round(float(t @ r["got"][model]), 2),
                 "to_own_folder": round(float(templates[r["who"]] @ r["got"][model]), 2)}
                for r in light if r["i"] >= REGISTER and r["light"] == "normal" and r["got"]
                for who, t in templates.items() if who != r["who"] and t @ r["got"][model] >= need[model]]
    out["people_light"] = len(templates)

    looks = rows["appearance"]
    smiling, serious = (lambda r: r["smile"] > 0.5), (lambda r: r["smile"] < 0.15)
    straight, turned = (lambda r: abs(r["turn"]) < 8), (lambda r: 15 < abs(r["turn"]) < 40)
    groups = {"photo of another day": (lambda r: r["i"] < 5, lambda r: r["i"] >= 5, "got"),
              "registered serious, now smiling": (serious, smiling, "got"),
              "registered smiling, now serious": (smiling, serious, "got"),
              "registered straight, head turned 15 to 40 degrees": (straight, turned, "got"),
              "registered as they are, now with glasses drawn on": (lambda r: r["i"] < 5, lambda r: r["i"] >= 5,
                                                                    "glasses")}
    for name, (first, later, which) in groups.items():
        sets = {}
        for r in looks:
            if first(r):
                sets.setdefault(r["who"], []).append(r)
        base = [r for own in sets.values() if len(own) >= 3 for r in own[:REGISTER]]
        templates = _templates(base, "arcface")
        tries = [(r["who"], r[which]) for r in looks if later(r) and r["who"] in templates]
        out["appearance"][name] = {**rates(*_compare(templates, tries, "arcface", need["arcface"]), need["arcface"]),
                                   "people": len({w for w, _ in tries})}
    return out


def write(out: dict) -> None:
    def pct(x):
        return f"{100 * x:.1f}%" if x == 0 or x >= 0.001 else f"{100 * x:.3f}%"
    new, old = out["models"]["arcface"], out["models"]["facenet"]
    text = ["# Face recognition results", "",
            "Made by `eval/run_face_trials.py` with public photos (Labeled Faces in the Wild). The light and the "
            "glasses are SIMULATED. No webcam was used, so your own laptop can do better or worse.", "",
            "| | new model (ArcFace) | old model (FaceNet) |", "|---|---|---|"]
    for label, name in (("Accuracy (balanced)", "accuracy"), ("FAR, a stranger is accepted", "far"),
                        ("FRR, the right person is refused", "frr"), ("EER", "eer")):
        text.append(f"| {label} | {pct(new[name])} | {pct(old[name])} |")
    text += [f"| Tries of the right person / of strangers | {new['tries']:,} / {new['stranger_tries']:,} | "
             f"{old['tries']:,} / {old['stranger_tries']:,} |",
             f"| Similarity needed | {new['threshold']:.2f} | {old['threshold']:.2f} |", "",
             f"## Light ({out['people_light']} people, one picture per try)", "",
             "| Light | right person accepted, new | old | strangers accepted, new | old |", "|---|---|---|---|---|"]
    for name, r in out["light"].items():
        a, f = r["arcface"], r["facenet"]
        text.append(f"| {name} | {pct(1 - a['frr'])} | {pct(1 - f['frr'])} | {pct(a['far'])} | {pct(f['far'])} |")
    for odd in out["let_in"]:
        text += ["", f'Accepted stranger, counted in every light: photo "{odd["photo"]}" with similarity '
                     f'{odd["similarity"]} to {odd["like"]} and {odd["to_own_folder"]} to the other photos of its own '
                     "folder. Far below 0.5 to its own folder means it is probably filed under the wrong name."]
    text += ["", "## Appearance (new model, one picture per try)", "",
             "| | people | tries | right person accepted | strangers accepted |", "|---|---|---|---|---|"]
    for name, r in out["appearance"].items():
        text.append(f"| {name} | {r['people']} | {r['tries']} | {pct(1 - r['frr'])} | {pct(r['far'])} |")
    text += ["", "Limits: identical twins and some very similar brothers and sisters can still pass. The photos show "
             "well-known people, mostly adults, and not all skin tones and ages equally.", ""]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "RESULTS.md").write_text("\n".join(text), encoding="utf-8")
    (OUT / "accuracy.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("\n".join(text))


def main():
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("folder", nargs="?", type=Path)
    args.add_argument("--part", default="1/1")
    args.add_argument("--write", action="store_true")
    args.add_argument("--temp", type=Path, default=Path("face_trials_parts"))
    args = args.parse_args()
    if args.folder:
        part, parts = map(int, args.part.split("/"))
        began = time.time()
        rows = measure(args.folder, part - 1, parts)
        args.temp.mkdir(exist_ok=True)
        (args.temp / f"part{part}.pkl").write_bytes(pickle.dumps(rows))
        print(f"part {part}/{parts}: {({k: len(v) for k, v in rows.items()})} in {time.time() - began:.0f} s")
    if args.write or (args.folder and args.part == "1/1"):
        rows = {"light": [], "appearance": [], "strangers": []}
        for file in sorted(args.temp.glob("part*.pkl")):      # only files this script wrote itself
            for name, more in pickle.loads(file.read_bytes()).items():
                rows[name] += more
        write(results(rows))


if __name__ == "__main__":
    main()
