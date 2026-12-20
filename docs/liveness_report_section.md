# Liveness detection (Member 4)

## 1. Purpose

Face recognition alone can be fooled by holding up a photo or playing a video of the enrolled user. The liveness module checks that a **live person is in front of the camera right now** before the face is used to unlock the folder. It uses a **random challenge–response** method: the system asks for 2–3 randomly chosen actions, and only a live person can perform them, in the right order, within the time limit.

## 2. How it works

### 2.1 Face landmarks

Each camera frame goes through Member 3's shared function `face.detect.get_landmarks(frame)`, which uses the MediaPipe Face Landmarker model (478 points per face) and returns the points only when exactly one face is visible. Using one shared function means the model is loaded once and face detection behaves the same for identity and liveness.

### 2.2 Measurements (`liveness/metrics.py`)

From the landmarks, four numbers are computed for every frame (pixel coordinates, so the image's width and height don't distort distances):

| Measurement | Formula | Changes when |
|---|---|---|
| Eye aspect ratio (EAR) | (‖p2−p6‖ + ‖p3−p5‖) / (2‖p1−p4‖), averaged over both eyes | Drops sharply during a blink |
| Mouth ratio | inner-lip gap / mouth width | Rises when the mouth opens |
| Yaw | (nose_x − right-cheek_x) / (left-cheek_x − right-cheek_x) | About 0.5 facing forward; rises when turning left, falls when turning right |
| Pitch | (nose_y − forehead_y) / (chin_y − forehead_y) | Falls when looking up, rises when looking down |

### 2.3 Per-user baseline

