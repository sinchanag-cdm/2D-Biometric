"""Fake faces for tests: a 'person' is a random direction, each frame adds a little noise.
This lets the face logic be tested without a camera or the FaceNet model."""
import numpy as np


def new_person(rng, dim=128):
    v = rng.normal(size=dim)
    return v / np.linalg.norm(v)


def frames_of(person, rng, count=5, noise=0.25):
    out = []
    for _ in range(count):
        e = person + rng.normal(scale=noise / np.sqrt(person.size), size=person.size)
        out.append(e / np.linalg.norm(e))
    return out
