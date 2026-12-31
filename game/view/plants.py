"""Whatever stands on the ground: trees and lesser plants, fungi, crystals and portals.

Each form has one bold outline. A species bends it a little by its own words
("slender", "domed") and otherwise by its name, so that two species of one form
differ in more than colour. One species has one picture, and fits in its cell.
"""

from math import cos, pi, sin, tau

from .canvas import Canvas, Colour, bark_tone, brightness, leaf_tone, lit, seed_of, toned

GROUND = (44, 41, 36)  # under everything that stands or lies about, whatever the land around it is


class _Species:
    """The words and colours of a species, and numbers from 0 to 1 that belong to its name."""

    def __init__(self, name: str, colour: Colour, accent: Colour | None, look: str):
        self.name, self.colour, self.accent, self.look = name, colour, accent, look
        self.leaf = leaf_tone(colour)
        self.bark = bark_tone(accent or (110, 88, 66))

    def trait(self, number: int) -> float:
        return seed_of("species", self.name, number) % 1000 / 999

    def bright(self, other: Colour) -> Colour:
        """Its second colour, for petals and berries, which must catch the eye."""
        colour = self.accent or other
        return toned(colour, 96 + 0.55 * brightness(colour), 1.1)


def _build(s: _Species) -> tuple[float, float]:
    """How wide and how high a tree is, out of 1."""
    for word, size in (("towering", (0.92, 1.0)), ("low, wide", (1.0, 0.78)), ("slender", (0.66, 1.0)),
                       ("gnarled", (0.86, 0.84))):
        if word in s.look:
            return size
    return 0.84, 0.92


# ---- trees -------------------------------------------------------------------


def _broadleaf(c: Canvas, s: _Species) -> None:
    """A round crown on a trunk."""
    wide, high = _build(s)
    top = 0.97 - 0.93 * high
    c.box(s.bark, 0.43, 0.55, 0.14, 0.42)
    middle, reach = top + 0.36 * high, 0.24 * wide
    lumps = 3 + round(3 * s.trait(1))
    r = (0.21 + 0.07 * s.trait(2)) * min(wide, 0.95)
    places = [(0.5 + cos(tau * i / lumps - pi / 2) * reach, middle + sin(tau * i / lumps - pi / 2) * reach * high)
              for i in range(lumps)]
    for x, y in places:
        c.oval(lit(s.leaf, 0.62), x, y + 0.035, r)
    c.oval(lit(s.leaf, 0.62), 0.5, middle, reach + r * 0.6, reach * high + r * 0.6)
    for x, y in places:
        c.oval(s.leaf, x, y - 0.01, r * 0.88)
    c.oval(s.leaf, 0.5, middle, reach, reach * high)
    c.oval(lit(s.leaf, 1.25), 0.5 - reach * 0.55, middle - reach * 0.7, r * 0.52, r * 0.42)


def _conifer(c: Canvas, s: _Species) -> None:
    """Tiers of branches, one above the other."""
    wide, high = _build(s)
    top, foot = 0.98 - 0.95 * high, 0.86
    c.box(s.bark, 0.44, 0.8, 0.12, 0.17)
    tiers = 2 + seed_of("species", s.name, 1) % 4
    step = (foot - top) / (tiers + 0.6)
    for i in reversed(range(tiers)):
        half = wide * (0.12 + 0.2 * s.trait(2) + (0.36 - 0.18 * s.trait(2)) * (i + 1) / tiers)
        up, down = top + i * step, top + (i + 1.6) * step
        c.area(lit(s.leaf, 0.66), [(0.5, up), (0.5 + half, down), (0.5, down)])
        c.area(lit(s.leaf, 1.08), [(0.5, up), (0.5 - half, down), (0.5, down)])


def _palm(c: Canvas, s: _Species) -> None:
    """A bare stem with a star of long leaves."""
    _, high = _build(s)
    x, y = 0.52, 0.98 - 0.66 * high
    c.line(s.bark, [(0.44, 0.96), (0.46, 0.7), (x, y)], 0.09)
    fan = "fan" in s.look
    count = 6 + round(2 * s.trait(1))
    for i in range(count):
        turn = -0.35 + (pi + 0.7) * i / (count - 1)
        tone = lit(s.leaf, (1.12, 0.78)[i % 2])
        if fan:
            c.leaf(tone, x, y, 0.4 + 0.05 * s.trait(2), 0.13, turn)
        else:
            tip = x + cos(turn) * 0.44, y - sin(turn) * 0.26 + 0.12
            c.line(tone, [(x, y), (x + cos(turn) * 0.26, y - sin(turn) * 0.26 - 0.03), tip], 0.07 + 0.03 * s.trait(2))