Faces, glasses and cameras give very different absolute values (for example, one user's open-eye EAR was 0.34–0.37). So at the start of every attempt, the user looks straight ahead for 1.5 s, and the **median** of those frames becomes their baseline. Every detector compares with this baseline instead of fixed numbers, so a single blink during calibration does not spoil it.

### 2.4 Action detectors (`liveness/detectors.py`)

| Action | Rule | Final setting |
|---|---|---|
| Blink twice | EAR below 70% of baseline, then back above 85%, closed for ≤ 15 frames; counted twice | `BLINK_CLOSED_RATIO = 0.70` |
| Turn left / right | Yaw moves ≥ 0.12 from baseline, held 3 frames | `YAW_DELTA = 0.12` |
| Look up / down | Pitch moves ≥ 0.05 from baseline, held 3 frames | `PITCH_DELTA = 0.05` |
| Open mouth | Mouth ratio rises ≥ 0.20 above baseline, held 3 frames | `MOUTH_OPEN_DELTA = 0.20` |

### 2.5 Challenge protocol (`liveness/challenges.py`)

1. **Random sequence:** 2 or 3 different actions out of 6, picked with Python's `secrets` module (cryptographically secure, so an attacker can't predict the order). The same sequence is never given twice in a row.
2. **Calibration:** 1.5 s looking straight ahead gives the baseline.
3. **For each action:** wait until the user is back to neutral (no action above 90% of its threshold for 3 frames), re-measure the straight-ahead head position (so slow leaning or slouching doesn't cause failures), then show the prompt with an on-screen arrow. The user has **5 s** to perform the action.
4. **Rejection rules:**
   - **Timeout:** the action isn't done within 5 s. This stops photos.
   - **Wrong action:** a *different* movement, larger than 1.5× its threshold, happens first. This stops a replayed video that cycles through all actions.
   - **Face lost:** no single face visible for more than 1.5 s. This stops swapping a photo or another person in and out.
5. **Binding to identity:** 6 frames are saved *during* the actions and passed to the face-matching step. This proves that the person who performed the actions is the enrolled person, not someone else standing in.

The module is exposed as `run_challenge()` (returns True/False, as agreed in `docs/interfaces.md`) and `run_challenge_detailed()` (also returns the reason and saved frames). The UI screens use `ChallengeSession` frame by frame through a background thread, so the window never freezes.

## 3. Tuning process

A guided calibration tool (`liveness/calibrate.py`, `run_calibration.bat`) records each action and compares it with the current thresholds. It also saves a snapshot of each step with the key points marked. Problems found and fixed during testing:

| Problem seen | Cause | Fix |
|---|---|---|
| "Turn right" detected as left | The user turned the wrong way (the preview is mirrored); confirmed with snapshots, which showed the yaw maths was correct | Yellow arrow drawn on screen for every head movement |
| Face lost during turns | Users turned almost side-on; tracking needs both eyes visible | Prompts say "a little"; allowed face loss raised from 1.0 s to 1.5 s |
| 4 of 8 attempts failed waiting for "neutral" | The neutral test compared against the start position too strictly; small posture changes failed it | Neutral now means "no action in progress", and the baseline is re-centred before each action |
| Small mouth openings and light blinks missed | Thresholds were set from one user's exaggerated movements | Mouth threshold 0.30 → 0.20, pitch 0.06 → 0.05, blink 65% → 70% |

## 4. Results

Trials were run on 19 December 2026 with `run_liveness.bat`, which labels every attempt as real, photo or video and logs the outcome. The tables and chart below were made by `eval/run_spoof_trials.py` (figure: `eval/results/liveness_trials.png`).

| Attempt type | Attempts | Accepted | Rejected |
|---|---|---|---|
| Real person | 18 | 14 | 4 |
| Printed / phone photo | 6 | 0 | 6 |
| Replayed video | 4 | 1 | 3 |

- **BPCER** (real person wrongly rejected): 4/18 = **22.2%**
- **APCER** (attack wrongly accepted): 1/10 = **10.0%** (photo 0/6, video 1/4)

| Rejection reason | Real | Attack |
|---|---|---|
| Timeout | 0 | 6 |
| Wrong action | 2 | 3 |
| Not back to neutral | 2 | 0 |

The terms BPCER and APCER come from ISO/IEC 30107-3, the standard for testing presentation-attack detection.

**Discussion**

- **Photos:** every photo attack failed on its first action by timing out, because a still image cannot blink, open its mouth or turn.
- **Videos:** 3 of 4 replayed videos were caught by the wrong-action rule: the video made a different movement before the one asked. One video passed, because its two random actions (look down, open mouth) happened to appear in the recording in the right order. This is the expected weakness of a 2-step challenge: the shorter the sequence, the higher the chance that a recording matches it.
- **Real users:**
  - Two real attempts were rejected for "wrong action". Both were natural extra movements: the head tilted up while turning, and turned slightly while opening the mouth.
  - Two failed the "back to neutral" step right after calibration, because the user moved before the first prompt.
  - Earlier development runs, before the fixes in section 3, had real-user pass rates of only 5/7 and 3/8. A later round after the fixes gave 5/5 real accepted and 2/2 photos rejected.

**Trade-off:** making the check stricter (always 3 actions, a smaller wrong-action margin) would lower APCER but raise BPCER, and making it looser would do the opposite. For a personal folder locker, we chose a moderate setting and kept the password fallback for users who fail the face check.

## 5. Limitations and future work

- **Small test set:** 28 attempts, mostly by one user in indoor light. More volunteers, glasses and dim lighting are needed for reliable error rates.
- **Video replay:** a pre-recorded video passes only if it happens to show the random actions in the right order and timing. This happened in 1 of 4 trials with a 2-action challenge. Always asking for 3 actions, or adding a passive check such as screen-reflection detection, would reduce this. A live, remote-controlled deepfake or a realistic 3D mask is not covered.
- **Lighting:** strong backlight (a ceiling light behind the user) makes landmarks less stable.
- **Extreme head poses:** yaw is a 2D ratio and becomes unreliable beyond about 45°, so users are guided to small movements. Using MediaPipe's 3D head-pose matrix would be more robust.
- **False rejections of real users (22%):** these mostly come from natural extra head movements, so a smaller wrong-action rule for pitch during head turns would help.
- **Future work:** passive checks (texture or screen-reflection analysis) combined with the active challenge, and a depth camera if available.
