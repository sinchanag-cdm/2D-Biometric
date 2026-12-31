"""eval/run_face_trials.py - face trials for the report (Member 3, section 11.7).

Measures, from frames recorded with scripts/capture_frames.py:
  * template match: FAR and FRR at every threshold, a suggested threshold,
    d-prime, and FRR per lighting condition
  * fuzzy extractor: key reconstruction success per lighting condition, and how often a
    different person gets a key (should be 0)
  * bit errors: fraction of flipped bits for same-person vs different-person pairs
  * timing: embedding time per frame, fuzzy enrol and reproduce time

Usage (from the project folder, venv active):
    python eval/run_face_trials.py
    python eval/run_face_trials.py --model Facenet512
    python eval/run_face_trials.py --no-public          (only your own recordings)

Data: data/frames/<person>_<condition>/*.png, e.g. me_normal, me_dim, friend1_normal.
For each person, the first session with "normal" in its name is used for enrolment;
every OTHER session is tested in groups of 5 frames (like one unlock attempt).

Strangers from a public dataset (when you cannot record other people):
data/public_faces/<any name>/*.jpg, filled by  python scripts/get_public_faces.py
(Labeled Faces in the Wild). Each public person goes through the SAME detect -> quality
check -> aligned crop -> FaceNet pipeline as your frames, and is used ONLY as an impostor:
up to 5 of their photos are averaged and compared with every enrolled person, like one
unlock attempt. They are never enrolled. Use --public DIR for another folder of
<person>/<images>. These are press photos from other cameras, so FAR measured with them
is probably LOWER (better) than FAR against real people in front of your webcam.

Results go to eval/results/. People are written as P1, P2, ... so no names or face data
end up in the results. Embeddings are cached in data/eval_cache/ (gitignored).
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

FRAMES_DIR = ROOT / "data" / "frames"
PUBLIC_DIR = ROOT / "data" / "public_faces"
CACHE_DIR = ROOT / "data" / "eval_cache"
RESULTS_DIR = ROOT / "eval" / "results"
ENROL_FRAMES = 10
PROBE_FRAMES = 5
IMAGE_TYPES = ("*.png", "*.jpg", "*.jpeg")


def person(session):
    return session.split("_", 1)[0]


def condition(session):
    return session.split("_", 1)[1] if "_" in session else "normal"


# ---------------------------------------------------------------- loading
def pipeline_version():
    """Short fingerprint of the crop + embedding code.

    The cache file name includes it, so changing face/detect.py or face/embed.py
    (for example the new tight crop) makes every session get embedded again. Before,
    only the frame dates were checked, so embeddings made with an OLD crop were reused.
    """
    h = hashlib.sha1()
    for name in ("detect.py", "embed.py", "match_model.py"):
        h.update((ROOT / "face" / name).read_bytes())
    return h.hexdigest()[:8]


def _image_files(folder):
    return sorted(f for pattern in IMAGE_TYPES for f in folder.glob(pattern))


def _add_stats(stats, info):
    if stats is None:
        return
    stats["images"] = stats.get("images", 0) + info["images"]
    stats["usable"] = stats.get("usable", 0) + info["usable"]
    rejected = stats.setdefault("rejected", {})
    for reason, n in info["rejected"].items():
        rejected[reason] = rejected.get(reason, 0) + n


def embed_folder(folder, model, cache_name, min_crops, stats=None):
    """(n, d) embeddings of every usable image in `folder`, or None if too few pass.

    Every image goes through the same face detection, quality checks and aligned
    160x160 crop that the app uses on camera frames (what get_face_crop() does).
    The counts of usable and rejected images are cached too, so they stay right when
    the embeddings come from the cache, and folders with too few usable images are
    remembered instead of being checked again on every run.
    """
    import cv2

    files = _image_files(folder)
    cache = CACHE_DIR / f"{cache_name}__{model}__{pipeline_version()}.npy"
    cache_info = cache.with_suffix(".json")
    if (files and cache.exists() and cache_info.exists()
            and min(cache.stat().st_mtime, cache_info.stat().st_mtime)
            >= max(f.stat().st_mtime for f in files)):
        info = json.loads(cache_info.read_text())
        _add_stats(stats, info)
        embs = np.load(cache)
        return embs if len(embs) >= min_crops else None

    from face import embed, match_model
    from face.detect import aligned_crop, analyze_frame
    cut, run = aligned_crop, embed.embed_crops
    if model == "app":
        cut, run = match_model.align, match_model.embed_faces
    else:
        embed.MODEL_NAME = model
    crops, rejected = [], {}
    for f in files:
        img = cv2.imread(str(f))
        result = analyze_frame(img) if img is not None else {"ok": False, "reason": "unreadable"}
        if result["ok"]:
            crops.append(cut(img, result["landmarks"]))
        else:
            rejected[result["reason"]] = rejected.get(result["reason"], 0) + 1
    info = {"images": len(files), "usable": len(crops), "rejected": rejected}
    _add_stats(stats, info)
    if len(crops) < min_crops:
        np.save(cache, np.zeros((0, 0)))
        cache_info.write_text(json.dumps(info))
        return None
    t0 = time.perf_counter()
    embs = np.stack(run(crops))
    if stats is not None:
        stats.setdefault("embed_times", []).append((time.perf_counter() - t0) / len(crops))
    np.save(cache, embs)
    cache_info.write_text(json.dumps(info))
    return embs


def load_embeddings(model):
    """{session: (n, d) array} for your own recordings in data/frames/."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if not FRAMES_DIR.exists():
        raise SystemExit("No data/frames/ folder. Record sessions with scripts/capture_frames.py")
    sessions, stats = {}, {}
    for folder in sorted(p for p in FRAMES_DIR.iterdir() if p.is_dir() and "_" in p.name):
        embs = embed_folder(folder, model, folder.name, PROBE_FRAMES, stats)
        if embs is None:
            print(f"  {folder.name}: skipped, fewer than {PROBE_FRAMES} usable frames")
            continue
        sessions[folder.name] = embs
        print(f"  {folder.name}: {len(embs)} embeddings")
    times = stats.get("embed_times", [])
    return sessions, (float(np.mean(times)) if times else None)


