# Other glasses and other hair, from one normal registration

78 people, 271 tries, 161,123 comparisons with strangers, from public photos (Labeled Faces in the Wild). The glasses and
the fringe were DRAWN on the photos of the try. They were drawn by other code, with other shapes, than `face/looks.py`
uses at registration. This is a simulation, not people who really changed their hair, so a real check can go worse.

| Registered as they are, now with | recognised before | recognised now |
|---|---|---|
| nothing changed | 99.6% | 99.6% |
| glasses | 95.9% | 98.9% |
| another frame | 98.9% | 99.3% |
| a fringe | 98.2% | 98.5% |
| a fringe and glasses together | 75.6% | 93.7% |
| registered with glasses, now without (198 tries) | 97.0% | 99.0% |

Strangers accepted in the first five rows: 0 before and 0 now. The needed similarity is still 0.50. The most similar
stranger came to 0.47 (0.36 before), so there is less room than before. In the last row 1 of 12,870 was accepted, before
as well as now. Two sisters (Serena and Venus Williams) came to 0.46 at most and were kept apart.
