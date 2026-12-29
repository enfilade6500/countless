"""Surfaces of the land: soils, stone, masonry and water, painted with numpy.

A texture covers PERIOD x PERIOD cells and joins up with itself on every side.
It is made from noise that is the same on every machine that has the same numpy,
and only from the look of the material, so a place never changes its face.

Colours are the materials' own, held within limits by `ground_tone` and
`rock_tone`, so that what stands on the ground can be told from it.
"""

from functools import lru_cache
from zlib import crc32

import numpy as np
import pygame as pg

PERIOD = 8  # cells
APRON = 1  # cells repeated all round, so that a part that sticks out needs no wrapping

Colour = tuple[int, int, int]


def seed_of(*parts) -> int:
    """The same number for the same words, in every run."""
    return crc32(repr(parts).encode())


def brightness(colour) -> float:
    return 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]


def toned(colour: Colour, level: float, vivid: float = 1.0) -> Colour:
    """The same hue at this brightness. `vivid` multiplies how far it is from grey."""
    grey = max(1.0, brightness(colour))
    # A dark colour made lighter would turn garish if its hue grew as much as its brightness.
    away = [(c - grey) * vivid * min(level / grey, 1.15) for c in colour]
    # Hold back a colour too strong for this brightness, or it would come out brighter or darker.
    room = min([1.0, *((255 - level if a > 0 else -level) / a for a in away if a)])
    return tuple(round(level + a * room) for a in away)


def ground_tone(colour: Colour) -> Colour:
    """Ground keeps its hue and its place between dark and light, but stays below what stands on it."""
    light = brightness(colour)
    # Snow must still look like snow, so the brightest grounds are held back less.
    return toned(colour, min(152, 24 + 0.46 * light + 0.4 * max(0.0, light - 160)), 0.8)


def rock_tone(colour: Colour) -> Colour:
    return toned(colour, 50 + 0.6 * brightness(colour), 0.62)


def water_tone(colour: Colour) -> Colour:
    return toned(colour, 26 + 0.55 * brightness(colour), 0.78)


# ---- noise -------------------------------------------------------------------


