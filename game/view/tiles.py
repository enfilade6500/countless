"""The land as it is seen: one picture made of grounds, water, rock and what grows there.

It is drawn by the `form` of each material, in its own colours. No cell has an
edge of its own: borders between grounds, shores and the outlines of rock wander
a little, always the same way in the same place.

The map is painted in blocks of BLOCK x BLOCK cells that keep to their place in
the world, and a block is painted again only where the player has learned more.
What is out of sight is dimmed afterwards, so that looking around costs little.
Everything is made from the player's view, and unknown cells stay dark.
"""

from collections import OrderedDict
from functools import lru_cache

import numpy as np
import pygame as pg

from . import plants, textures
from .plants import HIGH, SHAPES, STANDING, WIDE
from .textures import APRON, PERIOD

BACKGROUND = (13, 14, 17)
FADED = (116, 121, 133)  # out of 255; what is remembered is grey, times this

# How a cell is known to whoever looks.
SEEN, REMEMBERED, HIDDEN, UNKNOWN = range(4)

BLOCK = PERIOD
MARGIN = BLOCK + 3  # cells the view must hold on every side of the window, so that blocks at its edge are whole
KEPT = 40_000_000  # pixels of painted blocks to keep

ROCKY = ("rock", "masonry")
WET = ("shallow", "deep")
NOTHING = -1
EARTH = 100  # added to a code: the earth under plants of that code


def tones(form: str):
    """How a material's colour is brought within limits before it is painted."""
    return textures.rock_tone if form in ROCKY else textures.water_tone if form in WET else textures.ground_tone


# ---- what lies where ---------------------------------------------------------


class Land:
    """A view sorted into layers: ground, rock on it, and what stands there. Arrays of tile codes."""

    def __init__(self, known: dict, materials: dict):
        self.left, self.top = known["left"], known["top"]
        rows = known["tiles"]
        self.shape = len(rows), len(rows[0])
        letters = np.frombuffer("".join(rows).encode("ascii"), np.uint8).reshape(self.shape).astype(np.int16)
        state = np.where(letters == 32, UNKNOWN, np.where(letters < 97, SEEN, REMEMBERED))
        if "hidden" in known:
            more = np.frombuffer("".join(known["hidden"]).encode("ascii"), np.uint8).reshape(self.shape)
            hidden = (letters == 32) & (more != 32)
            letters = np.where(hidden, more, letters)
            state = np.where(hidden, HIDDEN, state)
        self.state = state.astype(np.uint8)
        codes = np.where(letters == 32, NOTHING, np.where(letters < 97, letters - 65, letters - 97)).astype(np.int16)
        self.looks = {ord(letter) - 65: plants.key_of(m) for letter, m in materials.items()}

        forms = np.full(256, 3, np.uint8)  # 0 ground, 1 rock, 2 standing, 3 unknown
        wet = np.zeros(256, bool)
        for code, (_, form, *_) in self.looks.items():
            forms[code] = 1 if form in ROCKY else 2 if form in STANDING else 0
            wet[code] = form in WET
        kind = forms[codes]
        self.standing = np.where(kind == 2, codes, NOTHING).astype(np.int16)
        # Rock goes on into the unknown, so that its edge there is not taken for its real one.
        rock = np.where(kind == 1, codes, NOTHING)
        solid = np.where(kind == 3, NOTHING, np.where(kind == 1, codes, NOTHING - 1))
        self.rock = np.where(kind == 3, np.maximum(_spread(solid, NOTHING, 1), NOTHING), rock).astype(np.int16)
        # Under rock and plants lies the ground beside them; dry ground, if there is any.
        ground = np.where(kind == 0, codes, NOTHING)
        dry = _spread(np.where(wet[ground], NOTHING, ground), NOTHING, 1)
        ground = _spread(np.where(ground == NOTHING, dry, ground), NOTHING, 3)
        lost = ground == NOTHING
        self.ground = np.where(lost & (kind == 2), codes + EARTH, ground).astype(np.int16)
        self.ground[lost & (kind == 1)] = codes[lost & (kind == 1)] + EARTH
        self.whole = np.stack([self.ground, self.rock, self.standing, (self.state == UNKNOWN).astype(np.int16)])


