# FaceLock: how to run it, step by step

Everything below is typed in a terminal inside `C:\facelock`, with the venv active:

```
cd C:\facelock
venv\Scripts\activate
```

The line should start with `(venv)`. If PowerShell says scripts are disabled, run
`Set-ExecutionPolicy -Scope Process Bypass` and activate again.

## 1. Install the new libraries (once)

```
python scripts/install.py
```

It installs everything, keeps only the right OpenCV, and gets the face models. If the
internet drops, run it again: it continues where it stopped. It also repairs the
"PACKAGES DO NOT MATCH THE HASHES" error (a damaged TensorFlow download).

## 2. Check that everything works (1 minute)

```
python -m pytest -q
```

You should see `231 passed`. These tests need no camera: they use pretend faces.

## 3. Look at the new face crop (important for accuracy)

```
python -m face.detect
```

A second window, **"crop given to FaceNet"** (the app itself now uses a stronger model, with its own crop), now shows exactly what the model sees. It
should be a square with only your face (forehead to chin), eyes level, with no hair,
background or shoulders. Press `q` to quit.

## 4. Test liveness on your camera

```
python -m liveness.liveness
```

It gives ONE random challenge out of 8 (blink, turn left, turn right, look up, look down, nod, open mouth, smile), with 12 seconds counted from when it sees your face, and prints PASSED or FAILED. Run it again for the next person: they always get a different challenge.
If "turn left" only passes when you turn right, open `liveness/liveness.py` and set
`MIRROR_TURN = True`.

## 5. Run the app

```
python -m ui.main
```

The bottom-left corner says "Loading face model ..." and then "Ready" (up to a minute the first time).

1. **New user**: type your name, press *Register my face*, do the challenge, hold still.
   Write the **8 backup codes** on paper. They are shown only once.
2. **My vault**: press **Lock a file** or **Lock a folder** and choose it. After the face
   check, the original becomes `name.locked` (a folder becomes `name.zip.locked`). Tick
   *Keep an unlocked copy too* if you don't want the original removed.
3. Every locked item is listed in **My vault** with three buttons:
   - **Open**: face check, then the file opens in its normal program (Acrobat, Word ...).
     The `.locked` file stays locked. When you close the file, FaceLock locks it again by
     itself and saves your changes.
   - **Unlock**: face check, then the lock is removed for good and the original comes back.
   - **Use code**: face not working? Type one backup code to unlock it for good. Each code works once.
4. **Settings > Double-click to open > Turn on**: after this, double-clicking any `.locked`
   file on your desktop or in File Explorer opens FaceLock, checks your face, and opens
   the file. (Turn off undoes it.)
5. **Settings > Your face and PIN**: *Register my face again* takes new pictures and keeps your
   locked files. *Turn on a PIN* makes FaceLock ask for your face and a PIN. Use it if a
   brother, sister or twin can sit at this laptop.
6. **Passwords** makes strong passwords, and **Activity** shows every lock, open and unlock.

A `.locked` file is encrypted, so Acrobat or Word can't open it directly. That's the point:
it only opens through FaceLock with your face.

### Count tries in your own light

```
python eval/light_test.py
```

10 tries each in normal light, with a light behind you, and in a dim room. It prints how
many worked. Run it with `--stranger` while somebody else sits there to count wrong "yes".

## 6. Record people for honest FAR and FRR numbers

Only record people who agree. Tell them the pictures stay on your laptop in `data/`.

Same chair, same spot, laptop at the same height, light from the front, glasses the same.

```
python scripts/capture_frames.py me_normal
python scripts/capture_frames.py me_dim          (lights lower)
python scripts/capture_frames.py me_bright       (lights brighter)
python scripts/capture_frames.py friend1_normal  (your friend sits in YOUR chair)
python scripts/capture_frames.py friend2_normal
python scripts/capture_frames.py friend3_normal
```

Record `me_normal2` on another day too. Your old `me_...` sessions were cut with the old
crop, so record them again (delete those folders first). If `data\eval_cache` exists,
delete it as well.

## 7. Strangers from a public dataset (if you can't record other people)

FAR needs faces of other people. If nobody else can be recorded, use Labeled Faces in
the Wild (LFW), a free public research dataset of photos of famous people:

```
pip install scikit-learn==1.9.1
python scripts/get_public_faces.py
```

The first time it downloads about 230 MB, then copies 300 strangers (5 photos each) into
`data\public_faces\`. The trials script finds that folder by itself. Every stranger goes
through the same face check, crop and face model steps as your own frames, and is used
**only** as a "wrong person" trying to unlock. Nobody from the dataset is enrolled.

Write this in the report: the strangers are press photos from other cameras, not your
webcam, so the FAR they give is probably a bit better than FAR against real people
sitting at your laptop.

## 8. Run the trials for the report

```
python eval/run_face_trials.py
```

It prints FAR, FRR, a suggested threshold, the threshold that keeps FAR at 1% or less,
the fuzzy-key success rate per light level, the bit-error rates and the timings, and
saves CSV files and four charts in `eval/results/` (people appear as P1, P2 ... only).
Lines ending in `_public` are the dataset strangers; lines ending in `_recorded` are
people you recorded yourself (empty if you have none). Add `--no-public` to leave the
dataset strangers out.

You can then set `MATCH_THRESHOLD` in `face/face_key.py` to the suggested threshold, but never
below 0.45: brothers and sisters on public photos score up to that.

If `fuzzy_key_success_%` is low but the template FAR and FRR are good, set
`FACE_MODE = "template"` in `face/face_key.py`, and say in the report that the fuzzy
extractor was measured but the template match was used (section 11.5 of your notes).

## 9. Put it on GitHub (on your branch, never main)

```
git fetch origin
git checkout -b feature/face-identity origin/main
git status --short
```

`git status` must not list `venv`, `data`, `models` or any picture. Then:

```
git add face liveness app crypto otp ui eval scripts tests docs requirements.txt .gitignore
git commit -m "face: tight aligned crop, fuzzy extractor, template fallback, liveness, UI, trials"
git push -u origin feature/face-identity
```

Open the Pull Request on GitHub and ask a teammate to review it.
