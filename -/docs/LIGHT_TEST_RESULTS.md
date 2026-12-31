# Background light test: tries and successes

**These are simulated results, not webcam results.** Bad light was painted onto public
photos (Labeled Faces in the Wild) by `eval/light_sim.py`. For webcam numbers run
`python eval/light_test.py`.

71 people. 5 photos register the face, 3 other photos are unlock tries, so 213 tries in
each light. A try succeeds only if the app accepts the picture and the similarity is at
least 0.56. Every try was also compared with the 70 other people.

| Light | Old app: worked | New app: worked | New app: strangers let in |
|---|---|---|---|
| normal light | 207/213 (97.2%) | 207/213 (97.2%) | 55/14910 (0.37%) |
| background light, mild | 90/213 (42.3%) | 166/213 (77.9%) | 39/14910 (0.26%) |
| background light, strong | 18/213 (8.5%) | 201/213 (94.4%) | 65/14910 (0.44%) |
| background light, extreme | 0/213 (0.0%) | 176/213 (82.6%) | 84/14910 (0.56%) |
| light from one side | 135/213 (63.4%) | 190/213 (89.2%) | 54/14910 (0.36%) |
| dim room | 0/213 (0.0%) | 205/213 (96.2%) | 44/14910 (0.30%) |

## What changed
The old app refused most backlit pictures as "too dark" or "blurry" before comparing the
face. The new app first brightens a dark or washed-out face (`fix_light()` in
`face/detect.py`), then checks and compares it.

## Limits to mention in the report
- One photo is one try here. The real app takes several pictures and averages them.
- Press photos differ in age, pose and camera, so they are harder than one person at one laptop.
- "Mild" scores lower than "strong" because 42 pictures were still refused as blurry. In
  the app this shows "hold still" and it keeps trying for 15 seconds.
- The brightening rule was adjusted while looking at these same photos, so expect slightly
  lower numbers on new ones.
- The blink or head-turn challenge is not part of this test.
