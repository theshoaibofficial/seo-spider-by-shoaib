"""MinHash signatures + LSH banding for near-duplicate content (Screaming Frog uses minhash, 90% default)."""
import hashlib
import re

import numpy as np

N = 256
BANDS, ROWS = 64, 4
_rng = np.random.RandomState(42)
# multiply-add hashing mod 2^64: with an odd multiplier each one is a bijection on 64-bit values, so the
# minimums are independent. (The old a*x+b mod 2^61-1 with small a,x barely wrapped, which made every
# "permutation" pick nearly the same shingle and inflated similarity: 21% real overlap read as 94%.)
_A = (_rng.randint(0, 1 << 62, size=N, dtype=np.int64).astype(np.uint64) << np.uint64(1)) | np.uint64(1)
_B = _rng.randint(0, 1 << 62, size=N, dtype=np.int64).astype(np.uint64)


def signature(text, k=3):
    words = re.findall(r"\w+", (text or "").lower())
    if len(words) < k + 2:
        return None
    sh = {" ".join(words[i:i + k]) for i in range(len(words) - k + 1)}
    hs = np.array([int.from_bytes(hashlib.blake2b(s.encode("utf-8", "ignore"), digest_size=8).digest(), "little")
                   for s in sh], dtype=np.uint64)
    with np.errstate(over="ignore"):
        m = np.outer(_A, hs) + _B[:, None]      # wraps mod 2^64 by design
    return m.min(axis=1).tolist()


def similarity(a, b):
    if not a or not b:
        return 0.0
    return sum(1 for x, y in zip(a, b) if x == y) / float(N)


def near_duplicates(sigs, threshold):
    """sigs: {key: signature}. Returns {key: [(other, pct)]} for pairs >= threshold (0-100)."""
    buckets = {}
    for key, sig in sigs.items():
        if not sig:
            continue
        for b in range(BANDS):
            band = tuple(sig[b * ROWS:(b + 1) * ROWS])
            buckets.setdefault((b, band), []).append(key)
    cands = set()
    for keys in buckets.values():
        if 1 < len(keys) < 500:
            for i in range(len(keys)):
                for j in range(i + 1, len(keys)):
                    cands.add((keys[i], keys[j]) if keys[i] < keys[j] else (keys[j], keys[i]))
    out = {}
    t = threshold / 100.0
    for a, b in cands:
        s = similarity(sigs[a], sigs[b])
        if s >= t:
            pct = round(s * 100, 1)
            out.setdefault(a, []).append((b, pct))
            out.setdefault(b, []).append((a, pct))
    for k in out:
        out[k].sort(key=lambda x: -x[1])
    return out
