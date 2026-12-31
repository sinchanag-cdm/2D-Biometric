"""eval/light_test.py - real tries on YOUR webcam, in three kinds of light.

    python eval/light_test.py                  10 tries in each light
    python eval/light_test.py --tries 20
    python eval/light_test.py --stranger       somebody else sits down: every "yes" is a mistake

Register in the app first. For each light it takes pictures, compares them with the
registered face exactly like the app does, and counts how many tries worked. No challenge
(blink, turn ...) is asked, because this measures recognition. No pictures are saved, only
the counts, in eval/results/webcam_light_test.csv.
"""
import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

LIGHTS = [
    ("normal", "NORMAL: a light in front of you, no window or lamp behind you."),
    ("background light", "BACKGROUND LIGHT: sit with a bright window or lamp BEHIND you."),
    ("dim", "DIM: turn the room light down."),
]
RESULTS = ROOT / "eval" / "results" / "webcam_light_test.csv"


def describe(pictures):
    """Short reason to look for when a try fails, from numbers only (no image is kept)."""
    if not pictures:
        return ""
    mid = {k: sorted(p[k] for p in pictures)[len(pictures) // 2] for k in pictures[0]}
    return (f"turn {mid['turn']:.0f} tilt {mid['tilt']:.0f} "
            f"light {mid['brightness']:.0f} sharp {mid['sharpness']:.0f}")


def run_tries(session_factory, template, count, report=print, pin=None):
    """[(accepted, score or None, note)] for `count` tries. Used by the tests too.

    It only compares. It never changes the stored face.
    """
    from app.workflow import AuthError
    from face import face_key
    rows = []
    for n in range(1, count + 1):
        started = time.monotonic()
        score, note = None, ""
        try:
            session = session_factory()
            faces = session.get_embedding()
            key = face_key.reproduce_key(faces, template["helper_data"], template["salt"], pin=pin)
            ok, score = key is not None, face_key.last_result["score"]
            note = ("" if ok else "not recognised  ") + describe(session.pictures)
        except AuthError as exc:
            ok, note = False, str(exc)
        rows.append((ok, score, note))
        report(f"  try {n:>2}: {'YES' if ok else 'no '}  similarity {score}  "
               f"{time.monotonic() - started:.1f}s  {note}")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", help="registered name (default: the last one used in the app)")
    ap.add_argument("--tries", type=int, default=10)
    ap.add_argument("--stranger", action="store_true")
    args = ap.parse_args()

    import os
    os.chdir(ROOT)
    import cv2
    from app.face_backend import CameraSession, FaceModel
    from storage.db import Database

    db = Database()
    last = ROOT / "data" / "last_user.txt"
    name = args.user or (last.read_text().strip() if last.exists() else "")
    user = db.get_user(name)
    if user is None:
        raise SystemExit(f"Nobody called '{name}' is registered. Registered: {', '.join(db.list_users()) or '-'}")
    from face import face_key
    helper = db.get_template(user["id"])["helper_data"]
    if face_key.is_old(helper):
        raise SystemExit(f"{name} was registered with the old face model. Start the app, open\n"
                         "Settings, press 'Register my face again', then run this again.")
    print(f"Comparing with the stored face of: {name}")
    pin = None
    if face_key.has_pin(helper):       # this counts face mistakes, so the PIN must be right
        from getpass import getpass
        pin = getpass(f"PIN of {name}: ")
    print("Loading the face model ...")
    model = FaceModel()
    model.load()
    if model.error:
        raise SystemExit(model.error)

    def show(frame, text):
        if frame is not None:
            view = cv2.flip(frame, 1)
            cv2.putText(view, text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 255), 2)
            cv2.imshow("light test", view)
            cv2.waitKey(1)

    table = []
    who = "stranger" if args.stranger else "registered person"
    for light, instruction in LIGHTS:
        input(f"\n{instruction}\nPress Enter to start {args.tries} tries ...")
        rows = run_tries(lambda: CameraSession(on_frame=show, model=model),
                         db.get_template(user["id"]), args.tries,
                         pin=pin)
        table.append((light, len(rows), sum(r[0] for r in rows)))
    cv2.destroyAllWindows()

    print(f"\n=== Webcam results ({who}, compared with {name}) ===\n{'light':<20}{'tries':>6}{'accepted':>10}{'%':>7}")
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    new = not RESULTS.exists()
    with open(RESULTS, "a", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        if new:
            out.writerow(["when", "who", "light", "tries", "accepted"])
        for light, tries, ok in table:
            print(f"{light:<20}{tries:>6}{ok:>10}{100 * ok / tries:>7.0f}")
            out.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), who, light, tries, ok])
    print(f"Saved in {RESULTS}")


if __name__ == "__main__":
    main()