def _dead_tree(c: Canvas, s: _Species) -> None:
    """Bare branches, in one of six outlines and either way round."""
    bark = bark_tone(s.accent or s.colour)
    kind, mirrored = seed_of("species", s.name, 1) % 6, seed_of("species", s.name, 2) % 2
    thick = 0.11 + 0.05 * s.trait(3)
    ways = (
        ([(0.5, 0.55), (0.28, 0.32), (0.24, 0.06)], [(0.5, 0.55), (0.7, 0.36), (0.76, 0.1)],
         [(0.3, 0.36), (0.1, 0.26)]),
        ([(0.5, 0.6), (0.5, 0.05)], [(0.5, 0.6), (0.2, 0.42)], [(0.5, 0.42), (0.82, 0.24)], [(0.5, 0.26), (0.26, 0.1)]),
        ([(0.5, 0.6), (0.44, 0.4)], [(0.5, 0.62), (0.84, 0.5)]),
        ([(0.5, 0.6), (0.4, 0.34), (0.62, 0.16), (0.9, 0.1)], [(0.42, 0.38), (0.12, 0.3)]),
        ([(0.5, 0.62), (0.16, 0.5), (0.1, 0.26)], [(0.5, 0.62), (0.84, 0.5), (0.9, 0.26)], [(0.5, 0.6), (0.5, 0.2)]),
        ([(0.5, 0.6), (0.2, 0.08)], [(0.42, 0.46), (0.62, 0.08)], [(0.5, 0.6), (0.9, 0.36)]),
    )[kind]
    c.line(bark, [(0.5, 0.95), (0.5, 0.58)], thick + 0.02)
    for way in ways:
        c.line(bark, [(1 - x if mirrored else x, y) for x, y in way], thick if kind == 2 else thick * 0.6)


def _cactus(c: Canvas, s: _Species) -> None:
    skin = s.leaf
    if "barrel" in s.name:
        c.oval(lit(skin, 0.7), 0.5, 0.58, 0.38, 0.38)
        for x, wide in ((0.5, 0.1), (0.29, 0.06), (0.71, 0.06)):
            c.oval(lit(skin, 1.15), x, 0.58, wide, 0.33 if x == 0.5 else 0.24)
        c.oval(s.bright((210, 90, 90)), 0.5, 0.19, 0.09, 0.06)
        return
    left, right = 0.3 + 0.2 * s.trait(1), 0.3 + 0.2 * s.trait(2)
    for way in ([(0.5, 0.62), (0.22, 0.62), (0.22, left)], [(0.5, 0.74), (0.78, 0.74), (0.78, right)]):
        c.line(lit(skin, 0.85), way, 0.14)
    c.line(skin, [(0.5, 0.9), (0.5, 0.15)], 0.22)
    c.line(lit(skin, 1.3), [(0.46, 0.86), (0.46, 0.17)], 0.04)


def _cap(c: Canvas, colour: Colour, x: float, y: float, wide: float, high: float) -> None:
    """The upper half of an oval, with its flat side at y."""
    rim = [(x + cos(pi * i / 16) * wide, y - sin(pi * i / 16) * high) for i in range(17)]
    c.area(colour, rim)
    c.oval(lit(colour, 0.62), x, y, wide, 0.05 * wide / 0.45)


def _giant_fungus(c: Canvas, s: _Species) -> None:
    stalk = toned(s.accent or (190, 180, 160), 158, 0.5)
    c.area(stalk, [(0.4, 0.5), (0.6, 0.5), (0.66, 0.97), (0.34, 0.97)])
    high = 0.28 if "flat" in s.look else 0.48 if "domed" in s.look else 0.38
    wide = 0.4 + 0.07 * s.trait(1)
    if "drooping" in s.look:
        for i in range(5):
            c.line(lit(s.leaf, 0.72), [(0.14 + 0.18 * i, 0.5), (0.14 + 0.18 * i, 0.68)], 0.06)
    _cap(c, s.leaf, 0.5, 0.54, wide, high)
    for x, y, r in ((-0.45, 0.35, 0.05), (0.05, 0.62, 0.06), (0.45, 0.3, 0.05)):
        c.oval(stalk, 0.5 + x * wide, 0.54 - y * high, r, r * 0.8)


