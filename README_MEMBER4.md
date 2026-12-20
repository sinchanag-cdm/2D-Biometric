# Member 4: liveness detection, screens, spoof trials, demo

## What's here
| Path | What it does |
|---|---|
| `liveness/metrics.py` | Eye, mouth, yaw and pitch measurements from MediaPipe landmarks |
| `liveness/detectors.py` | Blink, head-turn, look up/down and open-mouth detectors (all thresholds at the top) |
| `liveness/challenges.py` | Random 2–3 action challenge; `run_challenge()` returns True/False |
| `liveness/calibrate.py` | Guided tool to measure a user's numbers and check the thresholds |
| `ui/screens/` | Enrol and unlock screens (CustomTkinter) with live camera, prompts and arrows |
| `ui/liveness_demo.py` | Stand-alone window with both screens |
| `eval/run_spoof_trials.py` | Turns `data/liveness_log.txt` into tables, BPCER/APCER and a chart |
| `eval/results/` | Results of our 28 trials |
| `tests/` | 29 automated tests: `python -m pytest tests -v` |
| `docs/` | Report section (.md and .docx), demo script |
| `run_*.bat` | Double-click helpers for Windows |

## For the team
- **Member 1 (controller):** `from liveness.challenges import run_challenge` gives True/False. `run_challenge_detailed(identity_check=fn)` also returns the reason and 6 frames taken during the actions.
- **Member 2 (app):** embed `EnrolScreen(parent, enrol_fn=...)` and `UnlockScreen(parent, unlock_fn=..., on_use_password=...)` from `ui/screens/`.
- **Member 3 (face):** the liveness code uses your `face.detect.get_landmarks`. With MediaPipe 1.2.3, `detect.py` must create the model with `mp.tasks.vision...` (already changed on Member 4's copy).
- Needs: `opencv-python mediapipe numpy customtkinter matplotlib pytest`
