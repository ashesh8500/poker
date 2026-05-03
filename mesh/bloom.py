from __future__ import annotations

import math
import hashlib


class BloomFilter:
    """Space-efficient set to avoid re-gossiping packets.

    False positives possible; no false negatives.
    """

    def __init__(self, expected_items=2048, false_positive_rate=0.01):
        m = -expected_items * math.log(false_positive_rate) / (math.log(2) ** 2)
        self.m = int(m)
        self.k = max(1, int((self.m / expected_items) * math.log(2)))
        self.bits = bytearray((self.m + 7) // 8)

    def _hashes(self, data: bytes):
        h1 = hashlib.sha256(data).digest()
        h2 = hashlib.blake2s(data).digest()
        for i in range(self.k):
            idx = (h1[i] + (h2[i] << 8) + i * 1315423911) % self.m
            yield idx

    def add(self, data: bytes):
        for idx in self._hashes(data):
            self.bits[idx // 8] |= 1 << (idx % 8)

    def __contains__(self, data: bytes):
        for idx in self._hashes(data):
            if not (self.bits[idx // 8] & (1 << (idx % 8))):
                return False
        return True
