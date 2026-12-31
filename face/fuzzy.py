"""M6 - Fuzzy extractor (Member 3): turn a face into the same key every time.

A key must come out EXACTLY the same every time, but a face never gives exactly
the same numbers twice. A fuzzy extractor fixes that with an error-correcting code
(the idea that lets a scratched CD still play). This is the "code-offset" method:

ENROL
  1. face -> embedding -> bit string b       (bit = 1 if the number is above the
                                              embedding's own median, else 0)
  2. random secret s -> BCH encode -> codeword c
  3. helper data h = b XOR c                  (stored; alone it does not give s)
  4. key = HKDF(s), check = HMAC(key)         (check lets us spot a wrong decode)

UNLOCK
  1. new face -> bits b'  (a few bits differ from b)
  2. b' XOR h = c with a few flipped bits
  3. BCH decode corrects up to t flipped bits -> s -> key
  4. key is accepted only if HMAC(key) equals the stored check

BCH(127, 15) corrects 27 flipped bits out of 127 (about 21%). A different person
should flip about half the bits (~63), far more than 27, so decoding fails.

Interface (section 11.3 of the notes):
  enrol(frames)                -> (helper_data: bytes, key: bytes)
  reproduce(frames, helper)    -> key: bytes, or None
"""
import json
import os
from functools import lru_cache

import numpy as np

from crypto import keys

BCH_N = 127      # code length in bits
BCH_K = 15       # secret bits per block; BCH(127, 15) corrects 27 flipped bits

VERSION = 2      # 1 = made with the old picture scaling (see face/embed.py)


@lru_cache(maxsize=4)
def _code(n: int, k: int):
    import galois
    return galois.BCH(n, k)


def correctable_bits(n: int = BCH_N, k: int = BCH_K) -> int:
    return int(_code(n, k).t)


def warm_up():
    """galois compiles its code the first time it is used (about 10 s, and longer on a
    slow laptop). Do that while the app starts, not while somebody is registering."""
    rng = np.random.default_rng(0)
    face = [rng.normal(size=BCH_N + 1)]
    helper, _ = enrol_embeddings(face)
    reproduce_embeddings(face, helper)


# ---------------- step 1: embedding -> bits ----------------

def embedding_to_bits(embedding, dims=None) -> np.ndarray:
    """Each number becomes 1 if it is above the embedding's median, else 0.
    `dims` picks (and orders) which numbers are used."""
    e = np.asarray(embedding, dtype=np.float64).reshape(-1)
    bits = (e > np.median(e)).astype(np.uint8)
    return bits if dims is None else bits[np.asarray(dims)]


def reliable_dims(template, count: int) -> list[int]:
    """The `count` numbers farthest from the median flip least often between sessions."""
    t = np.asarray(template, dtype=np.float64).reshape(-1)
    distance = np.abs(t - np.median(t))
    return sorted(int(i) for i in np.argsort(-distance)[:count])


def bit_error_rate(emb_a, emb_b) -> float:
    """Fraction of bits that differ: the key number for choosing the code (section 11.3)."""
    return float(np.mean(embedding_to_bits(emb_a) != embedding_to_bits(emb_b)))


# ---------------- core: works on embeddings ----------------

def _blocks_for(dim: int, n: int) -> int:
    if dim < n:
        raise ValueError(f"embedding has {dim} numbers, the code needs at least {n}")
    return dim // n


def enrol_embeddings(embeddings, n: int = BCH_N, k: int = BCH_K):
    """(helper_data bytes, key bytes) from a list of enrolment embeddings."""
    import galois

    template = np.mean(np.stack(embeddings), axis=0)
    blocks = _blocks_for(template.size, n)
    dims = reliable_dims(template, blocks * n)
    bits = embedding_to_bits(template, dims)

    code = _code(n, k)
    secret_bits = np.frombuffer(os.urandom(blocks * k), dtype=np.uint8) & 1
    offsets = []
    for b in range(blocks):
        message = galois.GF2(secret_bits[b * k:(b + 1) * k])
        codeword = np.asarray(code.encode(message), dtype=np.uint8)
        offsets.append(codeword ^ bits[b * n:(b + 1) * n])

    salt = os.urandom(16)
    key = _derive(secret_bits, salt)
    helper = {
        "v": VERSION, "n": n, "k": k, "dims": dims,
        "offset": np.packbits(np.concatenate(offsets)).tobytes().hex(),
        "bits": blocks * n,
        "salt": salt.hex(),
        "check": keys.check_value(key).hex(),
    }
    return json.dumps(helper).encode(), key


def reproduce_embeddings(embeddings, helper_data: bytes):
    """Key, or None if the face is not close enough (or helper data is damaged)."""
    import galois

    try:
        h = json.loads(helper_data)
        n, k, dims, total = h["n"], h["k"], h["dims"], h["bits"]
        offset = np.unpackbits(np.frombuffer(bytes.fromhex(h["offset"]), dtype=np.uint8))[:total]
        salt, check = bytes.fromhex(h["salt"]), bytes.fromhex(h["check"])
        probe = np.mean(np.stack(embeddings), axis=0)   # averaging frames cuts noise
        bits = embedding_to_bits(probe, dims)
    except (ValueError, KeyError, TypeError, IndexError):
        return None
    if len(bits) != total or len(offset) != total:
        return None

    code = _code(n, k)
    secret_parts = []
    for b in range(total // n):
        noisy = galois.GF2((bits[b * n:(b + 1) * n] ^ offset[b * n:(b + 1) * n]).astype(np.uint8))
        message, n_errors = code.decode(noisy, errors=True)
        if int(n_errors) < 0:            # more flipped bits than the code can fix
            return None
        secret_parts.append(np.asarray(message, dtype=np.uint8))

    key = _derive(np.concatenate(secret_parts), salt)
    return key if keys.same(keys.check_value(key), check) else None


def _derive(secret_bits, salt: bytes) -> bytes:
    return keys.hkdf(np.packbits(secret_bits).tobytes(), "facelock-face-key", salt)


# ---------------- the agreed interface: works on camera frames ----------------

def enrol(frames):
    from face import embed
    embeddings = embed.get_embeddings(frames)
    if len(embeddings) < 3:
        raise ValueError("not enough good frames to enrol (need at least 3)")
    return enrol_embeddings(embeddings)


def _version(helper_data) -> int:
    try:
        return json.loads(helper_data)["v"]
    except (ValueError, KeyError, TypeError):
        return VERSION


def reproduce(frames, helper_data: bytes):
    from face import embed
    embeddings = embed.get_embeddings(frames, legacy=_version(helper_data) == 1)
    return reproduce_embeddings(embeddings, helper_data) if embeddings else None
