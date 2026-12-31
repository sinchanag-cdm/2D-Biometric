# Face test: tries, successes and wrong people

## 1. Real webcam

These runs used the OLD face model (FaceNet). The new model has not been tried on a webcam yet.

| Who sat there | Light | Version | Tries | Accepted |
|---|---|---|---|---|
| registered person | normal, run 1 | 1 | 10 | 5 |
| registered person | normal, run 2 | 1 | 10 | 9 |
| registered person | background light, run 2 | 1 | 10 | 8 |
| registered person | dim, run 2 | 1 | 10 | 9 |
| registered person | normal, run 3 | 2 | 10 | 10 |
| registered person | background light, run 3 | 2 | 10 | 10 |
| registered person | dim, run 3 | 2 | 10 | 9 |
| **brother** | normal | 2 | 10 | **10 (wrong)** |
| **brother** | background light | 2 | 10 | **7 (wrong)** |
| **brother** | dim | 2 | 10 | **9 (wrong)** |

- Registered person: version 1 accepted 31 of 40, version 2 accepted 29 of 30.
- **Brother: version 2 wrongly accepted 26 of 30 (87%).** His similarity was 0.38 to 0.68. The
  registered person's was 0.56 to 0.87 in most tries. The two overlap, so no threshold could
  accept one and refuse the other. That is why version 3 uses another face model.
- During run 3 the stored face was replaced automatically at background try 6 (similarity
  0.868), so the 14 tries after it used a newer stored face and threshold 0.52, and the 16
  before it the old scoring and threshold 0.56. Version 3 never replaces a face by itself.
- The one miss in run 3 (dim try 1, similarity 0.373) has no known cause.

## 2. Old and new face model on public photos (not webcam results)

| | FaceNet (old) | ArcFace w600k_r50 (new) |
|---|---|---|
| Threshold | 0.52 | 0.50 |
| Highest score of a stranger, 279 people (LFW) | 0.82 | 0.43 |
| Highest score of a stranger, 100 Indian film actors | 0.81 | 0.45 |
| Right person, middle score (LFW) | 0.86 | 0.79 |

Brothers and sisters. "Highest" is the best score one got against the other's stored face,
"own lowest" the worst score of the right person:

| Pair | Old: highest | Old: own lowest | New: highest | New: own lowest |
|---|---|---|---|---|
| Serena / Venus Williams | 0.70 | 0.71 | 0.44 | 0.57 |
| George W. / Jeb Bush | 0.59 | 0.83 | 0.35 | 0.77 |
| Michael / Ralf Schumacher | 0.52 | 0.63 | 0.26 | 0.58 |
| Kareena / Karisma Kapoor | 0.55 | 0.76 | 0.36 | 0.72 |
| Sunny / Bobby Deol | 0.45 | 0.69 | 0.26 | 0.59 |
| Mary-Kate / Ashley Olsen (twins, 4 photos) | 0.77 | - | **0.64** | - |

With the new model no brother or sister reached the threshold of 0.50, **except the twins**.
Five pairs are few, so a very similar brother or sister can still get in. That is what the
PIN in Settings is for: then the face alone opens nothing.

## 3. Simulated light on public photos (not webcam results)

Bad light was painted onto Labeled Faces in the Wild photos by `eval/light_sim.py`.
62 people, 5 photos to register and 3 other photos as tries: 186 tries in each light. All
versions were tested on the same photos. "Strangers" compares every try with 61 others.

| Light | Version 1 | Version 2 | Version 3 | Strangers let in, 1 / 2 / 3 (of 11346) |
|---|---|---|---|---|
| normal light | 180 (96.8%) | 185 (99.5%) | 185 (99.5%) | 40 / 15 / 0 |
| background light, mild | 143 (76.9%) | 148 (79.6%) | 147 (79.0%) | 25 / 7 / 0 |
| background light, strong | 176 (94.6%) | 182 (97.8%) | 182 (97.8%) | 46 / 14 / 0 |
| background light, extreme | 153 (82.3%) | 178 (95.7%) | 179 (96.2%) | 57 / 13 / 0 |
| light from one side | 163 (87.6%) | 168 (90.3%) | 168 (90.3%) | 40 / 12 / 0 |
| dim room | 178 (95.7%) | 184 (98.9%) | 183 (98.4%) | 32 / 13 / 0 |

In mild background light 38 of the 39 misses were pictures the app refused before comparing.

## Limits to mention in the report
- One photo is one try here. The real app averages several pictures.
- The actor photos are small (64 x 64) and collected from the web. Photos that clearly showed
  somebody else than their label were left out.
- The threshold of 0.50 was chosen after looking at these photos, so test it on the webcam.
- The face model is licensed by InsightFace for non-commercial research only.
- The blink or head-turn challenge is not part of this test.
