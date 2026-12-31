"""scripts/session_test.py - measure how stable your face embeddings are across sessions.

Usage (from the project root):
    python scripts/session_test.py capture me_normal      # capture a session called me_normal
    python scripts/session_test.py capture me_dim
    python scripts/session_test.py capture friend_normal  # only with the person's permission
    python scripts/session_test.py compare                # compare all saved sessions

During capture: look at the camera and move your head very slightly (left, right,
up, down) and change your expression a little. Press q to stop early.
Only embeddings (lists of numbers) are saved in data/sessions/, never photos.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from face.camera import open_camera, read_frame
from face.detect import analyze_frame
from face.embed import embed_crop, cosine_similarity

SESSIONS_DIR = Path(__file__).resolve().parent.parent / "data" / "sessions"
TARGET_FRAMES = 15
MIN_GAP_SECONDS = 0.6   # time between kept frames, so they are not all identical


def capture(label):
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    cap = open_camera()
    embeddings = []
    last_kept = 0.0
    try:
        while len(embeddings) < TARGET_FRAMES:
            frame = read_frame(cap)
            info = analyze_frame(frame)
            now = time.time()
            if info["ok"] and now - last_kept >= MIN_GAP_SECONDS:
                x1, y1, x2, y2 = info["box"]
                embeddings.append(embed_crop(frame[y1:y2, x1:x2]))
                last_kept = now
            colour = (0, 200, 0) if info["ok"] else (0, 0, 255)
            cv2.putText(frame, f"{label}: {len(embeddings)}/{TARGET_FRAMES}  {info['message']}",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
            cv2.imshow("Session capture (press q to stop)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()

    if len(embeddings) < 2:
        raise SystemExit("Not enough good frames captured. Nothing saved.")
    out = SESSIONS_DIR / f"{label}.npy"
    np.save(out, np.stack(embeddings))
    print(f"Saved {len(embeddings)} embeddings to {out}")


def pair_stats(a, b, same):
    sims = []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            if same and i == j:
                continue
            sims.append(cosine_similarity(x, y))
    return float(np.mean(sims)), float(np.min(sims))


def compare():
    files = sorted(SESSIONS_DIR.glob("*.npy"))
    if len(files) < 1:
        raise SystemExit("No sessions found. Run the capture command first.")
    names = [f.stem for f in files]
    data = [np.load(f) for f in files]

    print("\nFrame-to-frame cosine similarity between sessions: mean (lowest)")
    print("The diagonal is the similarity inside one session.\n")
    width = max(len(n) for n in names) + 2
    cell = 16
    print(" " * width + "".join(f"{n:>{cell}}" for n in names))
    for i, a in enumerate(names):
        row = ""
        for j in range(len(names)):
            mean, low = pair_stats(data[i], data[j], same=(i == j))
            row += f"{mean:>{cell - 9}.3f} ({low:.2f})".rjust(cell)
        print(f"{a:<{width}}" + row)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "capture":
        capture(sys.argv[2])
    elif len(sys.argv) == 2 and sys.argv[1] == "compare":
        compare()
    else:
        raise SystemExit(__doc__)