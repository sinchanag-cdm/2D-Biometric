# Demo script: liveness part (Member 4)

About **4–5 minutes**. Rehearse once with the team so the hand-overs are smooth.

## Before the demo (10 minutes earlier)

- [ ] Laptop plugged in; close Zoom, Teams, Meet and browser tabs (they can block the camera).
- [ ] Sit **facing** a light or window, not with a light behind you.
- [ ] Double-click `run_screens.bat` once to check the camera opens, then close it.
- [ ] Have a **printed photo** (or a photo on a phone) of yourself ready for the spoof demo.
- [ ] Optional: a short phone video of yourself turning your head and blinking, for the replay attack.
- [ ] Open `eval/results/liveness_trials.png` in the background as a backup.

## The demo

| Time | Do | Say |
|---|---|---|
| 0:00 | Show the app's Enrol tab | "Before we trust a face, we check it's a live person, not a photo or video. We do that with random challenges." |
| 0:30 | Click **Start enrolment**, follow the prompts | "It first measures my face looking straight, so the thresholds fit my face and this camera. Now it asks for random actions, picked with Python's `secrets` module so nobody can predict them. The arrow shows which way to move." |
| 1:30 | Result shows green | "Liveness passed, and it captured 10 face frames for Member 3's face enrolment." |
| 1:45 | Go to the **Unlock** tab and click **Unlock with face** | "Every unlock gives a new random sequence. The frames saved during the actions go to the face match, so the person doing the actions must be the enrolled person." |
| 2:30 | Click **Unlock** again and hold up the **photo** | "Now an attack with a printed photo. It can't blink or open its mouth..." (wait for the red result) "...so it times out and is rejected." |
| 3:15 | Optional: play the **video** to the camera | "A replayed video does the actions in a fixed order. The moment it does a different action from the one asked, it's rejected." |
| 3:45 | Show the chart `liveness_trials.png` | "In 28 trials, all 6 photo attacks and 3 of 4 video replays were rejected, and 14 of 18 real attempts passed. In the report these are APCER 10% and BPCER 22%, the standard measures for this." |
| 4:15 | Hand over | "If the face option fails 3 times, the screen locks for 30 seconds and offers the password, which Member 2 will show now." |

## If something goes wrong

- **Camera won't open:** close other camera apps; if that doesn't help, show the chart and the log in `data/liveness_log.txt`, then run `python -m pytest tests -v` to show all tests passing.
- **A real attempt fails:** say "It timed out because I moved too little, which is the system being strict," and click **Try again**. Smaller, clearer movements and good light help.
- **Asked "can a deepfake beat it?":** "A recorded video almost never matches the random sequence. A live deepfake or a 3D mask is beyond this project's scope; that's in our limitations and future work."
