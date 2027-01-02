# Face recognition results

Made by `eval/run_face_trials.py` with public photos (Labeled Faces in the Wild). The light and the glasses are SIMULATED. No webcam was used, so your own laptop can do better or worse.

| | new model (ArcFace) | old model (FaceNet) |
|---|---|---|
| Accuracy (balanced) | 99.3% | 78.6% |
| FAR, a stranger is accepted | 0.010% | 0.031% |
| FRR, the right person is refused | 1.3% | 42.9% |
| EER | 1.1% | 12.6% |
| Tries of the right person / of strangers | 1,269 / 92,548 | 1,269 / 92,548 |
| Similarity needed | 0.50 | 0.70 |

## Light (47 people, one picture per try)

| Light | right person accepted, new | old | strangers accepted, new | old |
|---|---|---|---|---|
| normal | 99.3% | 87.9% | 0.015% | 0.062% |
| morning sun from the side | 98.6% | 81.6% | 0.016% | 0.078% |
| warm bulb | 99.3% | 76.6% | 0.015% | 0.046% |
| white LED | 99.3% | 88.7% | 0.015% | 0.046% |
| evening, dim | 99.3% | 30.5% | 0.015% | 0.031% |
| very dim | 98.6% | 2.8% | 0.015% | 0.0% |
| window behind | 97.9% | 28.4% | 0.016% | 0.047% |
| too bright | 96.5% | 85.8% | 0.016% | 0.047% |
| low contrast | 99.3% | 31.9% | 0.015% | 0.046% |

Accepted stranger, counted in every light: photo "Michael_Schumacher 8" with similarity 0.68 to Rubens_Barrichello and 0.1 to the other photos of its own folder. Far below 0.5 to its own folder means it is probably filed under the wrong name.

## Appearance (new model, one picture per try)

| | people | tries | right person accepted | strangers accepted |
|---|---|---|---|---|
| photo of another day | 129 | 731 | 99.2% | 0.0% |
| registered serious, now smiling | 86 | 259 | 98.8% | 0.0% |
| registered smiling, now serious | 73 | 267 | 98.9% | 0.0% |
| registered straight, head turned 15 to 40 degrees | 112 | 280 | 99.6% | 0.0% |
| registered as they are, now with glasses drawn on | 129 | 731 | 95.1% | 0.0% |

Limits: identical twins and some very similar brothers and sisters can still pass. The photos show well-known people, mostly adults, and not all skin tones and ages equally.
