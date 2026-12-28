"""The records that make up the game state."""

from dataclasses import dataclass

import numpy as np

from .rules import CHUNK

# Tile codes. Anything other than WALL can be walked on and seen through.
WALL = 0
FLOOR = 1

PLAYER_ID = 0

# y grows downwards, so north is -1.
DIRECTIONS = {
    "n": (0, -1), "ne": (1, -1), "e": (1, 0), "se": (1, 1),
    "s": (0, 1), "sw": (-1, 1), "w": (-1, 0), "nw": (-1, -1),
}


@dataclass(slots=True)
class Player:
    x: int
    y: int
    hp: int
    max_hp: int

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass(slots=True)
class Creature:
    id: int
    kind: str
    x: int
    y: int
    hp: int
    alert: int = 0  # turns left of chasing the player; 0 means unaware

    def as_list(self) -> list:
        return [self.id, self.kind, self.x, self.y, self.hp, self.alert]


class Chunk:
    """A CHUNK x CHUNK square of the world.

    `tiles` and `seen` are flat byte arrays, row by row. The `_grid` attributes
    are numpy windows onto the same memory. `creatures` is keyed by cell index,
    so two creatures can never share a cell.
    """

    __slots__ = ("cx", "cy", "tiles", "seen", "tiles_grid", "seen_grid", "creatures", "frozen_at")

    def __init__(self, cx: int, cy: int, tiles: bytes, seen: bytes | None = None):
        self.cx = cx
        self.cy = cy
        self.tiles = bytearray(tiles)
        self.seen = bytearray(seen if seen is not None else CHUNK * CHUNK)
        if len(self.tiles) != CHUNK * CHUNK or len(self.seen) != CHUNK * CHUNK:
            raise ValueError("a chunk has the wrong number of cells")
        self.tiles_grid = np.frombuffer(self.tiles, np.uint8).reshape(CHUNK, CHUNK)
        self.seen_grid = np.frombuffer(self.seen, np.uint8).reshape(CHUNK, CHUNK)
        self.creatures: dict[int, Creature] = {}
        self.frozen_at: int | None = None  # first turn this chunk missed; None while active

    def creatures_by_id(self) -> list[Creature]:
        return sorted(self.creatures.values(), key=lambda c: c.id)


def cell_index(x: int, y: int) -> int:
    """Where world cell (x, y) sits inside its chunk."""
    return (y & (CHUNK - 1)) * CHUNK + (x & (CHUNK - 1))
