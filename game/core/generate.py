"""Chunk generation: a pure function of the run's seed, the world and the chunk's position.

Nothing here depends on which chunks exist already, so the order in which a
player explores can never change the map. Whole numbers only, so that every
machine makes the same terrain.
"""

from functools import lru_cache
from hashlib import shake_256

import numpy as np

from .rng import Rng, derive
from .rules import CHUNK, PORTAL_CHANCE, SAFE_START, START
from .state import PORTAL
from .worlds import HOME, Biome, Nature, nature

_CENTRE = CHUNK // 2
_MARGIN = 2  # cells of the neighbours that smoothing reads
_SIDE = CHUNK + 2  # a chunk with a blocked cell all round, for flooding
_WIDE = CHUNK + 2 * _MARGIN


def generate(seed: int, cx: int, cy: int, number: int = HOME) -> tuple[bytes, list[tuple[str, int, int]]]:
    """The chunk's tiles, and the (kind, x, y) of each creature that starts there.

    Every cell one can walk on can be reached from the chunk's centre without
    leaving the chunk, and each edge has a gate that lines up with the
    neighbour's. The ways from gate to centre are free of harm. So the whole
    world is connected, however far it extends.
    """
    world = nature(seed, number)
    tiles, biome = _terrain(world, cx, cy)
    _connect(world, tiles, biome, cx, cy)
    _place_portal(world, tiles, cx, cy)
    return tiles.tobytes(), _spawns(world, cx, cy, tiles, biome)


# ---- terrain -----------------------------------------------------------------


def _terrain(world: Nature, cx: int, cy: int) -> tuple[np.ndarray, np.ndarray]:
    """Tile codes, and which biome each cell belongs to."""
    x, y, key = cx * CHUNK, cy * CHUNK, world.key
    biome = _biomes(world, cx, cy)
    speckle = _speckle(key, cx, cy)
    tiles = np.zeros((CHUNK, CHUNK), np.uint8)
    for i in np.unique(biome):
        b = world.biomes[i]
        made = np.full((CHUNK, CHUNK), b.ground, np.uint8)
        if b.mix:
            made[_field(key, f"soil {i}", x, y, 8) * 3 + _field(key, f"soil {i}", x, y, 4) < b.mix * 4] = b.rough
        for code, common in b.plants:
            # Plants of a kind stand together: thick in some places, missing in others.
            low = world.materials[code].walk
            groves = _field(key, f"groves {code}", x, y, 8 if low else 16)
            thick = np.minimum(common * groves**3 >> 21, 170 if low else 120)
            made[_noise(key, f"plant {code}", cx, cy) < thick] = code
        made[_solid(key, b, speckle, x, y)] = b.solid
        here = biome == i
        tiles[here] = made[here]

    if world.peaks < 256 or world.sea:
        height = (_field(key, "height", x, y, 32) * 5 + _field(key, "height", x, y, 16) * 2
                  + _field(key, "height", x, y, 8)) >> 3
        tiles[height > world.peaks] = world.cliff
        if world.sea:
            _flood_land(world, tiles, height, world.sea, 5)
    if world.river:
        course = (_field(key, "river", x, y, 32) * 3 + _field(key, "river", x, y, 16)) >> 2
        _flood_land(world, tiles, np.abs(course - 128), world.river, 3)
    return tiles, biome


def _biomes(world: Nature, cx: int, cy: int) -> np.ndarray:
    if len(world.biomes) == 1:
        return np.zeros((CHUNK, CHUNK), np.int64)
    x, y = cx * CHUNK, cy * CHUNK
    return np.argmax([
        _field(world.key, f"biome {i}", x, y, 32) * 6 + _field(world.key, f"edge {i}", x, y, 8) + b.bias * 6
        for i, b in enumerate(world.biomes)
    ], axis=0)


