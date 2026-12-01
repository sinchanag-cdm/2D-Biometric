"""scripts/template_test.py - enrol on one session, test with frames of every other session.

Usage (from the project root):   python scripts/template_test.py

Session files are named <person>_<condition>.npy (for example me_normal, me_dim,
friend_normal). Sessions with the same text before the first underscore count as
the same person.
For every session: build a template from all its frames, then score every frame of
every OTHER session against it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from face.embed import make_template, cosine_similarity

SESSIONS_DIR = Path(__file__).resolve().parent.parent / "data" / "sessions"


def person(name):
    return name.split("_")[0]


def main():
    files = sorted(SESSIONS_DIR.glob("*.npy"))
    sessions = {f.stem: np.load(f) for f in files}
    if len(sessions) < 2:
        raise SystemExit("Need at least two sessions in data/sessions/.")
    people = {person(n) for n in sessions}
    if len(people) < 2:
        raise SystemExit("Need sessions from at least two different people.")

    names = list(sessions)
    genuine, impostor = [], []

    print("Rows = session used to build the template. Columns = session whose frames are tested.")
    print("Each cell: mean similarity (lowest)   [G = same person, I = different person]\n")
    width = max(len(n) for n in names) + 2
    cell = 20
    print(" " * width + "".join(f"{n:>{cell}}" for n in names))

    for enrol in names:
        template = make_template(list(sessions[enrol]))
        row = ""
        for test in names:
            if test == enrol:
                row += "-".rjust(cell)
                continue
            scores = [cosine_similarity(template, e) for e in sessions[test]]
            same = person(enrol) == person(test)
            (genuine if same else impostor).extend(scores)
            tag = "G" if same else "I"
            row += f"{np.mean(scores):.3f} ({np.min(scores):.2f}) {tag}".rjust(cell)
        print(f"{enrol:<{width}}" + row)

    genuine, impostor = np.array(genuine), np.array(impostor)
    print(f"\nSame person (genuine) : n={len(genuine)}  mean={genuine.mean():.3f}  "
          f"min={genuine.min():.3f}  max={genuine.max():.3f}")
    print(f"Different person      : n={len(impostor)}  mean={impostor.mean():.3f}  "
          f"min={impostor.min():.3f}  max={impostor.max():.3f}")

    print("\nThreshold sweep (accept if similarity >= threshold)")
    print("FRR = right person rejected, FAR = wrong person accepted")
    print(f"{'threshold':>10}{'FRR %':>10}{'FAR %':>10}")
    for t in np.arange(0.30, 0.951, 0.05):
        frr = 100.0 * np.mean(genuine < t)
        far = 100.0 * np.mean(impostor >= t)
        print(f"{t:>10.2f}{frr:>10.1f}{far:>10.1f}")
    print("\nOnly one 'different person' is in the data, so treat FAR as a rough guide.")
if __name__ == "__main__":
    main()