# ---- lesser plants -----------------------------------------------------------


def _shrub(c: Canvas, s: _Species) -> None:
    """Low and wide, without a trunk."""
    low = 0.28 + 0.12 * s.trait(1)
    lumps = ((0.25, 0.68, 0.2), (0.75, 0.68, 0.2), (0.5, low + 0.22, 0.25))
    for x, y, r in lumps:
        c.oval(lit(s.leaf, 0.62), x, y + 0.04, r)
    c.box(lit(s.leaf, 0.62), 0.22, 0.68, 0.56, 0.23)
    for x, y, r in lumps:
        c.oval(s.leaf, x, y, r * 0.86)
    c.box(s.leaf, 0.26, 0.64, 0.48, 0.18)
    if "berries" in s.look:
        for x, y in ((0.27, 0.62), (0.5, 0.45), (0.72, 0.64), (0.5, 0.74)):
            c.oval(s.bright(s.leaf), x, y, 0.04 + 0.02 * s.trait(2))


def _thorns(c: Canvas, s: _Species) -> None:
    """Crossing canes with spikes."""
    lean = 0.1 + 0.12 * s.trait(1)
    for i, (x, end) in enumerate(((0.12, 0.6 + lean), (0.88, 0.4 - lean), (0.36, 0.95), (0.64, 0.05))):
        tone, tip = lit(s.leaf, (0.7, 0.95, 1.15, 0.85)[i]), (0.16, 0.2, 0.42, 0.46)[i]
        c.line(tone, [(x, 0.92), (end, tip)], 0.055)
        for share in (0.3, 0.55, 0.8):
            px, py = x + (end - x) * share, 0.92 + (tip - 0.92) * share
            c.line(tone, [(px - 0.08, py - 0.06), (px + 0.08, py + 0.02)], 0.035)


def _fern(c: Canvas, s: _Species) -> None:
    """Feathered leaves from one foot."""
    wide = 0.1 if "broad" in s.look else 0.06
    for turn in (0.35, pi - 0.35, 1.0, pi - 1.0, pi / 2):
        long = 0.62 + 0.16 * s.trait(1) if 0.9 < turn < 2.3 else 0.44
        tone = lit(s.leaf, 1.15 if turn == pi / 2 else 0.9)
        c.line(tone, [(0.5, 0.94), (0.5 + cos(turn) * long, 0.94 - sin(turn) * long)], 0.03)
        for i in range(1, 5):
            x, y, size = 0.5 + cos(turn) * long * i / 5, 0.94 - sin(turn) * long * i / 5, 0.22 - 0.03 * i
            c.leaf(tone, x, y, size, wide, turn + 0.95)
            c.leaf(tone, x, y, size, wide, turn - 0.95)
        if "curling" in s.look:
            c.oval(tone, 0.5 + cos(turn) * long, 0.94 - sin(turn) * long, 0.07, ring=0.035)


def _tall_grass(c: Canvas, s: _Species) -> None:
    """Upright blades from side to side; reeds have heads."""
    reeds = any(word in s.name for word in ("reed", "cane", "rush"))
    for i in range(7):
        x, tall = 0.1 + 0.133 * i, 0.62 + 0.28 * (seed_of(s.name, i) % 100) / 99
        tone = lit(s.leaf, (0.72, 1.1)[i % 2])
        lean = 0 if reeds else (-0.1, 0.08)[i % 2]
        c.area(tone, [(x - 0.045, 0.97), (x + 0.045, 0.97), (x + lean, 0.97 - tall)])
        if reeds and i % 2:
            c.line((150, 108, 68), [(x, 1.0 - tall), (x, 1.2 - tall)], 0.085)


