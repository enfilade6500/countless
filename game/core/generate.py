"""Chunk generation: a pure function of the world seed and the chunk's position.

Nothing here depends on which chunks exist already, so the order in which a
player explores can never change the map.
"""

from hashlib import shake_256

import numpy as np

from .rng import Rng, derive
from .rules import CHUNK, KINDS, MAX_SPAWNS_PER_CHUNK, SAFE_START, START
from .state import FLOOR, WALL

_WALL_CHANCE = 108  # out of 256, before smoothing
_SMOOTHING = 2
_CENTRE = CHUNK // 2


def generate(seed: int, cx: int, cy: int) -> tuple[bytes, list[tuple[str, int, int]]]:
    """The chunk's tiles, and the (kind, x, y) of each creature that starts there.

    Every floor cell can reach the chunk's centre without leaving the chunk, and
    each edge has a gate that lines up with the neighbour's. So the whole world
    is connected, however far it extends.
    """
    rows = _rough_terrain(seed, cx, cy)
    # Work on a copy with a one-cell wall around it, so walking off an edge
    # needs no special case.
    side = CHUNK + 2
    grid = np.zeros((side, side), np.uint8)
    grid[1:-1, 1:-1] = rows
    cells = bytearray(grid.tobytes())
    centre = (_CENTRE + 1) * side + _CENTRE + 1
    cells[centre] = FLOOR

    reached = _flood(cells, centre, side)
    for gx, gy in _gates(seed, cx, cy):
        if not reached[(gy + 1) * side + gx + 1]:
            _carve_to_centre(cells, gx, gy, side)
            reached = _flood(cells, centre, side)

    # Pockets that cannot be reached become solid.
    grid = np.frombuffer(reached, np.uint8).reshape(side, side)[1:-1, 1:-1]
    tiles = np.where(grid, FLOOR, WALL).astype(np.uint8).tobytes()
    return tiles, _spawns(seed, cx, cy, tiles)


def _noise(seed: int, cx: int, cy: int) -> np.ndarray:
    raw = shake_256(repr((seed, "terrain", cx, cy)).encode()).digest(CHUNK * CHUNK)
    return np.frombuffer(raw, np.uint8).reshape(CHUNK, CHUNK) < _WALL_CHANCE


def _rough_terrain(seed: int, cx: int, cy: int) -> np.ndarray:
    """Smoothed noise. It reads the neighbours' noise so that no seams show."""
    wall = np.block([[_noise(seed, cx + i, cy + j) for i in (-1, 0, 1)] for j in (-1, 0, 1)])
    m = _SMOOTHING
    wall = wall[CHUNK - m : 2 * CHUNK + m, CHUNK - m : 2 * CHUNK + m].astype(np.uint8)
    for _ in range(_SMOOTHING):
        across = wall[:, :-2] + wall[:, 1:-1] + wall[:, 2:]
        wall = ((across[:-2] + across[1:-1] + across[2:]) >= 5).astype(np.uint8)
    return np.where(wall, WALL, FLOOR)


def _gates(seed: int, cx: int, cy: int) -> list[tuple[int, int]]:
    """One open cell on each edge. Both chunks that share an edge compute the same one."""

    def offset(axis: str, x: int, y: int) -> int:
        return derive(seed, "gate", axis, x, y) % CHUNK

    last = CHUNK - 1
    return [
        (0, offset("west", cx, cy)),
        (last, offset("west", cx + 1, cy)),
        (offset("north", cx, cy), 0),
        (offset("north", cx, cy + 1), last),
    ]


def _carve_to_centre(cells: bytearray, x: int, y: int, side: int) -> None:
    """Open a path from an edge cell: straight in, then along."""
    inward_x = x in (0, CHUNK - 1)
    while True:
        cells[(y + 1) * side + x + 1] = FLOOR
        if x == y == _CENTRE:
            return
        if x != _CENTRE and (inward_x or y == _CENTRE):
            x += 1 if x < _CENTRE else -1
        else:
            y += 1 if y < _CENTRE else -1


def _flood(cells: bytearray, start: int, side: int) -> bytearray:
    """1 for each floor cell reachable from start by orthogonal steps."""
    reached = bytearray(len(cells))
    reached[start] = 1
    stack = [start]
    while stack:
        here = stack.pop()
        for there in (here + 1, here - 1, here + side, here - side):
            if cells[there] and not reached[there]:
                reached[there] = 1
                stack.append(there)
    return reached


def _spawns(seed: int, cx: int, cy: int, tiles: bytes) -> list[tuple[str, int, int]]:
    rng = Rng(derive(seed, "spawns", cx, cy))
    kinds = sorted(KINDS)
    floor = [i for i, tile in enumerate(tiles) if tile != WALL]
    result = []
    for _ in range(rng.below(MAX_SPAWNS_PER_CHUNK + 1)):
        if not floor:
            break
        i = floor.pop(rng.below(len(floor)))
        kind = kinds[rng.below(len(kinds))]
        x, y = cx * CHUNK + i % CHUNK, cy * CHUNK + i // CHUNK
        if max(abs(x - START[0]), abs(y - START[1])) > SAFE_START:
            result.append((kind, x, y))
    return result