def _spread(codes: np.ndarray, empty: int, times: int) -> np.ndarray:
    """Fill empty cells from their neighbours."""
    codes = codes.copy()
    for _ in range(times):
        if not (codes == empty).any():
            break
        wide = np.pad(codes, 1, constant_values=empty)
        found = np.full_like(codes, empty)
        for dy, dx in ((1, 0), (0, 1), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            beside = wide[1 + dy : wide.shape[0] - 1 + dy, 1 + dx : wide.shape[1] - 1 + dx]
            found = np.where(found == empty, beside, found)
        codes = np.where(codes == empty, found, codes)
    return codes


def _scatter(x: np.ndarray, y: np.ndarray, salt: int) -> np.ndarray:
    """A number from 0 to 65535 that belongs to a place."""
    mixed = (x.astype(np.int64) * 73856093 ^ y.astype(np.int64) * 19349663 ^ salt * 83492791) & 0xFFFFFFFF
    mixed = (mixed ^ mixed >> 15) * 0x2C1B3C6D & 0xFFFFFFFF
    mixed = (mixed ^ mixed >> 12) * 0x297A2D39 & 0xFFFFFFFF
    return (mixed ^ mixed >> 15) & 0xFFFF


# ---- painting ----------------------------------------------------------------

REACH = APRON + 2  # cells around a part that can touch how it looks


def _paint(land: Land, column: int, row: int, wide: int, high: int, size: int) -> pg.Surface:
    """Paint a part of the land. The column and row count from the view's corner; the part lies within one block."""
    x, y = land.left + column, land.top + row  # in the world
    # A little more is worked out on every side, because rock throws shadows and shows its front.
    edge = size // 2 + 1
    height, width = high * size + 2 * edge, wide * size + 2 * edge
    y0, x0 = (y % BLOCK + APRON) * size - edge, (x % BLOCK + APRON) * size - edge
    view = slice(y0, y0 + height), slice(x0, x0 + width)
    # Cells of this part and those around it. Blending reads one more at the rim.
    around = slice(row - REACH, row + high + REACH), slice(column - REACH, column + wide + REACH)
    ground, rock, unknown = land.ground[around], land.rock[around], land.state[around] == UNKNOWN

    *noise, grain = (field[view] for field in textures.bends(size))
    down, across = _weights(high, size, True), _weights(wide, size, True).T
    ease_down, ease_across = _weights(high, size, False), _weights(wide, size, False).T
    cy = (np.arange(height) + REACH * size - edge) // size
    cx = (np.arange(width) + REACH * size - edge) // size

    # Borders may wander at the edges of cells, but the middle of a cell always shows what is there.
    beside = np.maximum(_off_middle(high, size)[:, None], _off_middle(wide, size)) * 0.2 + 0.1
    noise = [field * beside for field in noise]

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
            weight += 0.04 * grain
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
        for far, dim in ((0.1, 0.17), (0.2, 0.13), (0.32, 0.1)):
            shade[_moved(solid, round(far * size * 0.7), round(far * size)) & ~solid] -= dim

    inner = slice(edge, -edge), slice(edge, -edge)
    out = np.clip(out[inner] * (1 + shade[inner])[..., None], 0, 255).astype(np.uint8)
    surface = pg.image.frombuffer(out.tobytes(), (wide * size, high * size), "RGB")
    if pg.display.get_init() and pg.display.get_surface():
        surface = surface.convert()
    else:
        surface = surface.copy()  # its own memory, to be painted on
    _stand(surface, land, column, row, wide, high, size)
    return surface


@lru_cache(maxsize=64)
def _off_middle(count: int, size: int) -> np.ndarray:
    """For each pixel along a part: 0 in the middle of a cell, 1 at its edge, squared."""
    edge = size // 2 + 1
    at = (np.arange(count * size + 2 * edge, dtype=np.float32) + 0.5 - edge) / size % 1
    return (2 * at - 1) ** 2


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
        points = (_scatter(nx, ny, step) / 32768 - 1).astype(np.float32)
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
    shape = _scatter(wx, wy, 1) % (2 * SHAPES)
    jx, jy = (_scatter(wx, wy, salt) / 65536 - 0.5 for salt in (2, 3))  # nothing grows in rows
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


class _Blocks:
    """Painted blocks, the ones used last kept longest."""

    def __init__(self):
        self.kept: OrderedDict[tuple, tuple[np.ndarray, pg.Surface]] = OrderedDict()

    def get(self, land: Land, world: tuple, column: int, row: int, size: int) -> pg.Surface | None:
        """The block whose corner is there, painted afresh where it is out of date."""
        rows, columns = slice(row - REACH, row + BLOCK + REACH), slice(column - REACH, column + BLOCK + REACH)
        now = land.whole[:, rows, columns]
        if now[3].all():
            return None
        key = world, land.left + column, land.top + row, size
        old = self.kept.get(key)
        if old is None:
            surface = _paint(land, column, row, BLOCK, BLOCK, size)
        else:
            surface = old[1]
            changed = (old[0] != now).any(0)
            if changed.any():
                ys, xs = np.nonzero(changed)
                # A change shows up to REACH cells away; the block begins REACH cells into `now`.
                x0, x1 = max(0, xs.min() - 2 * REACH), min(BLOCK, xs.max() + 1)
                y0, y1 = max(0, ys.min() - 2 * REACH), min(BLOCK, ys.max() + 1)
                if x0 < x1 and y0 < y1:
                    part = _paint(land, column + int(x0), row + int(y0), int(x1 - x0), int(y1 - y0), size)
                    surface.blit(part, (int(x0) * size, int(y0) * size))
        self.kept[key] = now.copy(), surface
        self.kept.move_to_end(key)
        while len(self.kept) > max(8, KEPT // (BLOCK * size) ** 2):
            self.kept.popitem(last=False)
        return surface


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
    column = first_x - (land.left + first_x) % BLOCK
    while column <= last_x:
        row = first_y - (land.top + first_y) % BLOCK
        while row <= last_y:
            block = _blocks.get(land, world, column, row, size)
            if block:
                target.blit(block, (ox + column * size, oy + row * size))
            row += BLOCK
        column += BLOCK
    window = slice(first_y - 1, last_y + 2), slice(first_x - 1, last_x + 2)
    _veil(target, land.state[window], size, area, (ox + (first_x - 1) * size, oy + (first_y - 1) * size))
    for y, x in np.argwhere(land.state[window] == HIDDEN).tolist():
        target.blit(_hatch(size), (ox + (first_x - 1 + x) * size, oy + (first_y - 1 + y) * size))
    target.set_clip(clip)
    _last["same"], _last["picture"] = same, target.subsurface(area).copy()


def _veil(target: pg.Surface, state: np.ndarray, size: int, area: pg.Rect, origin: tuple[int, int]) -> None:
    """Dim what is remembered and hide what is unknown, with soft edges."""
    if (state == SEEN).all():
        return
    # What memory keeps: the shapes, darker, with little colour.
    # From a copy: grayscale() of a part of a wider surface comes out skewed (pygame-ce 2.5).
    grey = pg.transform.grayscale(target.subsurface(area).copy())
    memory = _scratch(area.size)
    memory.blit(grey, (0, 0))
    at = origin[0] - area.left, origin[1] - area.top
    memory.blit(_soft(state != SEEN, size, FADED, 0.66), at, special_flags=pg.BLEND_RGBA_MULT)
    target.blit(memory, area)
    if (state == UNKNOWN).any():
        target.blit(_soft(state == UNKNOWN, size, BACKGROUND, 1, 1.5), (origin[0], origin[1]))


@lru_cache(maxsize=2)
def _scratch(size: tuple[int, int]) -> pg.Surface:
    """A sheet to work on. Making a new one for every picture would cost more than the work."""
    return pg.Surface(size, pg.SRCALPHA)


def _soft(mask: np.ndarray, size: int, colour: tuple, strong: float, sharp: float = 1.0) -> pg.Surface:
    """The marked cells as a sheet of one colour with soft edges: a small one worked out, then made larger."""
    fine = min(6, size)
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
    surface = textures.texture(name, form, colour, cell)[:size, :size].copy()
    image.blit(pg.image.frombuffer(surface.tobytes(), (size, size), "RGB"), (0, 0))
    return image


def forget() -> None:
    _blocks.kept.clear()
    _hatch.cache_clear()
    _scratch.cache_clear()
    _last.clear()
    textures.forget()
    plants.forget()
