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
import threading
from functools import lru_cache

import numpy as np

from crypto import keys

BCH_N = 127      # code length in bits
BCH_K = 15       # secret bits per block; BCH(127, 15) corrects 27 flipped bits

VERSION = 1
_lock = threading.Lock()


class _Bch127:
    """BCH(127, 15), with the same codewords as galois.BCH(127, 15), only much faster to start.

    The galois library compiles itself at every start, which kept a laptop busy for many
    seconds. This code is small enough to just try all 2^15 = 32768 codewords: two of them
    differ in at least 55 bits, so at most one lies within 27 bits of the face."""
    t = 27
    GENERATOR = 0x121788A4B84B67E2A60BF923F08EB      # its degree is 127 - 15 = 112

    def __init__(self):
        rows = []
        for i in range(BCH_K):                       # the codeword of each single message bit
            word = rest = 1 << (BCH_N - 1 - i)
            for bit in range(BCH_N - 1, BCH_N - BCH_K - 1, -1):
                if rest >> bit & 1:
                    rest ^= self.GENERATOR << (bit - (BCH_N - BCH_K))
            rows.append([(word ^ rest) >> b & 1 for b in range(BCH_N - 1, -1, -1)])
        self._rows = np.array(rows, dtype=np.uint8)
        packed = np.packbits(self._rows, axis=1)
        words = np.zeros((1, packed.shape[1]), dtype=np.uint8)
        for row in packed:                           # word number i belongs to message number i
            words = np.stack([words, words ^ row], axis=1).reshape(-1, packed.shape[1])
        self._words = words

    def encode(self, message) -> np.ndarray:
        return (np.asarray(message, dtype=np.int64) @ self._rows % 2).astype(np.uint8)

    def decode(self, noisy):
        """(message, flipped bits), with -1 flipped bits if there were too many to correct."""
        flipped = np.bitwise_count(self._words ^ np.packbits(noisy)).sum(axis=1)
        best = int(flipped.argmin())
        message = np.array([best >> b & 1 for b in range(BCH_K - 1, -1, -1)], dtype=np.uint8)
        return message, int(flipped[best]) if flipped[best] <= self.t else -1


class _Galois:
    """Any other code size (only for experiments)."""
    def __init__(self, n, k):
        import galois
        self._bits, self._code = galois.GF2, galois.BCH(n, k)
        self.t = self._code.t

    def encode(self, message):
        return np.asarray(self._code.encode(self._bits(message)), dtype=np.uint8)

    def decode(self, noisy):
        message, flipped = self._code.decode(self._bits(noisy), errors=True)
        return np.asarray(message, dtype=np.uint8), int(flipped)


@lru_cache(maxsize=4)
def _code(n: int, k: int):
    return _Bch127() if (n, k) == (BCH_N, BCH_K) else _Galois(n, k)


def warmup(n: int = BCH_N, k: int = BCH_K) -> None:
    """Make the code table once in the background."""
    with _lock:
        _code(n, k)


def correctable_bits(n: int = BCH_N, k: int = BCH_K) -> int:
    return int(_code(n, k).t)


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
    template = np.mean(np.stack(embeddings), axis=0)
    blocks = _blocks_for(template.size, n)
    dims = reliable_dims(template, blocks * n)
    bits = embedding_to_bits(template, dims)

    with _lock:
        code = _code(n, k)
        secret_bits = np.frombuffer(os.urandom(blocks * k), dtype=np.uint8) & 1
        offsets = []
        for b in range(blocks):
            codeword = code.encode(secret_bits[b * k:(b + 1) * k])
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

    with _lock:
        code = _code(n, k)
        secret_parts = []
        for b in range(total // n):
            noisy = bits[b * n:(b + 1) * n] ^ offset[b * n:(b + 1) * n]
            message, n_errors = code.decode(noisy)
            if n_errors < 0:            # more flipped bits than the code can fix
                return None
            secret_parts.append(message)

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


def reproduce(frames, helper_data: bytes):
    from face import embed
    embeddings = embed.get_embeddings(frames)
    return reproduce_embeddings(embeddings, helper_data) if embeddings else None
