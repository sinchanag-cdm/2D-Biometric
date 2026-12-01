"""face/embed.py - FaceNet face embeddings via DeepFace (Member 3).

Main functions other modules use:
    get_embedding(frame)        -> unit-length embedding (NumPy array), or None if the frame is not usable
    get_embeddings(frames)      -> list of embeddings, skipping unusable frames
    make_template(embeddings)   -> one averaged, unit-length embedding (the enrolled face)
    cosine_similarity(a, b)     -> float, higher means more alike (max 1.0)
    embed_crop(crop)            -> embedding of an already-cropped face image

The first call downloads the FaceNet weights (about 90 MB) and needs internet once.
"""
import numpy as np

from face.detect import get_face_crop

# "Facenet" gives 128 numbers, "Facenet512" gives 512. We may switch to 512 at Stage 4
# if the fuzzy extractor needs more bits. Everything else works with either.
MODEL_NAME = "Facenet"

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
    v = np.asarray(vector, dtype=np.float64)
    norm = np.linalg.norm(v)
    if norm == 0:
        raise ValueError("Embedding has zero length.")
    return v / norm


def embed_crop(crop):
    """Return the unit-length embedding of a cropped BGR face image."""
    deepface = _get_deepface()
    result = deepface.represent(
        img_path=crop,                # a BGR NumPy image, as OpenCV gives us
        model_name=MODEL_NAME,
        detector_backend="skip",      # we already cropped the face in detect.py
        enforce_detection=False,
        align=False,
    )
    first = result[0]
    if isinstance(first, list):       # some DeepFace versions nest the result
        first = first[0]
    return _normalise(first["embedding"])


def get_embedding(frame):
    """Embedding for the face in a full camera frame, or None if the frame fails the checks."""
    crop = get_face_crop(frame)
    if crop is None:
        return None
    return embed_crop(crop)


def get_embeddings(frames):
    """Embeddings for every usable frame. Frames that fail the quality checks are skipped."""
    embeddings = []
    for frame in frames:
        emb = get_embedding(frame)
        if emb is not None:
            embeddings.append(emb)
    return embeddings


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