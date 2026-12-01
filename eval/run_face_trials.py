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

Data: data/frames/<person>_<condition>/*.png, e.g. me_normal, me_dim, friend1_normal.
For each person, the first session with "normal" in its name is used for enrolment;
every OTHER session is tested in groups of 5 frames (like one unlock attempt).

Results go to eval/results/. People are written as P1, P2, ... so no names or face data
end up in the results. Embeddings are cached in data/eval_cache/ (gitignored).
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

FRAMES_DIR = ROOT / "data" / "frames"
CACHE_DIR = ROOT / "data" / "eval_cache"
RESULTS_DIR = ROOT / "eval" / "results"
ENROL_FRAMES = 10
PROBE_FRAMES = 5


def person(session):
    return session.split("_", 1)[0]


def condition(session):
    return session.split("_", 1)[1] if "_" in session else "normal"


# ---------------------------------------------------------------- loading
def load_embeddings(model):
    """{session: (n, d) array}. Uses the cache when the frames have not changed."""
    import cv2

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    sessions, embed_times = {}, []
    if not FRAMES_DIR.exists():
        raise SystemExit("No data/frames/ folder. Record sessions with scripts/capture_frames.py")
    for folder in sorted(p for p in FRAMES_DIR.iterdir() if p.is_dir() and "_" in p.name):
        files = sorted(folder.glob("*.png")) + sorted(folder.glob("*.jpg"))
        cache = CACHE_DIR / f"{folder.name}__{model}.npy"
        if cache.exists() and (not files or cache.stat().st_mtime >= max(f.stat().st_mtime for f in files)):
            sessions[folder.name] = np.load(cache)
            continue
        from face import embed
        from face.detect import get_face_crop
        embed.MODEL_NAME = model
        crops = [c for c in (get_face_crop(cv2.imread(str(f))) for f in files) if c is not None]
        if len(crops) < PROBE_FRAMES:
            print(f"  {folder.name}: skipped, only {len(crops)} usable frames")
            continue
        t0 = time.perf_counter()
        embs = np.stack(embed.embed_crops(crops))
        embed_times.append((time.perf_counter() - t0) / len(crops))
        np.save(cache, embs)
        sessions[folder.name] = embs
        print(f"  {folder.name}: {len(embs)} embeddings")
    return sessions, (float(np.mean(embed_times)) if embed_times else None)


# ---------------------------------------------------------------- trials
def unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / np.linalg.norm(v)


def build_trials(sessions):
    """Enrol each person once; every other session gives probe groups of 5 frames."""
    people = sorted({person(s) for s in sessions})
    enrol = {}
    for p in people:
        own = sorted(s for s in sessions if person(s) == p)
        enrol[p] = next((s for s in own if "normal" in condition(s)), own[0])

    trials = []   # (enrolled_person, probe_session, probe_embeddings, genuine)
    for p in people:
        for s, embs in sessions.items():
            if s == enrol[p]:
                continue
            for i in range(0, len(embs) - PROBE_FRAMES + 1, PROBE_FRAMES):
                trials.append((p, s, embs[i:i + PROBE_FRAMES], person(s) == p))
    return people, enrol, trials


def template_scores(sessions, enrol, trials):
    templates = {p: unit(sessions[s][:ENROL_FRAMES].mean(axis=0)) for p, s in enrol.items()}
    return np.array([float(templates[p] @ unit(embs.mean(axis=0))) for p, _, embs, _ in trials])


def sweep(scores, genuine):
    rows = []
    g, i = scores[genuine], scores[~genuine]
    for t in np.round(np.arange(0.30, 0.96, 0.01), 2):
        frr = 100 * float(np.mean(g < t)) if len(g) else float("nan")
        far = 100 * float(np.mean(i >= t)) if len(i) else float("nan")
        rows.append((float(t), frr, far))
    return rows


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
    for p, _, embs, _ in trials:
        t0 = time.perf_counter()
        key = fuzzy.reproduce_embeddings(list(embs), helpers[p])
        repro_t.append(time.perf_counter() - t0)
        ok.append(key is not None and key == keys_[p])
    return np.array(ok), float(np.mean(enrol_t)), float(np.mean(repro_t))


def bit_errors(sessions, enrol, trials):
    from face import fuzzy
    same, diff = [], []
    for p, _, embs, genuine in trials:
        e = fuzzy.bit_error_rate(sessions[enrol[p]][:ENROL_FRAMES].mean(axis=0), embs.mean(axis=0))
        (same if genuine else diff).append(e)
    return np.array(same), np.array(diff)


def _pct(x):
    return round(100 * float(np.mean(x)), 1) if len(x) else None


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="Facenet", help="Facenet (128 numbers) or Facenet512")
    args = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd

    from face.fuzzy import BCH_K, BCH_N, correctable_bits

    print("Loading embeddings ...")
    sessions, embed_time = load_embeddings(args.model)
    people, enrol, trials = build_trials(sessions)
    if not trials:
        raise SystemExit("Need at least two sessions. Record more with scripts/capture_frames.py")
    alias = {p: f"P{i + 1}" for i, p in enumerate(people)}
    genuine = np.array([t[3] for t in trials])
    cond = np.array([condition(t[1]) for t in trials])

    scores = template_scores(sessions, enrol, trials)
    sweep_df = pd.DataFrame(sweep(scores, genuine), columns=["threshold", "FRR_%", "FAR_%"])
    has_impostors = bool((~genuine).any())
    best = None
    if has_impostors:
        total = sweep_df["FRR_%"] + sweep_df["FAR_%"]
        tied = sweep_df[total == total.min()]          # several thresholds may tie:
        best = tied.iloc[len(tied) // 2]               # take the middle one (safest margin)
    threshold = float(best["threshold"]) if best is not None else 0.70

    ok, enrol_s, repro_s = fuzzy_trials(sessions, enrol, trials)
    same_be, diff_be = bit_errors(sessions, enrol, trials)

    by_cond_df = pd.DataFrame([
        {"condition": c,
         "genuine_attempts": int((genuine & (cond == c)).sum()),
         "template_FRR_%": _pct(scores[genuine & (cond == c)] < threshold),
         "fuzzy_key_success_%": _pct(ok[genuine & (cond == c)])}
        for c in sorted(set(cond[genuine]))
    ])

    summary = {
        "model": args.model, "people": len(people), "sessions": len(sessions),
        "genuine_attempts": int(genuine.sum()), "impostor_attempts": int((~genuine).sum()),
        "mean_genuine_score": round(float(scores[genuine].mean()), 3) if genuine.any() else None,
        "mean_impostor_score": round(float(scores[~genuine].mean()), 3) if has_impostors else None,
        "d_prime": round(d_prime(scores[genuine], scores[~genuine]), 2),
        "suggested_threshold": threshold if best is not None else None,
        "FRR_%_at_threshold": float(best["FRR_%"]) if best is not None else None,
        "FAR_%_at_threshold": float(best["FAR_%"]) if best is not None else None,
        "fuzzy_key_success_%": _pct(ok[genuine]),
        "fuzzy_false_key_%": _pct(ok[~genuine]),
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
    if has_impostors:
        ax.hist(scores[~genuine], bins=20, alpha=0.6, label="different person")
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
    if len(people) < 2:
        print("\nWARNING: only one person recorded, so FAR cannot be measured. "
              "Record at least 3 other people (with their permission).")
    else:
        print(f"\nTo use this threshold, set MATCH_THRESHOLD = {threshold} in face/face_key.py")
    print(f"Results and charts saved in {RESULTS_DIR}")


if __name__ == "__main__":
    main()
