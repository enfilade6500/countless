"""What all tests share."""

from functools import lru_cache

import game.core.game as core

# Hundreds of tests start in the same few places. A chunk is a pure function of its place, which
# test_lands.py and test_worlds.py make sure of with the plain function, so games may share them.
core.generate = lru_cache(maxsize=8192)(core.generate)
