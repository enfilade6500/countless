"""Chunk generation: a pure function of the run's seed, the world and the chunk's position.

Nothing here depends on which chunks exist already, so the order in which a
player explores can never change the map. Whole numbers only, so that every
machine makes the same terrain.
"""

from functools import lru_cache
from hashlib import shake_256

import numpy as np

from .kinds import pick
from .rng import Rng, derive
from .rules import CHUNK, PORTAL_CHANCE, SAFE_START, START
from .state import PORTAL
from .worlds import HOME, Biome, Nature, nature

_CENTRE = CHUNK // 2
_MARGIN = 2  # cells of the neighbours that smoothing reads
_SIDE = CHUNK + 2  # a chunk with a blocked cell all round, for flooding
_WIDE = CHUNK + 2 * _MARGIN
_ROOM = 16  # a piece of land with this many cells is worth a way to it
_SPECK = 8  # an islet with fewer cells than this is none
_CLEARING = 40**2  # how far from the gate the land is shaped for it, squared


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
    tiles = np.zeros((CHUNK, CHUNK), np.uint8)
    here = [i for i in range(len(world.biomes)) if (biome == i).any()]
    soils = _fields(key, [f"soil {i}" for i in here], x, y, 8) * 3 + _fields(key, [f"soil {i}" for i in here], x, y, 4)
    # Plants of a kind stand together: thick in some places, missing in others. Trees in larger groves.
    plants = sorted({code for i in here for code, _ in world.biomes[i].plants})
    stands = {}
    for size, codes in ((8, [code for code in plants if world.materials[code].walk]),
                        (16, [code for code in plants if not world.materials[code].walk])):
        stands |= zip(codes, _fields(key, [f"groves {code}" for code in codes], x, y, size), strict=True)
    for i, soil in zip(here, soils, strict=True):
        b = world.biomes[i]
        made = np.full((CHUNK, CHUNK), b.ground, np.uint8)
        if b.mix:
            made[soil < b.mix * 4] = b.rough
        for code, common in b.plants:
            low, groves = world.materials[code].walk, stands[code]
            thick = np.minimum(common * (groves * groves * groves >> 8) >> 13, 170 if low else 120)
            made[_noise(key, f"plant {code}", cx, cy) < thick] = code
        made[_solid(key, b, cx, cy)] = b.solid
        inside = biome == i
        tiles[inside] = made[inside]

    # What lies low is under water: how deep each cell is, below 0 for land.
    waters = []
    if world.peaks < 256 or world.sea:
        height = _height(key, x, y) + _by_the_gate(cx, cy, _lift(key, world.sea, world.peaks))
        tiles[height > world.peaks] = world.cliff
        if world.sea:
            waters.append((world.sea - height, world.sea // 5, 7))
    if world.river:
        course = _course(key, x, y) + _by_the_gate(cx, cy, _bend(key, world.river))
        waters.append((world.river - np.abs(course), 3, 5))
    # All banks first, so that a river's do not run on through a lake.
    for code, reaches in ((world.shore, lambda depth, wade, bank: depth > -bank),
                          (world.shallow, lambda depth, wade, bank: depth > 0),
                          (world.deep, lambda depth, wade, bank: depth > wade)):
        for water in waters:
            tiles[reaches(*water)] = code
    if waters:
        _wash_away_specks(world, tiles)
    return tiles, biome


def _height(key: int, x: int, y: int) -> np.ndarray:
    return (_field(key, "height", x, y, 32) * 5 + _field(key, "height", x, y, 16) * 2
            + _field(key, "height", x, y, 8)) >> 3


def _course(key: int, x: int, y: int) -> np.ndarray:
    """A river runs where this is near 0."""
    return ((_field(key, "river", x, y, 32) * 3 + _field(key, "river", x, y, 16)) >> 2) - 128


# Nobody should arrive in the middle of a lake or inside a mountain. So the land
# rises or sinks a little towards the gate, just enough to leave it on open ground.


@lru_cache(maxsize=256)
def _lift(key: int, sea: int, peaks: int) -> int:
    here = int(_height(key, 0, 0)[START[1], START[0]])
    return max(sea + 22, min(peaks - 22, here)) - here


@lru_cache(maxsize=256)
def _bend(key: int, river: int) -> int:
    here, bank = int(_course(key, 0, 0)[START[1], START[0]]), river + 14
    return 0 if abs(here) >= bank else bank - here if here >= 0 else -bank - here


def _by_the_gate(cx: int, cy: int, much: int) -> np.ndarray | int:
    """That much at the gate, fading to nothing some way off."""
    if not much or max(abs(cx), abs(cy)) > 2:
        return 0
    across = (np.arange(CHUNK) + cx * CHUNK - START[0]) ** 2
    down = (np.arange(CHUNK) + cy * CHUNK - START[1]) ** 2
    near = np.maximum(_CLEARING - across - down[:, None], 0)
    return near * near * much // _CLEARING**2


def _biomes(world: Nature, cx: int, cy: int) -> np.ndarray:
    """Which biome each cell belongs to."""
    if len(world.biomes) == 1:
        return np.zeros((CHUNK, CHUNK), np.intp)
    x, y = cx * CHUNK, cy * CHUNK
    wide, bends, edges = (
        _fields(world.key, [f"{label} {i}" for i in range(len(world.biomes))], x, y, step)
        for label, step in (("biome", 32), ("bend", 16), ("edge", 8))
    )
    bias = np.array([b.bias for b in world.biomes], np.int32)[:, None, None]
    return np.argmax(wide * 4 + bends * 2 + edges + bias * 6, axis=0)


def place_name(seed: int, number: int, x: int, y: int) -> str:
    """What the country around a cell is called."""
    return _biome_at(seed, number, x, y).name


def bare_ground(seed: int, number: int, x: int, y: int) -> int:
    """The tile code of the soil there, under whatever grew or stood on it."""
    return _biome_at(seed, number, x, y).ground


def _biome_at(seed: int, number: int, x: int, y: int) -> Biome:
    return nature(seed, number).biomes[_biome_rows(seed, number, x // CHUNK, y // CHUNK)[y % CHUNK][x % CHUNK]]


@lru_cache(maxsize=64)
def _biome_rows(seed: int, number: int, cx: int, cy: int) -> list[list[int]]:
    return _biomes(nature(seed, number), cx, cy).tolist()


def _wash_away_specks(world: Nature, tiles: np.ndarray) -> None:
    """Take away islets of a few cells. Those on the chunk's edge stay, as they may be part of more."""
    wet = (tiles == world.shallow) | (tiles == world.deep)
    if not wet.any():
        return
    dry, specks = _bits(~wet), 0
    while dry:
        islet = _flood(dry, dry & -dry)
        dry &= ~islet
        if islet.bit_count() < _SPECK and not islet & _RIM:
            specks |= islet
    if specks:
        tiles[_mask(specks)] = world.shallow


def _solid(key: int, biome: Biome, cx: int, cy: int) -> np.ndarray:
    """Where this biome's rock or masonry is, by its pattern."""
    x, y = cx * CHUNK, cy * CHUNK
    if biome.pattern == "caves":
        wall = (_speckle(key, cx, cy) < biome.density).astype(np.uint8)
        for _ in range(_MARGIN):
            across = wall[:, :-2] + wall[:, 1:-1] + wall[:, 2:]
            wall = ((across[:-2] + across[1:-1] + across[2:]) >= 5).astype(np.uint8)
        return wall != 0
    if biome.pattern == "ridges":
        ridge = (_field(key, "ridges", x, y, 16) * 3 + _field(key, "ridges", x, y, 8)) >> 2
        return np.abs(ridge - 128) < biome.density // 2
    inner = _noise(key, "speckle", cx, cy)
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
    around = np.concatenate([
        np.concatenate([_noise(key, "speckle", cx + i, cy + j) for i in (-1, 0, 1)], axis=1) for j in (-1, 0, 1)
    ])
    start = CHUNK - _MARGIN
    return around[start : start + _WIDE, start : start + _WIDE]


def _field(key: int, label: str, x: int, y: int, step: int) -> np.ndarray:
    """Smooth hills from 0 to 255: random heights every `step` cells, blended in between."""
    return _fields(key, [label], x, y, step)[0]


def _fields(key: int, labels: list[str], x: int, y: int, step: int) -> np.ndarray:
    """One for each label. Together they take much less time than one by one."""
    count, cx, cy, labels = CHUNK // step, x // CHUNK, y // CHUNK, tuple(labels)
    # Each chunk owns the heights in it. The last row and column belong to the next ones.
    heights = np.empty((len(labels), count + 1, count + 1), np.int32)
    heights[:, :count, :count] = _heights(key, labels, step, cx, cy)
    heights[:, :count, count] = _heights(key, labels, step, cx + 1, cy)[:, :, 0]
    heights[:, count, :count] = _heights(key, labels, step, cx, cy + 1)[:, 0]
    heights[:, count, count] = _heights(key, labels, step, cx + 1, cy + 1)[:, 0, 0]
    # First between the heights to left and right, then between those above and below.
    ease = _ease(step)
    rest = step - ease
    lines = (heights[:, :, :-1, None] * rest + heights[:, :, 1:, None] * ease).reshape(-1, count + 1, CHUNK)
    made = lines[:, :-1, None] * rest[:, None] + lines[:, 1:, None] * ease[:, None]
    return (made >> 2 * (step.bit_length() - 1)).reshape(-1, CHUNK, CHUNK)


@lru_cache(maxsize=4096)
def _heights(key: int, labels: tuple[str, ...], step: int, cx: int, cy: int) -> np.ndarray:
    count = CHUNK // step
    raw = b"".join(shake_256(repr((key, label, step, cx, cy)).encode()).digest(count * count) for label in labels)
    return np.frombuffer(raw, np.uint8).reshape(len(labels), count, count)


@lru_cache
def _ease(step: int) -> np.ndarray:
    """How much of the next height goes into each cell: 3t^2 - 2t^3, which looks rounder than a straight blend."""
    part = np.arange(step, dtype=np.int32)
    return part * part * (3 * step - 2 * part) // (step * step)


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


_RIM = _bits(np.pad(np.zeros((CHUNK - 2, CHUNK - 2), np.uint8), 1, constant_values=1))  # the outermost cells


def _connect(world: Nature, tiles: np.ndarray, biome: np.ndarray, cx: int, cy: int) -> None:
    """Open a harmless way from each gate to the centre, and close what cannot be reached."""
    centre = _bit(_CENTRE, _CENTRE)
    safe = _bits(world.safe[tiles])
    reached = opened = 0
    at_home = world.number == HOME  # its caves are left as they always were
    formed = tiles.copy()

    def clear(x: int, y: int) -> None:
        nonlocal safe, opened
        if not safe & _bit(x, y):
            if world.shallow and tiles[y, x] in (world.shallow, world.deep):
                # A ford, or a spit of land where the shallows do harm.
                tiles[y, x] = world.shallow if world.safe[world.shallow] else world.shore
            else:
                tiles[y, x] = world.biomes[biome[y, x]].ground
            safe |= _bit(x, y)
            opened |= _bit(x, y)

    def open_way(column: int, row: int) -> None:
        way = _way_in if at_home else _wander_in
        for x, y in way(Rng(derive(world.key, "way", cx, cy, column, row)), column, row):
            if reached & _bit(x, y) and not at_home:
                return  # from here on there is a way already
            clear(x, y)

    clear(_CENTRE, _CENTRE)
    reached = _flood(safe, centre)
    for gate in _gates(world.key, cx, cy):
        if not reached & _bit(*gate):
            open_way(*gate)
            reached = _flood(safe, centre)

    walkable = _bits(np.frombuffer(world.walk, np.uint8)[tiles])
    lost = walkable & ~_flood(walkable, centre)
    if lost and not at_home:
        lost = _open_pockets(world, tiles, lost, open_way)
    if opened and not at_home:
        lost &= ~_widen(world, tiles, formed, biome, opened, cx, cy)
    if lost:
        cut_off = _mask(lost)
        if world.shallow:  # a pool stays a pool, but too deep to stand in
            pools = cut_off & (tiles == world.shallow)
            tiles[pools] = world.deep
            cut_off &= ~pools
        tiles[cut_off] = np.array([b.fill or b.solid for b in world.biomes], np.uint8)[biome[cut_off]]


def _open_pockets(world: Nature, tiles: np.ndarray, lost: int, open_way) -> int:
    """Open a way to each larger piece of dry land, such as the far bank of a river. Returns what is still lost."""
    centre, small = _bit(_CENTRE, _CENTRE), 0
    dry = _bits((world.safe[tiles] != 0) & (tiles != world.shallow))
    while lost:
        pocket = _flood(lost, lost & -lost)
        lost &= ~pocket
        if (pocket & dry).bit_count() < _ROOM:
            small |= pocket
            continue
        rows, columns = np.nonzero(_mask(pocket & dry))
        nearest = int(np.argmin(np.abs(rows - _CENTRE) + np.abs(columns - _CENTRE)))
        open_way(int(columns[nearest]), int(rows[nearest]))
        walkable = _bits(np.frombuffer(world.walk, np.uint8)[tiles])
        lost = walkable & ~_flood(walkable, centre)
        small &= lost
        lost &= ~small
    return small


def _widen(world: Nature, tiles: np.ndarray, formed: np.ndarray, biome: np.ndarray, opened: int,
           cx: int, cy: int) -> int:
    """Make shoals, spits and clefts of the ways, so that they do not look like roads. Returns what it opened."""
    chance = _noise(world.key, "shoal", cx, cy)
    water = (formed == world.shallow) | (formed == world.deep) if world.shallow else np.zeros_like(biome, bool)
    rocks = {world.cliff} | {b.solid for b in world.biomes if b.pattern != "ruins"}
    rock = np.isin(formed, sorted(rocks)) & ~water
    blocked = ~_bits(world.safe[tiles])
    added = 0
    # Shoals are broad. Spits through what harms are narrow, or they would fill the lake.
    broad = bool(world.shallow) and world.safe[world.shallow] != 0
    for ground, chances in ((water, (170, 120, 70) if broad else (80,)), (rock, (90,))):
        spread = opened & _bits(ground)
        for likely in chances:
            around = spread << 1 | spread >> 1 | spread << _SIDE | spread >> _SIDE
            fresh = around & _bits(ground & (chance < likely)) & blocked & ~spread
            spread |= fresh
            added |= fresh
    wider = _mask(added)
    grounds = np.array([b.ground for b in world.biomes], np.uint8)[biome]
    if world.shallow:
        grounds[water] = world.shallow if broad else world.shore
    tiles[wider] = grounds[wider]
    return added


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


def _wander_in(rng: Rng, x: int, y: int):
    """The same, but straying to all sides, as water and weather would have it."""
    dx, dy = 0, 0
    for step in range(400):
        yield x, y
        if x == y == _CENTRE:
            return
        if rng.below(3) == 0 or not (dx or dy) or step > 200:  # otherwise it goes on as before
            left, up = _CENTRE - x, _CENTRE - y
            stray = step <= 200 and rng.below(5) < 2
            if stray:
                dx, dy = pick(rng, ((1, 0), (-1, 0), (0, 1), (0, -1)))
            elif rng.below(abs(left) + abs(up)) < abs(left):
                dx, dy = (1 if left > 0 else -1), 0
            else:
                dx, dy = 0, (1 if up > 0 else -1)
        if not (0 < x + dx < CHUNK - 1 and 0 < y + dy < CHUNK - 1):
            # Not along the edge, where the next chunk could not follow. Turn to the middle.
            dx, dy = (1 if x < _CENTRE else -1, 0) if x != _CENTRE else (0, 1 if y < _CENTRE else -1)
        x, y = x + dx, y + dy


# ---- what is in it -----------------------------------------------------------


def _place_portal(world: Nature, tiles: np.ndarray, cx: int, cy: int) -> None:
    """The gate where travellers arrive, and now and then another portal."""
    if (cx, cy) == (START[0] // CHUNK, START[1] // CHUNK):
        tiles[START[1] % CHUNK, START[0] % CHUNK] = PORTAL
        return
    rng = Rng(derive(world.key, "portal", cx, cy))
    if rng.below(PORTAL_CHANCE) == 0:
        safe = world.safe[tiles] != 0
        dry = safe & (tiles != world.shallow)
        places = np.flatnonzero(dry if dry.any() else safe)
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