def place_name(seed: int, number: int, x: int, y: int) -> str:
    """What the country around a cell is called."""
    return _place_names(seed, number, x // CHUNK, y // CHUNK)[y % CHUNK][x % CHUNK]


@lru_cache(maxsize=64)
def _place_names(seed: int, number: int, cx: int, cy: int) -> list[list[str]]:
    world = nature(seed, number)
    return [[world.biomes[i].name for i in row] for row in _biomes(world, cx, cy).tolist()]


def _flood_land(world: Nature, tiles: np.ndarray, height: np.ndarray, level: int, bank: int) -> None:
    """Put what lies below the level under water, with a bare bank around it."""
    edge = height < level + bank
    tiles[edge] = world.shore
    tiles[height < level] = world.shallow
    tiles[height < level - max(2, level // 5)] = world.deep


def _solid(key: int, biome: Biome, speckle: np.ndarray, x: int, y: int) -> np.ndarray:
    """Where this biome's rock or masonry is, by its pattern."""
    inner = speckle[_MARGIN:-_MARGIN, _MARGIN:-_MARGIN]
    if biome.pattern == "caves":
        wall = (speckle < biome.density).astype(np.uint8)
        for _ in range(_MARGIN):
            across = wall[:, :-2] + wall[:, 1:-1] + wall[:, 2:]
            wall = ((across[:-2] + across[1:-1] + across[2:]) >= 5).astype(np.uint8)
        return wall != 0
    if biome.pattern == "ridges":
        ridge = (_field(key, "ridges", x, y, 16) * 3 + _field(key, "ridges", x, y, 8)) >> 2
        return np.abs(ridge - 128) < biome.density // 2
    if biome.pattern == "ruins":  # a grid of rooms, partly fallen down, and in places gone altogether
        rows, columns = np.arange(y, y + CHUNK)[:, None], np.arange(x, x + CHUNK)[None, :]
        lines = (rows % 9 == 0) | (columns % 11 == 0)
        return lines & (inner < biome.density) & (_field(key, "fallen", x, y, 16) > 96)
    # Boulders, alone or in small groups.
    return (inner < biome.density) | (_field(key, "boulders", x, y, 4) > 255 - biome.density * 3)


@lru_cache(maxsize=64)
def _noise(key: int, label: str, cx: int, cy: int) -> np.ndarray:
    raw = shake_256(repr((key, label, cx, cy)).encode()).digest(CHUNK * CHUNK)
    return np.frombuffer(raw, np.uint8).reshape(CHUNK, CHUNK)


def _speckle(key: int, cx: int, cy: int) -> np.ndarray:
    """A random number from 0 to 255 for each cell of the chunk and a margin around it."""
    around = np.block([[_noise(key, "speckle", cx + i, cy + j) for i in (-1, 0, 1)] for j in (-1, 0, 1)])
    start = CHUNK - _MARGIN
    return around[start : start + _WIDE, start : start + _WIDE]


def _field(key: int, label: str, x: int, y: int, step: int) -> np.ndarray:
    """Smooth hills from 0 to 255: random heights every `step` cells, blended in between."""
    count, cx, cy = CHUNK // step, x // CHUNK, y // CHUNK
    # Each chunk owns the heights in it. The last row and column belong to the next ones.
    heights = np.empty((count + 1, count + 1), np.int64)
    heights[:count, :count] = _heights(key, label, step, cx, cy)
    heights[:count, count] = _heights(key, label, step, cx + 1, cy)[:, 0]
    heights[count, :count] = _heights(key, label, step, cx, cy + 1)[0]
    heights[count, count] = _heights(key, label, step, cx + 1, cy + 1)[0, 0]
    cell, ease = _blend(step)
    across = heights[:, cell] * (step - ease) + heights[:, cell + 1] * ease
    down = across[cell] * (step - ease)[:, None] + across[cell + 1] * ease[:, None]
    return down // (step * step)


@lru_cache(maxsize=1024)
def _heights(key: int, label: str, step: int, cx: int, cy: int) -> np.ndarray:
    count = CHUNK // step
    raw = shake_256(repr((key, label, step, cx, cy)).encode()).digest(count * count)
    return np.frombuffer(raw, np.uint8).reshape(count, count)


@lru_cache
def _blend(step: int) -> tuple[np.ndarray, np.ndarray]:
    """For each cell of a chunk: which height comes before it, and how much of the next is mixed in."""
    cell, part = np.divmod(np.arange(CHUNK), step)
    # An eased blend looks rounder than a straight one: 3t^2 - 2t^3, in whole numbers.
    return cell, part * part * (3 * step - 2 * part) // (step * step)


# ---- connection --------------------------------------------------------------

# Flooding works on whole chunks at once: a chunk is one large number with a bit
# for each cell, so one step in every direction is a few shifts.


def _bits(mask: np.ndarray) -> int:
    grid = np.zeros((_SIDE, _SIDE), np.uint8)
    grid[1:-1, 1:-1] = mask
    return int.from_bytes(np.packbits(grid, bitorder="little").tobytes(), "little")


def _mask(bits: int) -> np.ndarray:
    raw = np.frombuffer(bits.to_bytes((_SIDE * _SIDE + 7) // 8, "little"), np.uint8)
    return np.unpackbits(raw, count=_SIDE * _SIDE, bitorder="little").reshape(_SIDE, _SIDE)[1:-1, 1:-1] != 0


def _bit(x: int, y: int) -> int:
    return 1 << ((y + 1) * _SIDE + x + 1)


def _flood(open_cells: int, start: int) -> int:
    """All cells reachable from start by orthogonal steps."""
    reached = start
    while True:
        spread = reached | reached << 1 | reached >> 1 | reached << _SIDE | reached >> _SIDE
        spread &= open_cells
        if spread == reached:
            return reached
        reached = spread


def _connect(world: Nature, tiles: np.ndarray, biome: np.ndarray, cx: int, cy: int) -> None:
    """Open a harmless way from each gate to the centre, and close what cannot be reached."""
    grounds = [b.ground for b in world.biomes]
    centre = _bit(_CENTRE, _CENTRE)
    safe = _bits(world.safe[tiles])
    if not safe & centre:
        tiles[_CENTRE, _CENTRE] = grounds[biome[_CENTRE, _CENTRE]]
        safe |= centre
    reached = _flood(safe, centre)
    for gate in _gates(world.key, cx, cy):
        if not reached & _bit(*gate):
            for x, y in _way_in(Rng(derive(world.key, "way", cx, cy, *gate)), *gate):
                if not safe & _bit(x, y):
                    ford = world.shallow and tiles[y, x] == world.deep and world.safe[world.shallow]
                    tiles[y, x] = world.shallow if ford else grounds[biome[y, x]]
                    safe |= _bit(x, y)
            reached = _flood(safe, centre)
    walkable = np.frombuffer(world.walk, np.uint8)[tiles] != 0
    lost = walkable & ~_mask(_flood(_bits(walkable), centre))
    if lost.any():
        tiles[lost] = np.array([b.fill or b.solid for b in world.biomes], np.uint8)[biome[lost]]


def _gates(key: int, cx: int, cy: int) -> list[tuple[int, int]]:
    """One open cell on each edge. Both chunks that share an edge compute the same one."""

    def offset(axis: str, x: int, y: int) -> int:
        return derive(key, "gate", axis, x, y) % CHUNK

    last = CHUNK - 1
    return [
        (0, offset("west", cx, cy)),
        (last, offset("west", cx + 1, cy)),
        (offset("north", cx, cy), 0),
        (offset("north", cx, cy + 1), last),
    ]


def _way_in(rng: Rng, x: int, y: int):
    """The cells from an edge to the centre. It bends now and then, so that it looks less like a road."""
    along_x = x in (0, CHUNK - 1)
    while True:
        yield x, y
        if x == y == _CENTRE:
            return
        if rng.below(3) == 0:
            along_x = not along_x
        if x != _CENTRE and (along_x or y == _CENTRE):
            x += 1 if x < _CENTRE else -1
        else:
            y += 1 if y < _CENTRE else -1


# ---- what is in it -----------------------------------------------------------


def _place_portal(world: Nature, tiles: np.ndarray, cx: int, cy: int) -> None:
    """The gate where travellers arrive, and now and then another portal."""
    if (cx, cy) == (START[0] // CHUNK, START[1] // CHUNK):
        tiles[START[1] % CHUNK, START[0] % CHUNK] = PORTAL
        return
    rng = Rng(derive(world.key, "portal", cx, cy))
    if rng.below(PORTAL_CHANCE) == 0:
        places = np.flatnonzero(world.safe[tiles])
        tiles.flat[places[rng.below(len(places))]] = PORTAL


def _spawns(world: Nature, cx: int, cy: int, tiles: np.ndarray, biome: np.ndarray) -> list[tuple[str, int, int]]:
    rng = Rng(derive(world.key, "spawns", cx, cy))
    codes = tiles.tobytes()
    taken: set[int] = set()
    result = []

    def place(kind: str, column: int, row: int) -> bool:
        i = row * CHUNK + column
        x, y = cx * CHUNK + column, cy * CHUNK + row
        if not world.species[kind].enters[codes[i]] or i in taken:
            return False
        if max(abs(x - START[0]), abs(y - START[1])) > SAFE_START:
            taken.add(i)
            result.append((kind, x, y))
        return True

    for _ in range(rng.below(world.crowding + 1)):
        column, row = rng.below(CHUNK), rng.below(CHUNK)
        dwellers = world.biomes[biome[row, column]].dwellers
        if world.swimmers and codes[row * CHUNK + column] in (world.shallow, world.deep):
            dwellers = tuple((name, 1) for name in world.swimmers)
        roll = rng.below(sum(weight for _, weight in dwellers))
        for kind, weight in dwellers:  # noqa: B007 (kind is used after the loop)
            roll -= weight
            if roll < 0:
                break
        for _ in range(20):  # the first cell may not suit it
            if place(kind, column, row):
                break
            column, row = rng.below(CHUNK), rng.below(CHUNK)
        else:
            continue
        for _ in range(rng.between(*world.species[kind].group) - 1):
            near = column + rng.between(-2, 2), row + rng.between(-2, 2)
            if 0 <= near[0] < CHUNK and 0 <= near[1] < CHUNK:
                place(kind, *near)
    return result