class _Sheet:
    """A square of `side` pixels that joins up with itself, `size` pixels to a cell."""

    def __init__(self, name: str, size: int):
        self.rng = np.random.default_rng(seed_of("texture", name))
        self.size, self.side = size, size * PERIOD
        steps = np.arange(self.side, dtype=np.float32) / size
        self.x, self.y = np.meshgrid(steps, steps)  # in cells

    def noise(self, short: float, long: float, stretch: tuple[float, float] = (1, 1)) -> np.ndarray:
        """Smooth noise from about -1 to 1 whose features are `short` to `long` cells wide.

        `stretch` makes them that much longer from west to east, and from north to south.
        """
        across = np.fft.rfftfreq(self.side, 1 / self.size) * stretch[0]
        down = np.fft.fftfreq(self.side, 1 / self.size)[:, None] * stretch[1]
        often = np.hypot(across, down)
        keep = np.exp(-(often * short / 1.4) ** 2) * (1 - np.exp(-(often * long * 1.4) ** 2))
        keep /= np.maximum(often, 1 / PERIOD)  # or the smallest features would drown the others
        raw = np.fft.irfft2(np.fft.rfft2(self.rng.standard_normal((self.side, self.side))) * keep, s=(self.side,) * 2)
        return np.clip(raw / (2.2 * raw.std() + 1e-9), -1.3, 1.3).astype(np.float32)

    def stones(self, count: float, shift: float = 0.0, square: bool = False, stretch: float = 1.0,
               bend: tuple[float, float] = (0.2, 1.2)):
        """Fit stones together, `count` to a cell each way.

        Returns for every pixel: how far it is from the edge of its stone, a
        random number for the stone, and where in the stone it lies.
        """
        columns = max(3, round(count * PERIOD))
        rows = max(3, round(count * PERIOD * stretch))
        x, y = self.x * columns / PERIOD, self.y * rows / PERIOD
        if shift:
            x = x + self.noise(*bend) * shift
            y = y + self.noise(*bend) * shift
        spread = 0.5 if square else 0.9
        place = self.rng.random((rows, columns, 2), np.float32) * spread + (1 - spread) / 2
        value = self.rng.random((rows, columns), np.float32)
        cx, cy = np.floor(x), np.floor(y)
        in_x, in_y = x - cx, y - cy
        # Each pixel looks for the nearest stones among those of its own square and the eight around.
        across = [np.mod(cx + i, columns).astype(np.intp) for i in (-1, 0, 1)]
        down = [np.mod(cy + j, rows).astype(np.intp) * columns for j in (-1, 0, 1)]
        place_x, place_y = place[..., 0].ravel(), place[..., 1].ravel()
        first = np.full(x.shape, 81.0, np.float32)
        second, stone = first.copy(), np.zeros(x.shape, np.intp)
        dx, dy = np.zeros(x.shape, np.float32), np.zeros(x.shape, np.float32)
        for j, along_y in enumerate(down, -1):
            for i, along_x in enumerate(across, -1):
                at = along_y + along_x
                ox, oy = in_x - i - place_x.take(at), in_y - j - place_y.take(at)
                far = np.maximum(abs(ox), abs(oy)) ** 2 if square else ox * ox + oy * oy
                near = far < first
                np.minimum(second, np.maximum(first, far), out=second)
                np.minimum(first, far, out=first)
                np.copyto(stone, at, where=near)
                np.copyto(dx, ox, where=near)
                np.copyto(dy, oy, where=near)
        which = value.ravel().take(stone)
        first, second = np.sqrt(first), np.sqrt(second)
        return second - first, which, dx, dy

    def strokes(self, count: int, length: float, wide: float, lean: tuple[float, float]) -> np.ndarray:
        """Short strokes laid over one another, `count` to a cell. `lean` is the range of their angles."""
        surface = pg.Surface((self.side, self.side), 0, 8)
        surface.set_palette([(i, i, i) for i in range(256)])
        surface.fill(128)
        side, total = self.side, count * PERIOD * PERIOD
        x, y, turn, tone, long = self.rng.random((5, total))
        turn = lean[0] + turn * (lean[1] - lean[0])
        long = length * self.size * (0.6 + 0.8 * long)
        ends = np.stack([x * side, y * side, x * side + np.cos(turn) * long, y * side - np.sin(turn) * long], 1)
        thick = max(1, round(wide * self.size))
        order = np.argsort(tone)  # the light ones lie on top
        for (x0, y0, x1, y1), light in zip(ends[order].tolist(), (40 + tone[order] * 175).tolist(), strict=True):
            # What sticks out on one side comes in on the other.
            for ox in {0, side if x1 < 0 else -side if x1 > side else 0}:
                for oy in {0, side if y1 < 0 else -side if y1 > side else 0}:
                    pg.draw.line(surface, int(light), (x0 + ox, y0 + oy), (x1 + ox, y1 + oy), thick)
        drawn = pg.surfarray.array2d(surface).T.astype(np.float32)
        return (drawn - 128) / 90


