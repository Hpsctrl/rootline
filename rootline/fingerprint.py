"""Deterministic, keyless text fingerprints for Relate's native vector index.

Rootline does not call an embedding service. A fingerprint is a signed
character-n-gram hash of a title or artist name, computed here from the
committed seed and computed the same way again for a user's query. No model,
no download, no API key and no network are involved: the same input always
produces the same vector on every machine.

The vectors live in Relate itself (``r.vec`` / ``a.vec``) and are searched by
the engine's ``VECTOR INDEX`` + ``SEARCH`` clause. ``search.py`` fuses that
native vector ranking with the BM25 full-text ranking *in Cypher* using
reciprocal rank fusion - see ``queries.HYBRID_SEARCH``.
"""
import hashlib
import math
import re

DIM = 64
_NON_WORD = re.compile(r"[^0-9A-Za-z]+")


def normalize(text):
    """Lowercase, drop punctuation, collapse whitespace to single spaces."""
    return " ".join(_NON_WORD.sub(" ", (text or "").lower()).split())


def grams(text, sizes=(2, 3, 4)):
    """Distinct character n-grams of the normalised text, with word edges."""
    padded = " " + normalize(text) + " "
    out = set()
    for n in sizes:
        for i in range(len(padded) - n + 1):
            g = padded[i:i + n]
            if g.strip():
                out.add(g)
    return out


def vector(text, dim=DIM):
    """Unit-length signed hash vector over the text's character n-grams."""
    acc = [0.0] * dim
    for gram in grams(text):
        digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] & 1 else -1.0
        acc[idx] += sign
    norm = math.sqrt(sum(value * value for value in acc))
    if not norm:
        # Relate's cosine function rejects an all-zero vector. Give the few
        # punctuation-only titles a valid (if meaningless) direction.
        acc[0] = 1.0
        norm = 1.0
    return [round(value / norm, 6) for value in acc]


def cypher_vector(text, dim=DIM):
    """A typed vector literal for the loader (Relate 1.5.0 accepts this)."""
    values = ", ".join(f"{v:.6f}" for v in vector(text, dim))
    return f"vector([{values}], {dim}, FLOAT32)"


def cosine(a, b):
    """Pure-Python cosine, used by the offline benchmark's sanity check."""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
