"""The land as it is seen: one picture made of grounds, water, rock and what grows there.

It is drawn by the `form` of each material, in its own colours. No cell has an
edge of its own: borders between grounds, shores and the outlines of rock wander
a little, always the same way in the same place.

The map is painted in blocks of cells that keep to their place in the world,
and a block is painted again only where the player has learned more. Small cells
are painted more simply, by `far.py`.
What is out of sight is dimmed afterwards, so that looking around costs little.
Everything is made from the player's view, and unknown cells stay dark.
"""

from collections import OrderedDict
from functools import lru_cache

import numpy as np
import pygame as pg

from . import far, plants, textures
from .land import EARTH, HIDDEN, NOTHING, REMEMBERED, SEEN, UNKNOWN, WET, Land, beside, scatter
from .plants import HIGH, SHAPES, STANDING, WIDE
from .textures import APRON, PERIOD

BACKGROUND = (13, 14, 17)
FADED = (116, 121, 133)  # out of 255; what is remembered is grey, times this

BLOCK, FAR_BLOCK = PERIOD, 2 * PERIOD  # cells along a painted block, and where cells are small
FAR = 15  # cells of up to this size are painted as from afar
REACH = APRON + 2  # cells around a part that are read to paint it
TOUCHED = 2  # cells around a change that may look different after it
MARGIN = FAR_BLOCK + 2 * REACH  # cells the view must hold on every side of the window, for blocks at its edge
SPARE = 14  # to start on another part costs as much as painting about this many cells
KEPT = 40_000_000  # pixels of painted blocks to keep


# ---- painting ----------------------------------------------------------------


def _paint(land: Land, column: int, row: int, wide: int, high: int, size: int) -> pg.Surface:
    """Paint a part of the land. The column and row count from the view's corner; the part lies within one block."""
    surface = pg.Surface((wide * size, high * size))
    surface.blit((far.paint if size <= FAR else _near)(land, column, row, wide, high, size), (0, 0))
    _stand(surface, land, column, row, wide, high, size)
    return surface