def load_public(model, public_dir, max_people):
    """{public person: (n, d) array} for the public-dataset strangers (impostors only)."""
    if public_dir is None or not public_dir.exists():
        return {}, {}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    folders = sorted(p for p in public_dir.iterdir() if p.is_dir())[:max_people]
    public, stats = {}, {"people": len(folders)}
    print(f"Loading {len(folders)} public-dataset people from {public_dir} ...")
    for n, folder in enumerate(folders, 1):
        embs = embed_folder(folder, model, f"public__{folder.name}", 1, stats)
        if embs is not None:
            public[folder.name] = embs
        if n % 25 == 0:
            print(f"  {n}/{len(folders)} done")
    stats["people_used"] = len(public)
    return public, stats


# ---------------------------------------------------------------- trials
def unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / np.linalg.norm(v)


def build_trials(sessions, public=None):
    """Enrol each recorded person once; every other session gives probe groups of 5 frames.

    Public-dataset people are never enrolled. Each one gives ONE impostor probe (up to
    5 photos averaged) against every enrolled person.
    Returns trials as (enrolled_person, probe_label, probe_embeddings, genuine, source)
    with source "recorded" or "public".
    """
    people = sorted({person(s) for s in sessions})
    enrol = {}
    for p in people:
        own = sorted(s for s in sessions if person(s) == p)
        enrol[p] = next((s for s in own if "normal" in condition(s)), own[0])

    trials = []
    for p in people:
        for s, embs in sessions.items():
            if s == enrol[p]:
                continue
            for i in range(0, len(embs) - PROBE_FRAMES + 1, PROBE_FRAMES):
                trials.append((p, s, embs[i:i + PROBE_FRAMES], person(s) == p, "recorded"))
        for name, embs in (public or {}).items():
            trials.append((p, "public_" + name, embs[:PROBE_FRAMES], False, "public"))
    return people, enrol, trials


def template_scores(sessions, enrol, trials):
    templates = {p: unit(sessions[s][:ENROL_FRAMES].mean(axis=0)) for p, s in enrol.items()}
    return np.array([float(templates[p] @ unit(embs.mean(axis=0))) for p, _, embs, *_ in trials])


def sweep(scores, genuine):
    rows = []
    g, i = scores[genuine], scores[~genuine]
    for t in np.round(np.arange(0.30, 0.96, 0.01), 2):
        frr = 100 * float(np.mean(g < t)) if len(g) else float("nan")
        far = 100 * float(np.mean(i >= t)) if len(i) else float("nan")
        rows.append((float(t), frr, far))
    return rows


def threshold_for_far(scores, genuine, max_far):
    """Lowest threshold whose FAR is at most max_far %, and the FRR there."""
    for t, frr, far in sweep(scores, genuine):
        if far <= max_far:
            return t, frr
    return None, None


def d_prime(g, i):
    if len(g) < 2 or len(i) < 2:
        return float("nan")
    return float(abs(g.mean() - i.mean()) / np.sqrt((g.var() + i.var()) / 2))


