"""Seeded randomness. A tiny generator whose whole state is one integer.

Python's own `random` is avoided on purpose: its state is 625 numbers, which is
slow to save and fingerprint every turn.
"""

from hashlib import blake2b

_MASK = (1 << 64) - 1


class Rng:
    """SplitMix64."""

    __slots__ = ("state",)

    def __init__(self, state: int):
        self.state = state & _MASK

    def below(self, n: int) -> int:
        """A whole number from 0 to n - 1."""
        self.state = z = (self.state + 0x9E3779B97F4A7C15) & _MASK
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
        return ((z ^ (z >> 31)) * n) >> 64

    def between(self, low: int, high: int) -> int:
        """A whole number from low to high, both included."""
        return low + self.below(high - low + 1)


def derive(seed: int, *labels) -> int:
    """An independent generator state for one purpose, such as one chunk.

    It depends only on the seed and the labels, never on what was drawn before.
    """
    return int.from_bytes(blake2b(repr((seed, *labels)).encode(), digest_size=8).digest(), "big")