def _flower(c: Canvas, s: _Species) -> None:
    petal = s.bright((214, 204, 164))
    count = 4 + round(3 * s.trait(1))
    if "nodding" in s.look:
        for x, y, side in ((0.3, 0.3, -1), (0.66, 0.2, 1)):
            c.line(s.leaf, [(0.5, 0.95), (x, y), (x + side * 0.12, y)], 0.045)
            c.area(petal, [(x + side * 0.12 - 0.05, y), (x + side * 0.12 + 0.05, y), (x + side * 0.12 + 0.13, y + 0.26),
                           (x + side * 0.12, y + 0.2), (x + side * 0.12 - 0.13, y + 0.26)])
        heads = ()
    elif "large" in s.look:
        heads = ((0.5, 0.36, 0.3),)
    else:
        heads = ((0.26, 0.36, 0.16), (0.72, 0.26, 0.16), (0.56, 0.6, 0.15))
    for x, y, _ in heads:
        c.line(s.leaf, [(0.5, 0.95), (x, y)], 0.045)
    c.leaf(s.leaf, 0.5, 0.95, 0.34, 0.12, 0.5)
    c.leaf(s.leaf, 0.5, 0.95, 0.34, 0.12, pi - 0.5)
    for x, y, r in heads:
        for i in range(count):
            turn = pi / 2 + tau * i / count
            c.oval(petal, x + cos(turn) * r * 0.62, y - sin(turn) * r * 0.62, r * 0.42)
        c.oval(lit(petal, 0.5), x, y, r * 0.34)


def _fungus(c: Canvas, s: _Species) -> None:
    stalk = toned(s.accent or (200, 190, 170), 166, 0.5)
    if "ring" in s.look:
        places = ((0.5, 0.4, 0.13), (0.18, 0.6, 0.13), (0.82, 0.6, 0.13), (0.34, 0.9, 0.13), (0.68, 0.9, 0.13))
    elif "cluster" in s.look:
        places = ((0.66, 0.66, 0.2), (0.34, 0.72, 0.2), (0.52, 0.92, 0.24))
    else:
        places = ((0.7, 0.45, 0.17), (0.26, 0.62, 0.17), (0.7, 0.93, 0.17))
    high = 0.8 + 0.6 * s.trait(1)
    for x, y, r in places:
        if "puffball" in s.name:
            c.oval(lit(s.leaf, 0.65), x, y - r + 0.02, r)
            c.oval(s.leaf, x, y - r - 0.01, r * 0.9)
            continue
        c.box(stalk, x - r * 0.3, y - r * 1.1, r * 0.6, r * 1.1)
        _cap(c, s.leaf, x, y - r, r, r * high)


# ---- stones ------------------------------------------------------------------


def _crystal(c: Canvas, s: _Species) -> None:
    """Shards with a light side and a dark one; salt is in cubes."""
    stone = toned(s.colour, 86 + 0.5 * brightness(s.colour), 1.1)
    if "salt" in s.name:
        for x, y, size in ((0.4, 0.12, 0.34), (0.08, 0.46, 0.4), (0.52, 0.48, 0.4)):
            c.box(lit(stone, 0.55), x, y, size + 0.05, size + 0.05)
            c.box(stone, x, y, size, size)
            c.box(lit(stone, 1.25), x, y, size, 0.08)
        return
    for x, foot, top, half in ((0.26, 0.86, 0.36, 0.12), (0.76, 0.88, 0.28, 0.12), (0.5, 0.96, 0.05, 0.16)):
        shoulder = top + half * 1.2
        c.area(lit(stone, 1.2), [(x - half, foot - 0.04), (x - half, shoulder), (x, top), (x, foot)])
        c.area(lit(stone, 0.62), [(x + half, foot - 0.04), (x + half, shoulder), (x, top), (x, foot)])


def _portal(c: Canvas, s: _Species) -> None:
    """A bright ring, unlike anything that grows."""
    pale = toned(s.colour, 214, 0.5)
    c.oval(lit(pale, 0.35), 0.5, 0.5, 0.48)
    c.oval(pale, 0.5, 0.5, 0.46, ring=0.11)
    c.oval(pale, 0.5, 0.5, 0.17)


_DRAW = {
    "broadleaf": _broadleaf, "conifer": _conifer, "palm": _palm, "dead tree": _dead_tree, "cactus": _cactus,
    "giant fungus": _giant_fungus, "shrub": _shrub, "thorns": _thorns, "fern": _fern, "tall grass": _tall_grass,
    "flower": _flower, "fungus": _fungus, "crystal": _crystal, "portal": _portal,
}
STANDING = frozenset(_DRAW)  # forms that stand on the ground


def draw(name: str, form: str, colour: Colour, accent: Colour | None, look: str) -> Canvas:
    canvas = Canvas(GROUND)
    _DRAW[form](canvas, _Species(name, colour, accent, look))
    return canvas