def fuzzy_trials(sessions, enrol, trials):
    from face import fuzzy

    helpers, keys_, enrol_t, repro_t = {}, {}, [], []
    for p, s in enrol.items():
        t0 = time.perf_counter()
        helpers[p], keys_[p] = fuzzy.enrol_embeddings(list(sessions[s][:ENROL_FRAMES]))
        enrol_t.append(time.perf_counter() - t0)
    ok = []
    for p, _, embs, *_ in trials:
        t0 = time.perf_counter()
        key = fuzzy.reproduce_embeddings(list(embs), helpers[p])
        repro_t.append(time.perf_counter() - t0)
        ok.append(key is not None and key == keys_[p])
    return np.array(ok), float(np.mean(enrol_t)), float(np.mean(repro_t))


def bit_errors(sessions, enrol, trials):
    from face import fuzzy
    same, diff = [], []
    for p, _, embs, genuine, _ in trials:
        e = fuzzy.bit_error_rate(sessions[enrol[p]][:ENROL_FRAMES].mean(axis=0), embs.mean(axis=0))
        (same if genuine else diff).append(e)
    return np.array(same), np.array(diff)


def _pct(x):
    return round(100 * float(np.mean(x)), 1) if len(x) else None


def _mean(x):
    return round(float(np.mean(x)), 3) if len(x) else None


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="app", help="app (what the app uses), Facenet or Facenet512")
    ap.add_argument("--public", type=Path, default=PUBLIC_DIR,
                    help="folder of <person>/<images> used only as strangers "
                         "(default data/public_faces)")
    ap.add_argument("--no-public", action="store_true", help="do not use public-dataset strangers")
    ap.add_argument("--public-max", type=int, default=300,
                    help="use at most this many public people (default 300)")
    args = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd

    from face.fuzzy import BCH_K, BCH_N, correctable_bits

    print("Loading embeddings ...")
    sessions, embed_time = load_embeddings(args.model)
    public, public_stats = ({}, {}) if args.no_public else load_public(
        args.model, args.public, args.public_max)
    people, enrol, trials = build_trials(sessions, public)
    if not trials:
        raise SystemExit("Need at least two sessions. Record more with scripts/capture_frames.py")
    alias = {p: f"P{i + 1}" for i, p in enumerate(people)}
    genuine = np.array([t[3] for t in trials])
    cond = np.array([condition(t[1]) for t in trials])
    source = np.array([t[4] for t in trials])
    from_public = ~genuine & (source == "public")
    from_recorded = ~genuine & (source == "recorded")

    scores = template_scores(sessions, enrol, trials)
    sweep_df = pd.DataFrame(sweep(scores, genuine), columns=["threshold", "FRR_%", "FAR_%"])
    has_impostors = bool((~genuine).any())
    best = None
    if has_impostors:
        total = sweep_df["FRR_%"] + sweep_df["FAR_%"]
        tied = sweep_df[total == total.min()]          # several thresholds may tie:
        best = tied.iloc[len(tied) // 2]               # take the middle one (safest margin)
    threshold = float(best["threshold"]) if best is not None else 0.70
    t_far1, frr_far1 = threshold_for_far(scores, genuine, 1.0) if has_impostors else (None, None)

    ok, enrol_s, repro_s = fuzzy_trials(sessions, enrol, trials)
    same_be, diff_be = bit_errors(sessions, enrol, trials)

    by_cond_df = pd.DataFrame([
        {"condition": c,
         "genuine_attempts": int((genuine & (cond == c)).sum()),
         "mean_score": round(float(scores[genuine & (cond == c)].mean()), 3),
         "template_FRR_%": _pct(scores[genuine & (cond == c)] < threshold),
         "fuzzy_key_success_%": _pct(ok[genuine & (cond == c)])}
        for c in sorted(set(cond[genuine]))
    ])

    summary = {
        "model": args.model, "people": len(people), "sessions": len(sessions),
        "genuine_attempts": int(genuine.sum()), "impostor_attempts": int((~genuine).sum()),
        "impostor_attempts_recorded": int(from_recorded.sum()),
        "impostor_attempts_public": int(from_public.sum()),
        "public_images_usable": (f"{public_stats.get('usable', 0)}/{public_stats.get('images', 0)}"
                                 if public_stats.get("images") else None),
        "public_rejected_by_quality_check": (
            ", ".join(f"{k} {v}" for k, v in sorted(public_stats.get("rejected", {}).items(),
                                                     key=lambda kv: -kv[1])) or None),
        "mean_genuine_score": round(float(scores[genuine].mean()), 3) if genuine.any() else None,
        "mean_impostor_score": round(float(scores[~genuine].mean()), 3) if has_impostors else None,
        "mean_impostor_score_recorded": _mean(scores[from_recorded]),
        "mean_impostor_score_public": _mean(scores[from_public]),
        "d_prime": round(d_prime(scores[genuine], scores[~genuine]), 2),
        "suggested_threshold": threshold if best is not None else None,
        "FRR_%_at_threshold": float(best["FRR_%"]) if best is not None else None,
        "FAR_%_at_threshold": float(best["FAR_%"]) if best is not None else None,
        "FAR_%_recorded_at_threshold": _pct(scores[from_recorded] >= threshold),
        "FAR_%_public_at_threshold": _pct(scores[from_public] >= threshold),
        "threshold_for_FAR_1%": t_far1,
        "FRR_%_at_FAR_1%": frr_far1,
        "fuzzy_key_success_%": _pct(ok[genuine]),
        "fuzzy_false_key_%": _pct(ok[~genuine]),
        "fuzzy_false_key_%_public": _pct(ok[from_public]),
        "bit_error_same_%": _pct(same_be),
        "bit_error_diff_%": _pct(diff_be),
        "code": f"BCH({BCH_N},{BCH_K}) corrects {correctable_bits()} bits "
                f"({100 * correctable_bits() / BCH_N:.1f}%)",
        "embed_seconds_per_frame": round(embed_time, 3) if embed_time else None,
        "fuzzy_enrol_seconds": round(enrol_s, 4),
        "fuzzy_reproduce_seconds": round(repro_s, 4),
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    pd.Series(summary).to_csv(RESULTS_DIR / "summary.csv", header=["value"])
    sweep_df.to_csv(RESULTS_DIR / "threshold_sweep.csv", index=False)
    by_cond_df.to_csv(RESULTS_DIR / "by_condition.csv", index=False)

    def save(fig, name):
        fig.tight_layout()
        fig.savefig(RESULTS_DIR / name, dpi=150)
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(sweep_df["threshold"], sweep_df["FRR_%"], label="FRR (right person rejected)")
    if has_impostors:
        ax.plot(sweep_df["threshold"], sweep_df["FAR_%"], label="FAR (wrong person accepted)")
        ax.axvline(threshold, ls="--", c="gray")
    ax.set(xlabel="threshold (cosine similarity)", ylabel="%", title="Template match: FAR vs FRR")
    ax.legend()
    save(fig, "far_frr.png")

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(scores[genuine], bins=20, alpha=0.6, label="same person")
    if from_recorded.any():
        ax.hist(scores[from_recorded], bins=20, alpha=0.6, label="different person (recorded)")
    if from_public.any():
        ax.hist(scores[from_public], bins=20, alpha=0.6, label="different person (public dataset)")
    if has_impostors:
        ax.axvline(threshold, ls="--", c="gray")
    ax.set(xlabel="similarity", ylabel="attempts", title="Score distributions")
    ax.legend()
    save(fig, "scores.png")

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(100 * same_be, bins=15, alpha=0.6, label="same person")
    if len(diff_be):
        ax.hist(100 * diff_be, bins=15, alpha=0.6, label="different person")
    ax.axvline(100 * correctable_bits() / BCH_N, ls="--", c="gray", label="code can correct up to")
    ax.set(xlabel="% bits flipped", ylabel="attempts", title="Fuzzy extractor bit errors")
    ax.legend()
    save(fig, "bit_errors.png")

    if not by_cond_df.empty:
        fig, ax = plt.subplots(figsize=(6, 4))
        x = np.arange(len(by_cond_df))
        ax.bar(x - 0.2, by_cond_df["fuzzy_key_success_%"], 0.4, label="fuzzy key success %")
        ax.bar(x + 0.2, 100 - by_cond_df["template_FRR_%"], 0.4, label="template accepted %")
        ax.set_xticks(x, by_cond_df["condition"])
        ax.set(ylabel="%", ylim=(0, 100), title="Same person, by lighting")
        ax.legend()
        save(fig, "by_condition.png")

    print("\n=== Summary ===")
    for k, v in summary.items():
        print(f"{k:<26} {v}")
    print("\n" + by_cond_df.to_string(index=False))
    print(f"\nPeople are written as {', '.join(alias.values())} in the results.")
    if from_public.any():
        print(f"Strangers: {int(from_public.sum())} attempts by public-dataset people "
              f"({public_stats.get('people_used', 0)} people). They are photos from other "
              "cameras, so this FAR is likely lower than against real people at your webcam.")
    if not has_impostors:
        print("\nWARNING: no strangers, so FAR cannot be measured. "
              "Run  python scripts/get_public_faces.py  or record other people (with permission).")
    else:
        print(f"\nTo use this threshold, set MATCH_THRESHOLD = {threshold} in face/face_key.py")
    print(f"Results and charts saved in {RESULTS_DIR}")


if __name__ == "__main__":
    main()
