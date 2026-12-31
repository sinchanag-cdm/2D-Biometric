"""face/embed.py - FaceNet face embeddings via DeepFace (Member 3).

The app no longer decides with FaceNet: see face/match_model.py. FaceNet is still used for
the fuzzy-key experiments, and once for people who registered with it and register again.

Main functions other modules use:
    get_embedding(frame)        -> unit-length embedding (NumPy array), or None if the frame is not usable
    get_embeddings(frames)      -> list of embeddings, skipping unusable frames
    make_template(embeddings)   -> one averaged, unit-length embedding (the enrolled face)
    cosine_similarity(a, b)     -> float, higher means more alike (max 1.0)
    embed_crop(crop)            -> embedding of an already-cropped face image
    embed_crops(crops)          -> embeddings of several crops in one batch (faster)

Preprocessing (checked against the DeepFace 0.0.104/0.0.105 source):
  * get_face_crop() now gives a tight, eye-levelled, SQUARE 160x160 crop, so DeepFace's
    resize step does nothing. The old loose rectangle was padded with black bars.
  * FaceNet was trained on RGB pictures that were each scaled to mean 0 and spread 1.
    DeepFace's default gives it BGR pictures scaled 0..1 instead. That still works, but
    every score is less steady. We now ask for the right scaling and pass RGB.
    legacy=True gives the old numbers, only to check people who registered before this.

The first call downloads the FaceNet weights (about 90 MB) and needs internet once.
"""
import numpy as np

from face.detect import get_face_crop

# "Facenet" gives 128 numbers, "Facenet512" gives 512. We may switch to 512 at Stage 4
# if the fuzzy extractor needs more bits. Everything else works with either.
MODEL_NAME = "Facenet"

# TensorFlow prepares itself again (1-3 s) for every NEW batch size. Always using the
# same size means it does that once, while the app starts, and never during a face check.
BATCH = 5

_deepface = None


def _get_deepface():
    """Import DeepFace only when first needed, because importing it is slow."""
    global _deepface
    if _deepface is None:
        from deepface import DeepFace
        _deepface = DeepFace
    return _deepface


def _normalise(vector):
    """Scale a vector to length 1, so comparing faces only depends on direction."""
    v = np.asarray(vector, dtype=np.float64).reshape(-1)   # a batch of 1 can come back as (1, 128)
    norm = np.linalg.norm(v)
    if norm == 0:
        raise ValueError("Embedding has zero length.")
    return v / norm


def _model_input(crop, legacy):
    """(picture, DeepFace normalization) for one BGR crop."""
    if legacy or MODEL_NAME != "Facenet":
        return np.ascontiguousarray(crop), "base"
    return np.ascontiguousarray(crop[..., ::-1]), "Facenet"


def embed_crop(crop):
    """Return the unit-length embedding of a cropped BGR face image."""
    crop, normalization = _model_input(crop, legacy=False)
    deepface = _get_deepface()
    result = deepface.represent(
        img_path=crop,
        normalization=normalization,
        model_name=MODEL_NAME,
        detector_backend="skip",      # we already cropped the face in detect.py
        enforce_detection=False,
        align=False,
    )
    first = result[0]
    if isinstance(first, list):       # some DeepFace versions nest the result
        first = first[0]
    return _normalise(first["embedding"])


def embed_crops(crops, legacy=False):
    """Unit-length embeddings of several cropped faces, in one batch."""
    if len(crops) == 0:
        return []
    deepface = _get_deepface()
    out = []
    for i in range(0, len(crops), BATCH):
        part = [_model_input(c, legacy)[0] for c in crops[i:i + BATCH]]
        results = deepface.represent(
            img_path=part + [part[-1]] * (BATCH - len(part)),     # fill up to BATCH
            normalization=_model_input(crops[i], legacy)[1],
            model_name=MODEL_NAME,
            detector_backend="skip",
            enforce_detection=False,
            align=False,
        )
        for r in results[:len(part)]:
            first = r[0] if isinstance(r, list) else r
            out.append(_normalise(first["embedding"]))
    return out


def embed_for_match(crops):
    """One row per crop: [new embedding | old embedding].

    Only face_key.prove_old() uses it: version 2 registrations need the first half,
    version 1 (before the picture scaling was corrected) the second half.
    """
    return np.hstack([np.stack(embed_crops(crops)), np.stack(embed_crops(crops, legacy=True))])


def warm_up():
    """Load FaceNet and run it once, so the first face check is as fast as the others."""
    embed_crops([np.full((160, 160, 3), 128, dtype=np.uint8)])


def get_embedding(frame):
    """Embedding for the face in a full camera frame, or None if the frame fails the checks."""
    crop = get_face_crop(frame)
    if crop is None:
        return None
    return embed_crop(crop)


def get_embeddings(frames, legacy=False):
    """Embeddings for every usable frame. Frames that fail the quality checks are skipped."""
    crops = [c for c in (get_face_crop(f) for f in frames) if c is not None]
    return embed_crops(crops, legacy=legacy)


def make_template(embeddings):
    """Average several embeddings of the same person into one template."""
    if len(embeddings) == 0:
        raise ValueError("No embeddings to average.")
    return _normalise(np.mean(np.stack(embeddings), axis=0))


def cosine_similarity(a, b):
    """Cosine similarity between two embeddings (1.0 = identical direction)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