def _near(land: Land, column: int, row: int, wide: int, high: int, size: int) -> pg.Surface:
    """The ground and rock of a part of the land, in full detail."""
    x, y = land.left + column, land.top + row  # in the world
    # A little more is worked out on every side, because rock throws shadows and shows its front.
    edge = size // 2 + 1
    height, width = high * size + 2 * edge, wide * size + 2 * edge
    y0, x0 = (y % BLOCK + APRON) * size - edge, (x % BLOCK + APRON) * size - edge
    view = slice(y0, y0 + height), slice(x0, x0 + width)
    # Cells of this part and those around it. Blending reads one more at the rim.
    around = slice(row - REACH, row + high + REACH), slice(column - REACH, column + wide + REACH)
    ground, rock, unknown = land.ground[around], land.rock[around], land.state[around] == UNKNOWN

    *noise, grain = (field[view] for field in _borders(size))
    down, across = _weights(high, size, True), _weights(wide, size, True).T
    ease_down, ease_across = _weights(high, size, False), _weights(wide, size, False).T
    cy = (np.arange(height) + REACH * size - edge) // size
    cx = (np.arange(width) + REACH * size - edge) // size

    def share(cells: np.ndarray) -> np.ndarray:
        """How much of each pixel is theirs: all at their middles, half at a straight edge, rounded at corners."""
        return down @ cells.astype(np.float32) @ across

    def surface_of(code: int) -> np.ndarray:
        name, form, colour, _, _ = land.looks[code % EARTH]
        if code >= EARTH:
            name, form, colour = "earth", "ground", plants.undergrowth(colour)
        return textures.texture(name, form, colour, size)[view]

    # -- ground and water. Where two meet, the one that is nearer or favoured by the noise shows.
    codes = [code for code in np.unique(ground).tolist() if code != NOTHING]
    out = surface_of(codes[0]).copy() if codes else np.full((height, width, 3), BACKGROUND, np.uint8)
    most, water = None, None
    for code in codes:
        _, form, *_ = land.looks[code % EARTH]
        liquid = form in WET and code < EARTH
        if len(codes) == 1 and not liquid:
            break
        mine = share(ground == code)
        if liquid and "lava" not in land.looks[code][0]:
            water = mine if water is None else water + mine
        weight = mine + noise[code % 4]
        if not liquid:
            weight += grain
        if most is None:
            most = weight
            continue
        over = (weight - most) * (2.5 if liquid else 6) + 0.5
        over[mine < 0.12] = 0  # far from any of it; nothing to blend
        surface = surface_of(code)
        np.copyto(out, surface, where=(over >= 1)[..., None])
        between = np.nonzero((over > 0) & (over < 1))
        part = over[between][:, None]
        out[between] = out[between] * (1 - part) + surface[between] * part
        most = np.maximum(most, weight)

    # Large soft patches, lighter and darker, which never repeat.
    shade = _broad(x, y, wide, high, size)
    if water is not None:
        shade += _shore(water + 0.5 * noise[0], size)

    # -- rock
    if (rock != NOTHING).any():
        here = [code for code in np.unique(rock).tolist() if code != NOTHING]
        fitted = [code for code in here if land.looks[code][1] == "masonry"]
        built = np.isin(rock, fitted)
        # A smooth outline around the cells of rock, roughened a little. Built walls keep to their cells.
        natural = (rock != NOTHING) & ~built
        solid, under = np.zeros((height, width), bool), out.copy()
        if natural.any():
            mass = share(natural) + noise[2] - 0.49
            solid = mass > 0
            most = None
            for code in here:
                if code not in fitted:
                    weight = share(rock == code) + noise[code % 4]
                    mine = solid if most is None else solid & (weight > most)
                    most = weight if most is None else np.maximum(most, weight)
                    surface = surface_of(code)
                    np.copyto(out, surface, where=mine[..., None])
                    rim = np.nonzero((abs(mass) < 0.6 / size) & (weight >= most))
                    part = (mass[rim] * size / 1.2 + 0.5)[:, None]
                    out[rim] = under[rim] * (1 - part) + surface[rim] * part
        for code in fitted:
            mine = (rock == code)[cy[:, None], cx]
            np.copyto(out, surface_of(code), where=mine[..., None])
            solid |= mine
        # Rock is darker and calmer the deeper it lies within the mass.
        shade = np.where(solid, shade * 0.6 + ease_down @ _depth(rock) @ ease_across, shade)
        # Everything beside a cell that is not known counts as more of the same.
        blocked = solid | unknown[cy[:, None], cx]
        # Light comes from the north-west: a lit brow, a dark front, and a shadow on the ground beyond.
        front, lip = max(2, round(size * 0.36)), max(1, size // 16)
        for step in range(4, 0, -1):
            face = solid & ~_moved(blocked, 0, -round(front * step / 4))
            shade[face] = -0.62 + 0.09 * step
        brow = solid & ~_moved(blocked, 0, -front - lip) & _moved(blocked, 0, -front + 1)
        shade[brow] = 0.16
        plain = solid & (shade > -0.3)
        shade[plain & ~(_moved(blocked, lip, lip) & _moved(blocked, lip, 0))] += 0.13
        shade[plain & ~_moved(blocked, -2 * lip, 0)] -= 0.2
        for away, dim in ((0.1, 0.17), (0.2, 0.13), (0.32, 0.1)):
            shade[_moved(solid, round(away * size * 0.7), round(away * size)) & ~solid] -= dim

    inner = slice(edge, -edge), slice(edge, -edge)
    out = np.clip(out[inner] * (1 + shade[inner])[..., None], 0, 255).astype(np.uint8)
    return pg.image.frombuffer(out.tobytes(), (wide * size, high * size), "RGB")


@lru_cache(maxsize=8)
def _borders(size: int) -> tuple[np.ndarray, ...]:
    """What makes borders wander, laid out like a texture, and a fine grain for those between dry grounds.

    They may wander at the edges of cells, but the middle of a cell always shows what is there.
    """
    *fields, grain = textures.bends(size)
    at = (np.arange(len(grain), dtype=np.float32) + 0.5) / size % 1
    off_middle = (2 * at - 1) ** 2
    beside = np.maximum(off_middle[:, None], off_middle) * 0.2 + 0.1
    return *(field * beside for field in fields), 0.04 * grain


def _moved(mask: np.ndarray, right: int, down: int) -> np.ndarray:
    """The mask shifted by pixels. What comes in at the rim is wrong, but the rim is cut off."""
    return np.roll(mask, (down, right), (0, 1))


@lru_cache(maxsize=256)
def _weights(count: int, size: int, crisp: bool) -> np.ndarray:
    """How much each cell counts for each pixel along a part `count` cells long.

    Values are blended from the middle of one cell to the middle of the next.
    `crisp` is for outlines: straight blends, with a third of the weight spread
    wider, which rounds corners. Otherwise the blends are eased.
    """
    edge = size // 2 + 1
    cells = count + 2 * REACH
    blend = _blend((np.arange(count * size + 2 * edge) + 0.5 - edge) / size + REACH, cells, not crisp)
    if not crisp:
        return blend
    wider = np.eye(cells, dtype=np.float32) * 0.8
    wider += 0.1 * (np.eye(cells, k=1, dtype=np.float32) + np.eye(cells, k=-1, dtype=np.float32))
    return blend @ wider


def _blend(at: np.ndarray, cells: int, eased: bool) -> np.ndarray:
    at = at - 0.5
    cell = np.clip(np.floor(at).astype(np.intp), 0, cells - 2)
    part = np.clip(at - cell, 0, 1)
    if eased:
        part = part * part * (3 - 2 * part)
    weights = np.zeros((len(at), cells), np.float32)
    along = np.arange(len(at))
    weights[along, cell], weights[along, cell + 1] = 1 - part, part
    return weights


@lru_cache(maxsize=512)
def _broad_weights(start: int, count: int, size: int, step: int) -> tuple[np.ndarray, int]:
    """The same for values that lie `step` cells apart in the world, and the place of the first of them."""
    edge = size // 2 + 1
    first = (start - 1) // step - 1
    points = (start + count + 1) // step + 3 - first
    at = (start + (np.arange(count * size + 2 * edge) + 0.5 - edge) / size) / step - first
    return _blend(at, points, True), first


def _broad(x: int, y: int, wide: int, high: int, size: int) -> np.ndarray:
    """Light and dark over several cells, by place in the world."""
    total = 0
    for step, strong in ((7, 0.09), (3, 0.06)):
        # Counted from a round number nearby, so that the same weights serve again and again.
        around = 64 * step * BLOCK
        down, y0 = _broad_weights(y % around, high, size, step)
        across, x0 = _broad_weights(x % around, wide, size, step)
        nx, ny = np.meshgrid(np.arange(x0, x0 + across.shape[1]) + x // around * (around // step),
                             np.arange(y0, y0 + down.shape[1]) + y // around * (around // step))
        points = (scatter(nx, ny, step) / 32768 - 1).astype(np.float32)
        total = total + strong * (down @ points @ across.T)
    return total


def _shore(much: np.ndarray, size: int) -> np.ndarray:
    """Water is lighter where it is shallow and near land; the bank beside it is wet and dark."""
    wet = much > 0.5
    lip = max(1, round(size * 0.06))
    line = wet & ~(_moved(wet, 0, lip) & _moved(wet, lip, 0) & _moved(wet, -lip, 0) & _moved(wet, 0, -lip))
    bank = wet & ~_moved(wet, 0, 3 * lip)  # the bank to the north throws a shadow
    shade = np.where(wet, 0.36 * np.clip(1.05 - much, 0, 0.5), -0.34 * np.clip(much - 0.1, 0, 0.5))
    shade[line] += 0.12
    shade[bank] -= 0.24
    return shade.astype(np.float32)


def _depth(rock: np.ndarray) -> np.ndarray:
    """How much darker each cell of rock is for lying among others."""
    wide = np.pad((rock != NOTHING).astype(np.float32), 1, mode="edge")
    near = wide[:-2] + wide[1:-1] + wide[2:]
    near = near[:, :-2] + near[:, 1:-1] + near[:, 2:]
    return -0.34 * np.clip((near / 9 - 0.6) / 0.4, 0, 1)


def _stand(surface: pg.Surface, land: Land, column: int, row: int, wide: int, high: int, size: int) -> None:
    """What stands on the ground, from the back to the front. Crowns reach into the cells around."""
    rows = slice(row - 1, row + high + 2)
    codes = land.standing[rows, column - 1 : column + wide + 1]
    ys, xs = np.nonzero(codes != NOTHING)
    if not len(ys):
        return
    wx, wy = xs + land.left + column - 1, ys + land.top + row - 1
    shape = scatter(wx, wy, 1) % (2 * SHAPES)
    jx, jy = (scatter(wx, wy, salt) / 65536 - 0.5 for salt in (2, 3))  # nothing grows in rows
    todo = []
    for code, cx, cy, kind, dx, dy in zip(codes[ys, xs].tolist(), (xs - 1).tolist(), (ys - 1).tolist(), shape.tolist(),
                                          jx.tolist(), jy.tolist(), strict=True):
        key = land.looks[code]
        loose = 0.0 if key[1] == "portal" else 0.36 if key[1] in plants.TREES else 0.5
        foot = 0.5 if key[1] == "portal" else 0.34 if key[1] in plants.LOW else 0.22
        grown = round(size * plants.GROWN.get(key[1], 1))
        x = (cx + 0.5 + dx * loose) * size - WIDE / 2 * grown
        y = (cy + 1 - foot + dy * loose) * size - (HIGH - plants.FOOT) * grown
        todo.append((cy + dy * loose, (plants.picture(key, kind, grown), (round(x), round(y)))))
    todo.sort(key=lambda item: item[0])
    surface.blits([item for _, item in todo], doreturn=False)


# ---- blocks ------------------------------------------------------------------


class _Block:
    """A painted block: its picture, the land it was painted from, and which cells must be painted before they show."""

    def __init__(self, side: int, size: int):
        self.picture = pg.Surface((side * size, side * size))
        self.picture.fill(BACKGROUND)
        self.land: np.ndarray | None = None
        self.stale = np.ones((side, side), bool)


class _Blocks:
    """The blocks used last are kept longest."""

    def __init__(self):
        self.kept: OrderedDict[tuple, _Block] = OrderedDict()

    def get(self, land: Land, world: int, column: int, row: int, size: int, side: int) -> pg.Surface | None:
        """The block of `side` cells whose corner is there, painted where it shows and is out of date."""
        shown = land.shown[row : row + side, column : column + side]
        if not shown.any():
            return None
        key = world, land.left + column, land.top + row, size
        block = self.kept.get(key)
        if block is None:
            block = self.kept[key] = _Block(side, size)
        self.kept.move_to_end(key)
        now = land.whole[:, row - REACH : row + side + REACH, column - REACH : column + side + REACH]
        if block.land is not None:
            changed = (block.land != now).any(0)
            if changed.any():
                block.stale |= beside(changed, TOUCHED)[REACH:-REACH, REACH:-REACH]
                block.land = now.copy()
        else:
            block.land = now.copy()
        for x, y, wide, high in _parts(block.stale & shown):
            block.picture.blit(_paint(land, column + x, row + y, wide, high, size), (x * size, y * size))
            block.stale[y : y + high, x : x + wide] = False
        while len(self.kept) > max(8, KEPT // (side * size) ** 2):
            self.kept.popitem(last=False)
        return block.picture


def _parts(marked: np.ndarray, x: int = 0, y: int = 0) -> list[tuple[int, int, int, int]]:
    """Rectangles that cover the marked cells. Fewer and larger ones, unless much would be painted for nothing."""
    ys, xs = np.nonzero(marked)
    if not len(ys):
        return []
    left, right, top, bottom = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    wide, high = right - left, bottom - top
    if wide * high - len(ys) > SPARE:
        inner = marked[top:bottom, left:right]
        if wide >= high:
            half = wide // 2
            parts = _parts(inner[:, :half], 0, 0) + _parts(inner[:, half:], half, 0)
        else:
            half = high // 2
            parts = _parts(inner[:half], 0, 0) + _parts(inner[half:], 0, half)
        if sum(w * h for _, _, w, h in parts) + SPARE * (len(parts) - 1) < wide * high:
            return [(x + left + px, y + top + py, w, h) for px, py, w, h in parts]
    return [(x + left, y + top, wide, high)]


_blocks = _Blocks()
_last: dict = {}  # the land in the last picture, and the picture


def draw(target: pg.Surface, known: dict, materials: dict, size: int, area: pg.Rect, origin: tuple[int, int]) -> None:
    """Paint the map into `area`. `origin` is where the corner of the view's first cell comes to lie.

    `known` is a view's map, as `observe` or `full_view` gives it. Cells within
    MARGIN of its edge are only read, so the area must stay clear of them.
    """
    area = area.clip(target.get_rect())  # a very small window shows only a part of it
    land = Land(known, materials)
    world = tuple(sorted(land.looks.items()))
    world = textures.seed_of([look for code, look in world if code > 2] or world)
    # Pointing at things repaints the window with the same land in it.
    same = world, size, tuple(area), origin, land.left, land.top, land.state.tobytes(), land.whole.tobytes()
    if _last.get("same") == same:
        target.blit(_last["picture"], area)
        return
    ox, oy = origin
    first_x, first_y = (area.left - ox) // size, (area.top - oy) // size
    last_x, last_y = (area.right - ox - 1) // size, (area.bottom - oy - 1) // size
    target.fill(BACKGROUND, area)
    clip = target.get_clip()
    target.set_clip(area.clip(clip) if clip.size else area)
    side = FAR_BLOCK if size <= FAR else BLOCK
    column = first_x - (land.left + first_x) % side
    while column <= last_x:
        row = first_y - (land.top + first_y) % side
        while row <= last_y:
            block = _blocks.get(land, world, column, row, size, side)
            if block:
                target.blit(block, (ox + column * size, oy + row * size))
            row += side
        column += side
    window = slice(first_y - 1, last_y + 2), slice(first_x - 1, last_x + 2)
    _veil(target, land.state[window], size, area, (ox + (first_x - 1) * size, oy + (first_y - 1) * size))
    for y, x in np.argwhere(land.state[window] == HIDDEN).tolist():
        target.blit(_hatch(size), (ox + (first_x - 1 + x) * size, oy + (first_y - 1 + y) * size))
    target.set_clip(clip)
    _last["same"], _last["picture"] = same, target.subsurface(area).copy()


def _veil(target: pg.Surface, state: np.ndarray, size: int, area: pg.Rect, origin: tuple[int, int]) -> None:
    """Dim what is remembered and hide what is unknown, with soft edges."""
    ys, xs = np.nonzero((state == REMEMBERED) | (state == HIDDEN))
    if len(ys):
        # What memory keeps: the shapes, darker, with little colour. Only the part of the map that has any is worked on.
        x0, x1 = max(0, xs.min() - 1), min(state.shape[1], xs.max() + 2)
        y0, y1 = max(0, ys.min() - 1), min(state.shape[0], ys.max() + 2)
        box = pg.Rect(origin[0] + int(x0) * size, origin[1] + int(y0) * size, int(x1 - x0) * size, int(y1 - y0) * size)
        part = box.clip(area)
        # From a copy: grayscale() of a part of a wider surface comes out skewed (pygame-ce 2.5).
        grey = pg.transform.grayscale(target.subsurface(part).copy())
        memory = _scratch(area.size)
        here = pg.Rect((0, 0), part.size)
        memory.set_clip(here)
        memory.blit(grey, (0, 0))
        memory.blit(_soft(state[y0:y1, x0:x1] != SEEN, size, FADED, 0.66), (box.x - part.x, box.y - part.y),
                    special_flags=pg.BLEND_RGBA_MULT)
        memory.set_clip(None)
        target.blit(memory, part, here)
    if (state == UNKNOWN).any():
        target.blit(_soft(state == UNKNOWN, size, BACKGROUND, 1, 1.5), (origin[0], origin[1]))


@lru_cache(maxsize=2)
def _scratch(size: tuple[int, int]) -> pg.Surface:
    """A sheet to work on. Making a new one for every picture would cost more than the work."""
    return pg.Surface(size, pg.SRCALPHA)


def _soft(mask: np.ndarray, size: int, colour: tuple, strong: float, sharp: float = 1.0) -> pg.Surface:
    """The marked cells as a sheet of one colour with soft edges: a small one worked out, then made larger."""
    fine = min(6 if mask.size < 6000 else 3, size)
    field = mask.astype(np.float32)
    ix, fx = _between(mask.shape[1], fine)
    iy, fy = _between(mask.shape[0], fine)
    row = field[:, ix] * (1 - fx) + field[:, ix + 1] * fx
    much = row[iy] * (1 - fy[:, None]) + row[iy + 1] * fy[:, None]
    small = pg.Surface((much.shape[1], much.shape[0]), pg.SRCALPHA)
    small.fill(colour)
    alpha = pg.surfarray.pixels_alpha(small)
    alpha[:] = (np.clip((much - 0.5) * sharp + 0.5, 0, 1) * 255 * strong).astype(np.uint8).T
    del alpha
    return pg.transform.smoothscale(small, (mask.shape[1] * size, mask.shape[0] * size))


@lru_cache(maxsize=16)
def _between(count: int, size: int) -> tuple[np.ndarray, np.ndarray]:
    """For each pixel along `count` cells: the cell whose middle comes before it, and how far on it is."""
    at = (np.arange(count * size, dtype=np.float32) + 0.5) / size - 0.5
    cell = np.clip(np.floor(at).astype(np.intp), 0, count - 2)
    return cell, np.clip(at - cell, 0, 1)


@lru_cache(maxsize=16)
def _hatch(size: int) -> pg.Surface:
    """Thin stripes over what the player cannot know, which tell it from memory without colour."""
    image = pg.Surface((size, size), pg.SRCALPHA)
    for start in range(-size, size, max(4, size // 3)):
        pg.draw.line(image, (170, 150, 196, 95), (start, size), (start + size, 0))
    return image


def sample(material: dict, size: int, cell: int) -> pg.Surface:
    """A material by itself, as in a list. `cell` is the size of cells on the map, whose textures are at hand."""
    key = plants.key_of(material)
    name, form, colour, _, _ = key
    image = pg.Surface((size, size))
    if form in STANDING:
        image.fill((66, 62, 54))
        image.blit(plants.icon(key, size), (0, 0))
        return image
    # From afar the map uses textures made at one larger size.
    surface = textures.texture(name, form, colour, far.DRAWN if cell <= FAR else cell)[:size, :size].copy()
    image.blit(pg.image.frombuffer(surface.tobytes(), (size, size), "RGB"), (0, 0))
    return image


def forget() -> None:
    _blocks.kept.clear()
    _hatch.cache_clear()
    _scratch.cache_clear()
    _last.clear()
    _borders.cache_clear()
    far.forget()
    textures.forget()
    plants.forget()
