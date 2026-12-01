"""scripts/capture_frames.py - save good frames of one session for offline experiments.

Usage (from the project root):
    python scripts/capture_frames.py me_normal

Name format: <person>_<condition>   e.g. me_normal, me_dim, me_bright, friend1_normal
The text before the first underscore is the person. Frames are saved in
data/frames/<name>/ (gitignored). Only record people who agree, and delete
data/frames/ when the experiments are finished.

During capture: look at the camera and move your head very slightly, change expression a little.
Press q to stop early.
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2

from face.camera import open_camera, read_frame
from face.detect import analyze_frame

FRAMES_DIR = ROOT / "data" / "frames"
TARGET_FRAMES = 20
MIN_GAP_SECONDS = 0.6


def main():
    if len(sys.argv) != 2 or "_" not in sys.argv[1]:
        raise SystemExit(__doc__)
    label = sys.argv[1]
    out = FRAMES_DIR / label
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} already has files. Pick another name or delete that folder.")
    out.mkdir(parents=True, exist_ok=True)

    cap = open_camera()
    saved = 0
    last = 0.0
    try:
        while saved < TARGET_FRAMES:
            frame = read_frame(cap)
            info = analyze_frame(frame)
            now = time.time()
            if info["ok"] and now - last >= MIN_GAP_SECONDS:
                cv2.imwrite(str(out / f"{saved:03d}.png"), frame)
                saved += 1
                last = now
            colour = (0, 200, 0) if info["ok"] else (0, 0, 255)
            shown = frame.copy()
            cv2.putText(shown, f"{label}: {saved}/{TARGET_FRAMES}  {info['message']}",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
            cv2.imshow("Frame capture (press q to stop)", shown)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
    print(f"Saved {saved} frames to {out}")


if __name__ == "__main__":
    main()