def _step(low: float, high: float, value: np.ndarray) -> np.ndarray:
    t = np.clip((value - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _paint(colour: Colour, tone: np.ndarray, *tints) -> np.ndarray:
    """The colour made lighter and darker by `tone`, with other colours mixed in by their share."""
    out = np.empty((*tone.shape, 3), np.float32)
    out[:] = colour
    for tint, share in tints:
        out += (np.array(tint, np.float32) - out) * np.clip(share, 0, 1)[..., None]
    out *= (1 + tone)[..., None]
    return out


# ---- soils -------------------------------------------------------------------


def _soil(s: _Sheet, c: Colour, stony: float = 0.05, lumps: float = 0.1):
    edge, which, dx, dy = s.stones(4.5, 0.3)
    stone = (which < stony) * _step(0.1, 0.35, edge)
    tone = lumps * s.noise(0.2, 0.9) + 0.09 * s.noise(0.07, 0.25) + 0.05 * s.noise(0.02, 0.09)
    tone = tone * (1 - stone) - stone * (dx + dy) * 0.35
    return _paint(c, tone, (toned(c, brightness(c) * 1.25, 0.35), stone * 0.8))


def _dry(s, c):
    return _soil(s, c, 0.13, 0.08)


def _silt(s, c):
    return _paint(c, 0.07 * s.noise(0.15, 0.9, (1.6, 0.6)) + 0.05 * s.noise(0.03, 0.12))


def _peat(s, c):
    tone = 0.13 * s.noise(0.15, 0.6) + 0.1 * s.strokes(14, 0.16, 0.03, (-0.5, 0.5))
    return _paint(c, tone, (toned((84, 100, 58), brightness(c) * 1.2), _step(0.2, 0.9, s.noise(0.2, 0.9)) * 0.5))


def _mud(s, c):
    pool = _step(0.1, 0.55, s.noise(0.3, 1.3))
    rim = pool * (1 - pool) * 4
    return _paint(c, 0.09 * s.noise(0.08, 0.4) * (1 - pool) + 0.12 * rim - 0.2 * pool,
                  ((58, 64, 66), pool * 0.35))


def _plates(s, c):
    edge, which, dx, dy = s.stones(2.1, 0.25)
    crack = 1 - _step(0.02, 0.09 + 0.05 * s.noise(0.2, 0.8), edge)
    lip = _step(0.05, 0.16, edge) * (1 - _step(0.16, 0.4, edge))
    return _paint(c, 0.12 * (which - 0.5) + 0.05 * s.noise(0.03, 0.2) + 0.07 * lip - 0.42 * crack)


def _sand(s, c, period: float = 0.3, deep: float = 0.07):
    lines = round(PERIOD / period)
    bend = s.noise(0.5, 2.5) * 1.8 + s.noise(0.25, 0.9) * 0.35
    phase = 2 * np.pi * (s.y * lines / PERIOD + s.x * 2 / PERIOD) + bend * 2
    wave = np.sin(phase + 0.45 * np.sin(phase))
    fade = 0.55 + 0.45 * s.noise(0.6, 2.4)
    return _paint(c, deep * wave * fade + 0.045 * s.noise(0.03, 0.08) + 0.04 * s.noise(0.4, 1.4))


def _dunes(s, c):
    return _sand(s, c, 0.62, 0.13)


def _pebbles(s, c, count: float = 4.6, joint: float = 0.34, spread: float = 0.34):
    edge, which, dx, dy = s.stones(count, 0.2)
    gap = 1 - _step(0.03, 0.22, edge)
    tone = spread * (which - 0.5) - 0.2 * (dx + dy) - joint * gap + 0.05 * s.noise(0.03, 0.12)
    warm = (which * 7.3) % 1
    return _paint(c, tone, (toned((150, 118, 92), brightness(c)), (warm > 0.7) * 0.3),
                  (toned((104, 116, 128), brightness(c)), (warm < 0.25) * 0.3))


def _scree(s, c):
    """Broken stones of two sizes, lying on one another."""
    edge, which, dx, dy = s.stones(1.9, 0.12)
    small = _pebbles(s, c, 4.2)
    large = _step(0.06, 0.12, edge) * (which > 0.42)
    slope = (which * 13.7) % 1 * 6.28
    tone = 0.24 * (np.cos(slope) * dx + np.sin(slope) * dy) + 0.3 * (which - 0.6) - 0.12 * (dx + dy)
    big = _paint(toned(c, brightness(c) * 1.12), tone + 0.05 * s.noise(0.04, 0.2))
    under = np.clip(_step(-0.02, 0.05, edge) - _step(0.06, 0.12, edge), 0, 1) * (which > 0.42)
    return small * (1 - large)[..., None] * (1 - 0.4 * under)[..., None] + big * large[..., None]


def _grass(s, c, length: float = 0.2, count: int = 46, bare: float = 0.0):
    tone = 0.2 * s.strokes(count, length, 0.035, (1.0, 2.15)) + 0.07 * s.noise(0.3, 1.2)
    straw = _step(0.2, 1.0, s.noise(0.25, 1.0))
    earth = _step(0.35, 0.9, s.noise(0.2, 0.8)) * bare
    return _paint(c, tone, (toned((160, 146, 84), brightness(c) * 1.05), straw * 0.28),
                  (toned((104, 84, 62), brightness(c) * 0.85), earth))


def _turf(s, c):
    return _grass(s, c, 0.1, 60)


def _dry_grass(s, c):
    return _grass(s, c, 0.24, 46, 0.55)


def _stony_turf(s, c):
    grass = _grass(s, c, 0.1, 50, 0.3)
    edge, which, dx, dy = s.stones(2.4, 0.3)
    stone = (_step(0.12, 0.2, edge) * (which < 0.2))[..., None]
    grey = _paint(toned((132, 128, 120), brightness(c) * 1.15), -0.4 * (dx + dy) + 0.08 * s.noise(0.04, 0.2))
    return grass * (1 - stone) + grey * stone


def _moss(s, c):
    edge, which, dx, dy = s.stones(3.2, 0.35)
    tone = 0.14 * (which - 0.5) + 0.16 * _step(0, 0.5, edge) - 0.12 - 0.12 * (dx + dy) + 0.07 * s.noise(0.02, 0.1)
    return _paint(c, tone + 0.08 * s.noise(0.3, 1.2), (toned((132, 134, 70), brightness(c)), (which > 0.75) * 0.3))


def _leaves(s, c):
    edge, which, dx, dy = s.stones(5.2, 0.35, stretch=1.25)
    kind = (which * 9.1) % 1
    tone = 0.42 * (which - 0.5) - 0.12 * (dx + dy) - 0.24 * (1 - _step(0.02, 0.2, edge)) + 0.07 * s.noise(0.3, 1.0)
    level = brightness(c)
    return _paint(c, tone, (toned((146, 78, 42), level), (kind < 0.25) * 0.5), (toned((150, 124, 60), level),
                  (kind > 0.75) * 0.45), (toned((84, 80, 52), level * 0.9), (abs(kind - 0.5) < 0.1) * 0.6))


def _needles(s, c):
    tone = 0.2 * s.strokes(70, 0.13, 0.025, (0, 3.14)) + 0.08 * s.noise(0.25, 1.0)
    return _paint(c, tone, (toned((88, 96, 62), brightness(c)), _step(0.3, 1.0, s.noise(0.3, 1.0)) * 0.4))


def _frozen(s, c):
    edge, which, dx, dy = s.stones(1.6, 0.4)
    frost = (1 - _step(0.02, 0.12, edge)) * _step(-0.5, 0.5, s.noise(0.2, 0.8))
    base = _soil(s, c, 0.08, 0.07)
    pale = np.array(toned((206, 216, 226), brightness(c) * 1.5), np.float32)
    return base + (pale - base) * (0.5 * frost + 0.2 * _step(0.2, 1, s.noise(0.15, 0.6)))[..., None]


def _lichen(s, c):
    stones = _pebbles(s, toned((124, 122, 118), brightness(c) * 0.92), 1.9, 0.26, 0.2)
    crust = _step(-0.1, 0.35, s.noise(0.1, 0.5))[..., None]
    grown = _paint(c, 0.1 * s.noise(0.03, 0.12), (toned((176, 158, 82), brightness(c) * 1.1),
                   _step(0.45, 0.8, s.noise(0.1, 0.4)) * 0.6))
    return stones * (1 - 0.75 * crust) + grown * 0.75 * crust


def _snow(s, c, drift: float = 0.05):
    lie = s.noise(0.6, 2.4, (1.5, 0.8))
    return _paint(c, drift * lie + 0.02 * s.noise(0.04, 0.15), (toned((150, 164, 184), brightness(c) * 0.93),
                  _step(-0.2, 1.2, -lie) * 0.4))


def _deep_snow(s, c):
    soft = s.noise(0.5, 1.4, (1.3, 0.8))
    lee = np.roll(soft, (-s.size // 6, -s.size // 8), (0, 1)) - soft
    return _paint(c, 0.13 * lee + 0.04 * soft, (toned((146, 162, 186), brightness(c) * 0.9), _step(0, 0.8, lee) * 0.4))


def _ice(s, c):
    edge, which, _, _ = s.stones(0.55, 0.4, bend=(0.7, 2))
    fine, _, _, _ = s.stones(1.5, 0.4, bend=(0.6, 2))
    crack = (1 - _step(0.0, 0.035, edge)) * 0.8 + (1 - _step(0, 0.02, fine)) * _step(0, 0.8, s.noise(0.4, 1.4)) * 0.6
    base = _paint(c, 0.06 * s.noise(0.4, 1.6) + 0.06 * (which - 0.5))
    pale = np.array(toned((226, 236, 242), brightness(c) * 1.4), np.float32)
    return base + (pale - base) * (np.clip(crack, 0, 1) * 0.55)[..., None]


def _ash(s, c):
    return _paint(c, 0.08 * s.noise(0.25, 1.2, (1.5, 0.7)) + 0.05 * s.noise(0.02, 0.08))


def _ash_drifts(s, c):
    return _dunes(s, c) * 0.5 + _deep_snow(s, c) * 0.5


def _cinders(s, c):
    return _pebbles(s, c, 6.2, 0.3, 0.5)


def _cave(s, c):
    """Bare uneven rock: broad worn shapes, with few cracks."""
    edge, which, dx, dy = s.stones(1.15, 0.5, bend=(0.5, 1.5))
    crack = (1 - _step(0.0, 0.05, edge)) * _step(-0.3, 0.5, s.noise(0.2, 0.9))
    tone = 0.1 * (which - 0.5) - 0.07 * (dx + dy) - 0.24 * crack + 0.08 * s.noise(0.12, 0.6) + 0.05 * s.noise(0.03, 0.1)
    return _paint(c, tone)


def _flags(s, c):
    edge, which, dx, dy = s.stones(1.35, 0.06, square=True)
    joint = 1 - _step(0.03, 0.1, edge)
    tone = 0.18 * (which - 0.5) + 0.07 * s.noise(0.05, 0.3) - 0.34 * joint - 0.05 * (dx + dy)
    weeds = joint * _step(-0.2, 0.6, s.noise(0.3, 1.2))
    return _paint(c, tone, (toned((92, 112, 62), brightness(c) * 1.15), weeds * 0.8))


# What the words in a name say about the grain of a ground. The first that fits counts.
GRAINS = (
    ("cracked", _plates), ("flagstone", _flags), ("rubble", _scree), ("scree", _scree), ("gravel", _pebbles),
    ("dune", _dunes), ("sand", _sand), ("stony turf", _stony_turf), ("turf", _turf), ("dry grass", _dry_grass),
    ("grass", _grass), ("moss", _moss), ("needle", _needles), ("leaf", _leaves), ("lichen", _lichen),
    ("deep snow", _deep_snow), ("snow", _snow), ("ice", _ice), ("ash drift", _ash_drifts), ("ash", _ash),
    ("cinder", _cinders), ("mud", _mud), ("peat", _peat), ("silt", _silt), ("clay", _silt), ("frozen", _frozen),
    ("dry", _dry), ("cave", _cave), ("floor", _cave), ("loam", _soil), ("soil", _soil),
)


def grain(name: str, form: str = "ground"):
    return next((paint for word, paint in GRAINS if word in name), _scree if form == "rough" else _soil)


# ---- rock and masonry --------------------------------------------------------

# How stone breaks and what runs through it: facets to a cell, how deep the
# cracks are, layers, speckles and veins.
ROCKS = {
    "granite": (1.1, 0.8, 0, 1.0, 0), "basalt": (1.9, 1.0, 0, 0.3, 0), "limestone": (1.0, 0.6, 0.35, 0.4, 0),
    "sandstone": (0.7, 0.35, 1.0, 0.2, 0), "slate": (1.0, 0.6, 1.0, 0.1, 0), "marble": (0.8, 0.45, 0, 0.1, 1.0),
    "gneiss": (0.8, 0.5, 1.3, 0.3, 0), "schist": (1.3, 0.6, 0.8, 0.9, 0), "chalk": (0.9, 0.4, 0.5, 0.15, 0),
    "shale": (1.4, 0.8, 0.9, 0.2, 0), "rhyolite": (1.2, 0.7, 0.3, 0.4, 0), "quartzite": (1.2, 0.7, 0.2, 0.2, 0.5),
    "tuff": (0.9, 0.4, 0.1, 0.9, 0), "conglomerate": (0.8, 0.5, 0, 0.3, 0), "serpentine": (0.9, 0.5, 0.2, 0.1, 0.8),
    "obsidian": (1.4, 0.7, 0.1, 0, 0), "moonstone": (0.9, 0.4, 0, 0.1, 1.0), "bloodstone": (1.0, 0.7, 0, 0.3, 1.2),
    "star iron": (1.3, 0.7, 0, 0.5, 0),
}
_VEINS = {"marble": (150, 148, 150), "bloodstone": (176, 62, 52), "moonstone": (206, 220, 240)}


def _rock(s: _Sheet, c: Colour, name: str) -> np.ndarray:
    count, broken, layers, specks, veins = ROCKS.get(name, (1.1, 0.7, 0.2, 0.4, 0))
    edge, which, dx, dy = s.stones(count, 0.5, bend=(0.55, 1.6))
    # Each facet leans its own way, so it catches the light from the north-west in its own measure.
    lean = (which * 17.3) % 1
    tone = 0.2 * (which - 0.5) + 0.16 * (np.cos(lean * 6.28) * dx + np.sin(lean * 6.28) * dy) - 0.05 * (dx + dy)
    deep = _step(-0.5, 0.6, s.noise(0.3, 1.2))
    tone -= 0.36 * broken * (1 - _step(0.0, 0.03 + 0.07 * deep, edge)) * (0.35 + 0.65 * deep)
    fine, small, _, _ = s.stones(count * 2.6, 0.4, bend=(0.4, 1.2))
    tone += 0.07 * (small - 0.5) - 0.1 * broken * (1 - _step(0, 0.05, fine)) * _step(0, 0.7, s.noise(0.3, 1.0))
    tone += 0.07 * s.noise(0.1, 0.6) + 0.035 * s.noise(0.02, 0.08)
    if layers:
        tilt = 1 if seed_of(name) % 2 else -1
        run = s.y * 24 / PERIOD + tilt * s.x * 8 / PERIOD + 0.55 * s.noise(0.5, 2.5)
        tone += layers * (0.07 * np.sin(6.283 * run) + 0.035 * np.sin(6.283 * 3 * run + 1))
    if specks:
        tone += specks * 0.1 * (s.noise(0.04, 0.09) > 0.62) - specks * 0.13 * (s.noise(0.04, 0.09) > 0.66)
    tints = []
    if veins:
        vein = 1 - _step(0.0, 0.09, abs(s.noise(0.4, 2.0)))
        tints.append((toned(_VEINS.get(name, (196, 200, 190)), brightness(c) * (0.8 if name == "marble" else 1.1)),
                      vein * veins * 0.45))
    if name == "conglomerate":
        gap, kind, px, py = s.stones(3.4, 0.2)
        pebble = _step(0.12, 0.2, gap) * (kind > 0.35)
        tone += pebble * (0.3 * (kind - 0.6) - 0.22 * (px + py)) - 0.08 * (1 - pebble)
    return _paint(c, tone, *tints)


def _masonry(s: _Sheet, c: Colour) -> np.ndarray:
    """Courses of fitted blocks, of unequal lengths."""
    heights = np.cumsum(s.rng.choice([0.34, 0.4, 0.46, 0.54], 32))
    heights = heights[heights < PERIOD - 0.3]
    tops = np.concatenate([[0], heights, [PERIOD]]).astype(np.float32)
    y = (s.y + 0.03 * s.noise(0.3, 1.0)) % PERIOD
    row = np.searchsorted(heights, y)
    edge = np.minimum(y - tops[row], tops[row + 1] - y)
    tone = np.zeros_like(y)
    for r in range(len(tops) - 1):
        cuts = np.cumsum(s.rng.uniform(0.35, 1.15, 24))
        cuts = cuts[cuts < PERIOD - 0.3]
        here = row == r
        x = (s.x[here] + s.rng.random() * PERIOD) % PERIOD
        block = np.searchsorted(cuts, x)
        ends = np.concatenate([[0], cuts, [PERIOD]]).astype(np.float32)
        near = np.minimum(x - ends[block], ends[block + 1] - x)
        edge[here] = np.minimum(edge[here], near)
        tone[here] = s.rng.uniform(-0.13, 0.13, len(cuts) + 1)[block]
    joint = 1 - _step(0.012, 0.06 + 0.02 * s.noise(0.1, 0.5), edge)
    tone += 0.06 * s.noise(0.05, 0.3) + 0.03 * s.noise(0.02, 0.08) - 0.33 * joint
    return _paint(c, tone, (toned((96, 112, 74), brightness(c) * 0.9), _step(0.3, 1, s.noise(0.3, 1.2)) * 0.35))


# ---- water -------------------------------------------------------------------


def _water(s: _Sheet, c: Colour, deep: bool) -> np.ndarray:
    swell = s.noise(0.25, 1.1, (1.8, 0.6))
    glint = _step(0.62, 1.0, s.noise(0.1, 0.45, (2.4, 0.5)))
    if deep:
        return _paint(c, 0.07 * swell + 0.1 * glint)
    bed = s.noise(0.12, 0.5)  # what lies on the bottom shows through
    return _paint(c, 0.05 * swell + 0.06 * bed + 0.13 * glint)


def _lava(s: _Sheet, c: Colour, deep: bool) -> np.ndarray:
    edge, which, _, _ = s.stones(1.1 if deep else 1.5, 0.5, bend=(0.5, 1.4))
    if deep:
        glow = 0.55 + 0.45 * s.noise(0.3, 1.2)
        crust = _step(0.25, 0.6, edge) * _step(-0.1, 0.5, s.noise(0.2, 0.8))
        return _paint(c, 0.16 * glow - 0.1, ((74, 34, 28), crust * 0.75), ((248, 176, 84), _step(0.6, 1.1, glow) * 0.4))
    crack = 1 - _step(0.02, 0.13, edge)
    return _paint((52, 40, 40), 0.25 * (which - 0.5) + 0.1 * s.noise(0.05, 0.3), (c, crack * 0.95))


# ---- all together ------------------------------------------------------------


@lru_cache(maxsize=96)
def texture(name: str, form: str, colour: Colour, size: int) -> np.ndarray:
    """The surface of a material, as whole numbers, with an apron all round."""
    sheet = _Sheet(name, size)
    if form == "masonry":
        made = _masonry(sheet, rock_tone(colour))
    elif form == "rock":
        made = _rock(sheet, rock_tone(colour), name)
    elif form in ("shallow", "deep"):
        molten = "lava" in name
        made = (_lava if molten else _water)(sheet, colour if molten else water_tone(colour), form == "deep")
    else:
        made = grain(name, form)(sheet, ground_tone(colour))
    made = np.clip(made, 0, 255).astype(np.uint8)
    edge = APRON * size
    return np.pad(made, ((edge, edge), (edge, edge), (0, 0)), "wrap")


@lru_cache(maxsize=8)
def bends(size: int) -> tuple[np.ndarray, ...]:
    """Four fields of smooth noise from about -1 to 1 that make borders wander, and one of fine grain."""
    sheet = _Sheet("bends", size)
    edge = APRON * size
    fields = [sheet.noise(0.9, 2.4) + 0.3 * sheet.noise(0.4, 0.8) for _ in range(4)] + [sheet.noise(0.03, 0.2)]
    return tuple(np.pad(np.clip(field, -1, 1), edge, "wrap") for field in fields)


def forget() -> None:
    texture.cache_clear()
    bends.cache_clear()
