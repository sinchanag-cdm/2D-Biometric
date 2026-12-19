"""scripts/get_public_faces.py - download strangers' faces for measuring FAR.

If you cannot record other people, this gives you "different person" faces from
Labeled Faces in the Wild (LFW), a free public research dataset of 13,233 photos of
5,749 people collected from news websites. It uses scikit-learn's downloader.

Usage (from the project root, venv active):
    python scripts/get_public_faces.py
    python scripts/get_public_faces.py --people 300 --per-person 5

The first run downloads about 230 MB once (to your scikit-learn data folder, usually
C:\\Users\\<you>\\scikit_learn_data). Then it copies --people randomly chosen people
(--per-person photos each) into data/public_faces/<Name>/ (gitignored).
eval/run_face_trials.py picks that folder up by itself and uses these people ONLY as
impostors, through the same detect -> quality check -> crop -> FaceNet pipeline.

Note for the report: these are press photos from many different cameras, not your
webcam, so the FAR they give is probably lower (better) than real-world FAR.
"""
import argparse
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "public_faces"


def lfw_folder():
    """Download LFW (funneled) with scikit-learn if needed; return its image folder."""
    try:
        from sklearn.datasets import fetch_lfw_people, get_data_home
    except ImportError:
        raise SystemExit("scikit-learn is missing. Run:  pip install scikit-learn==1.9.1")
    print("Getting LFW (about 230 MB the first time, then it is reused) ...")
    try:
        # Tiny, grey images: we only call this so scikit-learn downloads and unpacks
        # the dataset. The full-size colour JPGs are then copied from disk below.
        fetch_lfw_people(min_faces_per_person=5, resize=0.1, download_if_missing=True)
    except Exception as e:  # noqa: BLE001 - network errors come in many types
        raise SystemExit(
            f"Download failed: {e}\n"
            "Check your internet connection and try again. If your network blocks\n"
            "figshare.com, download any face folder (one sub-folder per person) and run\n"
            "  python eval/run_face_trials.py --public <that folder>")
    folder = Path(get_data_home()) / "lfw_home" / "lfw_funneled"
    if not folder.exists():
        raise SystemExit(f"Expected the LFW images in {folder}, but that folder is missing.")
    return folder


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--people", type=int, default=300, help="how many strangers (default 300)")
    ap.add_argument("--per-person", type=int, default=5, help="photos per stranger (default 5)")
    ap.add_argument("--seed", type=int, default=0, help="random seed, so the choice is repeatable")
    args = ap.parse_args()

    src = lfw_folder()
    candidates = sorted(d for d in src.iterdir()
                        if d.is_dir() and len(list(d.glob("*.jpg"))) >= args.per_person)
    chosen = random.Random(args.seed).sample(candidates, min(args.people, len(candidates)))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    copied = 0
    for d in sorted(chosen):
        dest = OUT_DIR / d.name
        dest.mkdir(exist_ok=True)
        for f in sorted(d.glob("*.jpg"))[:args.per_person]:
            if not (dest / f.name).exists():
                shutil.copy2(f, dest / f.name)
            copied += 1
    print(f"{len(chosen)} people, {copied} photos in {OUT_DIR}")
    print("Now run:  python eval/run_face_trials.py")


if __name__ == "__main__":
    sys.exit(main())
