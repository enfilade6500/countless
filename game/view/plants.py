"""Whatever stands on the ground: trees and lesser plants, fungi, crystals and portals.

Each species is drawn large, a dab of paint at a time, in a few shapes, and then
made smaller, which softens it. The shape follows from the species' own words
("slender", "domed", "nodding") and otherwise from its name, so that two species
of one form are told apart by more than their colour.
"""

from functools import lru_cache
from math import cos, pi, sin, tau

import numpy as np
import pygame as pg

from .textures import Colour, brightness, seed_of, toned

UNIT = 96  # pixels to a cell while drawing
WIDE, HIGH = 2, 2  # cells in a picture; its foot is in the middle of the lower part
FOOT = 0.42  # how far the foot is above the lower edge, in cells
SHAPES = 5  # of each species, each also mirrored

TREES = ("broadleaf", "conifer", "palm", "dead tree", "cactus", "giant fungus")
LOW = ("shrub", "thorns", "fern", "tall grass", "flower", "fungus")

# How much larger than drawn a form stands in the land, so that trees close up into woods.
GROWN = {"broadleaf": 1.3, "conifer": 1.2, "palm": 1.25, "dead tree": 1.25, "cactus": 1.1, "giant fungus": 1.25,
         "shrub": 1.1, "crystal": 1.1, "fungus": 0.95, "portal": 1.4}

W, H = WIDE * UNIT, HIGH * UNIT
X0, Y0 = W / 2, H - FOOT * UNIT


class _Brush:
    """Paints on a sheet with room for one plant. Places are in cells from its foot, y upwards."""

    def __init__(self, name: str, shape: int):
        self.rng = np.random.default_rng(seed_of("plant", name, shape))
        self.kind = np.random.default_rng(seed_of("species", name))  # the same for all its shapes
        self.sheet = pg.Surface((W, H), pg.SRCALPHA)

    def at(self, x: float, y: float) -> tuple[float, float]:
        return X0 + x * UNIT, Y0 - y * UNIT

    def shade(self, x: float, y: float, wide: float, high: float, dark: int = 105) -> None:
        """A soft shadow on the ground."""
        for i in range(6):
            part = 1 - i / 7
            box = pg.Rect(0, 0, 2 * wide * part * UNIT, 2 * high * part * UNIT)
            box.center = self.at(x, y)
            layer = pg.Surface(box.size, pg.SRCALPHA)
            pg.draw.ellipse(layer, (10, 12, 14, dark // 5), layer.get_rect())
            self.sheet.blit(layer, box)

    def dab(self, x: float, y: float, long: float, wide: float, turn: float, colour) -> None:
        """One leaf-shaped touch of paint. The angle is as on paper: 0 is to the right, a quarter turn is up."""
        cx, cy = self.at(x, y)
        ax, ay = cos(turn) * long * UNIT, -sin(turn) * long * UNIT
        bx, by = sin(turn) * wide * UNIT, cos(turn) * wide * UNIT
        outline = ((-1, 0), (-0.3, 1), (0.5, 0.8), (1, 0), (0.5, -0.8), (-0.3, -1))
        pg.draw.polygon(self.sheet, colour, [(cx + a * ax + b * bx, cy + a * ay + b * by) for a, b in outline])

    def limb(self, points: list[tuple[float, float]], start: float, end: float, colour) -> None:
        """A branch or stem through these points, thinner towards its end."""
        flat = [pg.Vector2(self.at(*p)) for p in points]
        last = len(flat) - 1
        left, right = [], []
        for i, p in enumerate(flat):
            way = flat[min(i + 1, last)] - flat[max(i - 1, 0)]
            side = pg.Vector2(-way.y, way.x)
            if side.length():
                side.scale_to_length((start + (end - start) * i / last) * UNIT / 2)
            left.append(p + side)
            right.append(p - side)
        pg.draw.polygon(self.sheet, colour, left + right[::-1])

    def wander(self, x: float, y: float, turn: float, long: float, bend: float, steps: int = 5):
        """Points along a crooked way."""
        points = [(x, y)]
        for _ in range(steps):
            turn += self.rng.uniform(-bend, bend)
            x, y = x + cos(turn) * long / steps, y + sin(turn) * long / steps
            points.append((x, y))
        return points, turn

    def leaves(self, blobs, colour: Colour, size: float, round_: float = 0.55, many: float = 1.0, contrast: float = 1.0,
               turn: float | None = None) -> None:
        """Fill round masses (x, y, radius) with leaves, from the dark ones below to those in the light."""
        dabs = []
        for x, y, r in blobs:
            count = int(many * 26 * (r / size) ** 1.4) + 8
            angle = self.rng.random(count) * tau
            far = r * np.sqrt(self.rng.random(count)) * 1.04
            px, py = np.cos(angle) * far, np.sin(angle) * far
            light = (0.62 * py - 0.42 * px) / r  # it comes from the north-west
            tone = 0.86 + contrast * (0.30 * light + 0.14 * (y - 0.6)) + self.rng.uniform(-0.13, 0.13, count) * contrast
            # Deep shade first, so that gaps between the leaves are dark.
            pg.draw.circle(self.sheet, _lit(colour, 0.5), self.at(x, y), r * 0.93 * UNIT)
            dabs += zip((py / r + light + self.rng.uniform(-0.5, 0.5, count)).tolist(), (x + px).tolist(),
                        (y + py).tolist(), tone.tolist(), (angle if turn is None else np.full(count, turn)).tolist(),
                        self.rng.uniform(-0.6, 0.6, count).tolist(), strict=True)
        dabs.sort()
        for _, x, y, tone, angle, wild in dabs:
            warm = 1 + wild * 0.08
            c = _lit(colour, tone)
            c = min(255, int(c[0] * warm)), c[1], int(c[2] * (2 - warm))
            self.dab(x, y, size, size * round_, angle + wild, c)


def _lit(colour, share: float) -> Colour:
    return tuple(max(0, min(255, round(c * share))) for c in colour)


def _leaf_tone(colour: Colour) -> Colour:
    return toned(colour, 30 + 0.64 * brightness(colour), 0.68)


def _bark_tone(colour: Colour) -> Colour:
    return toned(colour, 30 + 0.6 * brightness(colour), 0.75)


# ---- trees -------------------------------------------------------------------


def _build(look: str) -> tuple[float, float]:
    """How wide and how high, from the words about a tree."""
    for word, size in (("towering", (1.12, 1.12)), ("low, wide", (1.2, 0.82)), ("slender", (0.78, 1.06)),
                       ("gnarled", (1.0, 0.92))):
        if word in look:
            return size
    return 1.0, 1.0


def _trunk(b: _Brush, bark: Colour, height: float, wide: float, crooked: float = 0.15) -> None:
    points, _ = b.wander(0, -0.03, pi / 2, height, crooked, 4)
    b.limb(points, wide * 1.35, wide * 0.8, _lit(bark, 0.62))
    b.limb([(x - wide * 0.12, y) for x, y in points], wide * 0.85, wide * 0.5, bark)
    for side in (-1, 1):  # roots
        b.limb([(side * wide * 0.3, 0.04), (side * wide * 1.0, -0.05)], wide * 0.5, 0.02, _lit(bark, 0.7))
    for _ in range(5):  # furrows
        y = b.rng.uniform(0, height * 0.6)
        x = b.rng.uniform(-0.3, 0.2) * wide
        b.limb([(x, y), (x + 0.01, y + 0.1)], 0.012, 0.006, _lit(bark, 0.6))


def _broadleaf(b: _Brush, m: dict) -> None:
    leaf, bark = _leaf_tone(m["colour"]), _bark_tone(m["accent"] or (96, 78, 60))
    wide, high = _build(m["look"])
    b.shade(0.1, 0.0, 0.5 * wide, 0.2)
    _trunk(b, bark, 0.5 * high, 0.13, 0.3 if "gnarled" in m["look"] else 0.12)
    reach, clumps = 0.36 * wide, b.kind.integers(5, 9)
    blobs = [(0, 0.72 * high, 0.3 * min(wide, 1.05))]
    start = b.rng.random() * tau
    for i in range(clumps):
        turn = start + i * tau / clumps + b.rng.uniform(-0.3, 0.3)
        blobs.append((cos(turn) * reach, 0.72 * high + sin(turn) * 0.27 * high, b.rng.uniform(0.15, 0.24)))
    blobs.sort(key=lambda blob: -blob[1])
    size, round_ = 0.05, 0.6
    for word, shape in (("broad ", (0.068, 0.6)), ("narrow", (0.058, 0.26)), ("heart", (0.056, 0.75)),
                        ("hand", (0.062, 0.5)), ("small", (0.036, 0.6))):
        if word in m["look"]:
            size, round_ = shape
    b.leaves(blobs, leaf, size, round_)


def _conifer(b: _Brush, m: dict) -> None:
    leaf, bark = _leaf_tone(m["colour"]), _bark_tone(m["accent"] or (96, 78, 60))
    wide, high = _build(m["look"])
    b.shade(0.1, 0.0, 0.42 * wide, 0.17)
    _trunk(b, bark, 0.4, 0.1, 0.05)
    droop = 0.5 if "drooping" in m["look"] else -0.1 if "stiff" in m["look"] else 0.2
    top, tiers = 1.36 * high, int(b.kind.integers(5, 8))
    lean = b.rng.uniform(-0.04, 0.04)
    for tier in range(tiers):
        share = tier / (tiers - 1)  # from the lowest, which is widest
        y = 0.2 + (top - 0.36) * share
        reach = 0.44 * wide * (1 - share) ** 0.85 + 0.07
        tall = 0.24
        count = int(46 * reach / 0.4) + 14
        for i in range(count):
            side = b.rng.uniform(-1, 1)
            down = b.rng.random()
            x = side * reach * (0.35 + 0.65 * down)
            light = 0.92 - 0.3 * side - 0.42 * down + 0.16 * share + b.rng.uniform(-0.13, 0.13)
            if i < count // 3:
                light *= 0.6
            turn = -pi / 2 + side * (1.15 - droop)
            b.dab(x + lean * share, y + tall * (0.75 - down * (0.8 + 0.25 * abs(side) * droop)), 0.075, 0.017, turn,
                  _lit(leaf, light))
    b.limb([(lean, top - 0.18), (lean, top)], 0.035, 0.008, _lit(leaf, 0.95))


def _palm(b: _Brush, m: dict) -> None:
    leaf, bark = _leaf_tone(m["colour"]), _bark_tone(m["accent"] or (130, 104, 76))
    wide, high = _build(m["look"])
    b.shade(0.12, 0.0, 0.4 * wide, 0.14, 85)
    lean = b.rng.uniform(0.02, 0.16) * (-1 if b.rng.random() < 0.5 else 1)
    top = 0.88 * high
    way = [(lean * t * t, top * t) for t in np.linspace(0, 1, 8).tolist()]
    b.limb(way, 0.13, 0.07, _lit(bark, 0.62))
    b.limb([(x - 0.012, y) for x, y in way], 0.085, 0.04, bark)
    for x, y in way[1:-1]:
        b.limb([(x - 0.045, y), (x + 0.045, y - 0.012)], 0.014, 0.014, _lit(bark, 0.6))
    fan = "fan" in m["look"]
    count = int(b.kind.integers(8, 11))
    turns = [tau * (i + b.rng.uniform(-0.25, 0.25)) / count for i in range(count)]
    for turn in sorted(turns, key=lambda t: -sin(t)):  # those towards us lie in front
        long = b.rng.uniform(0.46, 0.58) * wide
        x0, y0 = way[-1]
        curve = [(x0 + cos(turn) * long * t, y0 + sin(turn) * long * 0.4 * t + 0.24 * t - 0.42 * t * t * long / 0.5)
                 for t in np.linspace(0, 1, 9).tolist()]
        light = 0.95 - 0.28 * cos(turn) + 0.1 * sin(turn)
        b.limb(curve, 0.03, 0.01, _lit(leaf, light * 0.7))
        for i, (x, y) in enumerate(curve[1:], 1):
            px, py = curve[i - 1]
            along = np.arctan2(y - py, x - px)
            if fan:
                continue
            for side in (-1, 1):
                size = 0.115 - 0.045 * i / 8
                tone = light * (0.9 + 0.2 * (side * cos(along) > 0)) + b.rng.uniform(-0.07, 0.07)
                b.dab(x + cos(along + 0.95 * side) * size * 0.7, y + sin(along + 0.95 * side) * size * 0.7, size, 0.018,
                      along + 0.95 * side, _lit(leaf, tone))
        if fan:
            x, y = curve[4]
            along = np.arctan2(curve[5][1] - y, curve[5][0] - x)
            for part in np.linspace(-1.25, 1.25, 9).tolist():
                size = 0.15 * wide * (1 - 0.25 * abs(part))
                b.dab(x + cos(along + part) * size, y + sin(along + part) * size * 0.85, size, 0.02, along + part,
                      _lit(leaf, light + 0.1 * part + b.rng.uniform(-0.06, 0.06)))


def _dead_tree(b: _Brush, m: dict) -> None:
    bark = _bark_tone(m["accent"] or m["colour"])
    b.shade(0.08, 0.0, 0.26, 0.1, 80)
    stem, turn = b.wander(0, -0.03, pi / 2, 0.62, 0.22, 5)
    parts = [(stem, 0.13, 0.075)]

    def branch(x, y, turn, long, thick, depth):
        points, end = b.wander(x, y, turn, long, 0.35, 4)
        parts.append((points, thick, thick * 0.35))
        if depth:
            for side in (-1, 1):
                at = points[b.rng.integers(2, 5)]
                away = end + side * b.rng.uniform(0.4, 0.9)
                branch(*at, away, long * b.rng.uniform(0.5, 0.7), thick * 0.55, depth - 1)

    for i, side in enumerate(b.rng.permutation([-1, 1, -1, 1]).tolist()):
        at = stem[min(5, 2 + i)]
        branch(*at, pi / 2 + side * b.rng.uniform(0.35, 1.0), b.rng.uniform(0.3, 0.46), 0.06, 2)
    for points, thick, end in parts:
        b.limb(points, thick * 1.1, end * 1.2, _lit(bark, 0.55))
    for points, thick, end in parts:
        b.limb([(x - thick * 0.16, y + 0.004) for x, y in points], thick * 0.6, end * 0.7, _lit(bark, 1.05))


def _cactus(b: _Brush, m: dict) -> None:
    skin = _leaf_tone(m["colour"])
    barrel = "barrel" in m["name"]
    b.shade(0.1, 0.0, 0.3, 0.12)

    def column(points, wide):
        for share, side, tone in ((1, 0, 0.5), (0.86, -0.04, 0.8), (0.55, -0.14, 1.0), (0.2, -0.22, 1.16)):
            flat = [(x + side * wide, y) for x, y in points]
            b.limb(flat, wide * share, wide * share * 0.92, _lit(skin, tone))
            pg.draw.circle(b.sheet, _lit(skin, tone), b.at(*flat[-1]), wide * share * 0.46 * UNIT)
        for rib in (-0.3, -0.1, 0.12, 0.32):
            b.limb([(x + rib * wide, y) for x, y in points], 0.012, 0.012, _lit(skin, 0.62 if rib > -0.2 else 0.8))
        for x, y in points[1:]:
            for rib in (-0.4, -0.2, 0, 0.22, 0.42):
                turn = b.rng.uniform(0.3, 2.8)
                b.dab(x + rib * wide, y + b.rng.uniform(-0.04, 0.04), 0.016, 0.005, turn, _lit(skin, 1.5))

    if barrel:
        for x, r in ((0.24, 0.14), (-0.22, 0.17), (0.02, 0.25))[b.rng.integers(0, 3) :]:
            _dome(b, x, r * 0.8, r, r * 0.95, skin)
            for i in range(-3, 4):  # ribs run from the crown to the ground
                bow = [(x + r * 0.92 * sin(i * 0.45) * sin(t), r * 0.8 + r * 0.95 * cos(t) * (0.9 if t < 1.6 else 1))
                       for t in np.linspace(0.25, 2.7, 9).tolist()]
                b.limb(bow, 0.012, 0.012, _lit(skin, 0.5))
                for px, py in bow[1:-1:2]:
                    b.dab(px, py, 0.016, 0.005, b.rng.uniform(0.3, 2.8), _lit(skin, 1.45))
        return
    height = b.rng.uniform(0.85, 1.05)
    for side in b.rng.permutation([-1, 1])[: b.rng.integers(1, 3)].tolist():
        low, tall = b.rng.uniform(0.25, 0.45), b.rng.uniform(0.25, 0.42)
        arm = ((0.08, 0), (0.2, 0.02), (0.27, 0.1), (0.28, tall))
        column([(side * x, low + y) for x, y in arm], 0.13)
    column([(0, 0), (0, height * 0.35), (0, height * 0.7), (0, height)], 0.2)


def _dome(b: _Brush, x: float, y: float, wide: float, high: float, colour, spots=None, sag: float = 0.25) -> None:
    """A mushroom's cap, seen a little from above."""
    for i in range(9):
        share = 1 - i / 9
        cx, cy = x - wide * 0.22 * (1 - share), y + high * 0.3 * (1 - share)
        box = pg.Rect(0, 0, 2 * wide * share * UNIT, 2 * high * share * UNIT)
        box.center = b.at(cx, cy)
        pg.draw.ellipse(b.sheet, _lit(colour, 0.6 + 0.5 * (1 - share) ** 0.8), box)
    for _ in range(int(wide * wide * 420)):  # it is neither smooth nor clean
        turn, far = b.rng.random() * tau, b.rng.random() ** 0.5 * 0.95
        px, py = cos(turn) * far, sin(turn) * far
        tone = 0.88 + 0.2 * (0.7 * py - 0.5 * px) + b.rng.uniform(-0.1, 0.07)
        b.dab(x + px * wide, y + py * high, 0.05, 0.02, turn, _lit(colour, tone))
    if spots:
        for _ in range(int(5 + wide * 22)):
            turn, far = b.rng.random() * tau, b.rng.random() ** 0.6 * 0.82
            tone = 0.9 - 0.2 * cos(turn) * far
            b.dab(x + cos(turn) * far * wide, y + sin(turn) * far * high, 0.02 + 0.03 * wide * b.rng.random(),
                  (0.014 + 0.02 * wide * b.rng.random()) * 0.8, 0.1, _lit(spots, tone))


def _giant_fungus(b: _Brush, m: dict) -> None:
    cap = _leaf_tone(m["colour"])
    stalk = toned(m["accent"] or (190, 180, 160), 108, 0.35)
    b.shade(0.1, 0.0, 0.42, 0.16)
    lean = b.rng.uniform(-0.07, 0.07)
    way = [(0, -0.02), (lean * 0.2, 0.25), (lean, 0.62)]
    b.limb(way, 0.26, 0.15, _lit(stalk, 0.55))
    b.limb([(x - 0.03, y) for x, y in way], 0.17, 0.09, _lit(stalk, 0.95))
    for i in range(6):
        low, high = b.rng.uniform(-0.08, 0.07), b.rng.uniform(-0.06, 0.05)
        b.limb([(low, 0.02 + i * 0.07), (high, 0.14 + i * 0.07)], 0.012, 0.006, _lit(stalk, 0.7))
    look = m["look"]
    wide, high = (0.55, 0.2) if "flat" in look else (0.44, 0.33) if "domed" in look else (0.5, 0.26)
    wide *= b.rng.uniform(0.9, 1.08)
    y = 0.7
    gills = pg.Rect(0, 0, 1.92 * wide * UNIT, 1.5 * high * UNIT)
    gills.center = b.at(lean, y - high * 0.5)
    pg.draw.ellipse(b.sheet, _lit(stalk, 0.42), gills)
    if "drooping" in look:
        for i in range(17):
            x = lean + wide * (i / 8 - 1) * 0.97
            fall = b.rng.uniform(0.1, 0.24) * (1 - 0.4 * abs(i / 8 - 1))
            b.limb([(x, y), (x + 0.01, y - fall)], 0.05, 0.015, _lit(cap, 0.62))
    spots = toned(m["accent"], 128, 0.4) if m["accent"] and b.kind.random() < 0.7 else None
    _dome(b, lean, y, wide, high, cap, spots)
    for i in range(26):  # its rim is not quite round
        turn = -pi * (i + b.rng.random()) / 26
        b.dab(lean + cos(turn) * wide * 0.98, y + sin(turn) * high * 0.97, 0.04, 0.018, b.rng.uniform(-0.4, 0.4),
              _lit(cap, 0.62 - 0.1 * cos(turn)))


# ---- lesser plants -----------------------------------------------------------


def _shrub(b: _Brush, m: dict) -> None:
    leaf = _leaf_tone(m["colour"])
    b.shade(0.06, 0.02, 0.4, 0.17, 90)
    count = int(b.kind.integers(4, 7))
    blobs = [(b.rng.uniform(-0.25, 0.25), b.rng.uniform(0.1, 0.3), b.rng.uniform(0.13, 0.2)) for _ in range(count)]
    blobs.append((0, 0.2, 0.22))
    blobs.sort(key=lambda blob: -blob[1])
    b.leaves(blobs, leaf, float(b.kind.uniform(0.028, 0.046)), float(b.kind.uniform(0.3, 0.7)))
    if m["accent"]:
        berry = toned(m["accent"], 40 + 0.6 * brightness(m["accent"]), 0.75)
        for _ in range(int(b.kind.integers(6, 15))):
            x, y, r = blobs[b.rng.integers(len(blobs))]
            turn, far = b.rng.random() * tau, r * 0.85 * b.rng.random() ** 0.5
            b.dab(x + cos(turn) * far, y + sin(turn) * far, 0.02, 0.016, 0, _lit(berry, b.rng.uniform(0.75, 1.1)))


def _thorns(b: _Brush, m: dict) -> None:
    stem = _leaf_tone(m["colour"])
    b.shade(0.05, 0.03, 0.42, 0.18, 95)
    canes = []
    for _ in range(int(b.kind.integers(9, 13))):
        x, side = b.rng.uniform(-0.36, 0.36), b.rng.choice([-1, 1])
        long, tall = b.rng.uniform(0.25, 0.55), b.rng.uniform(0.22, 0.5)
        y = b.rng.uniform(-0.12, 0.12)
        canes.append([(x + side * long * t - side * long * 0.5, y + tall * 4 * t * (1 - t) * (1 - 0.25 * t))
                      for t in np.linspace(0, 1, 11).tolist()])
    for i, cane in enumerate(canes):
        tone = 0.5 + 0.62 * i / len(canes)
        b.limb(cane, 0.036, 0.016, _lit(stem, tone))
        for j in range(1, 10):
            (x, y), (nx, ny) = cane[j], cane[j + 1]
            turn = np.arctan2(ny - y, nx - x) + (1.3 if j % 2 else -1.3)
            b.limb([(x, y), (x + cos(turn) * 0.085, y + sin(turn) * 0.085)], 0.024, 0.003, _lit(stem, tone * 1.3))
        if i % 2:
            x, y = cane[6]
            b.dab(x, y, 0.045, 0.022, b.rng.uniform(0, 3), _lit(stem, tone * 0.85))


def _fern(b: _Brush, m: dict) -> None:
    leaf = _leaf_tone(m["colour"])
    b.shade(0.04, 0.04, 0.34, 0.15, 70)
    broad, curling = "broad" in m["look"], "curling" in m["look"]
    count = int(b.kind.integers(7, 10))
    turns = [tau * (i + b.rng.uniform(-0.3, 0.3)) / count for i in range(count)]
    for turn in sorted(turns, key=lambda t: -sin(t)):
        long = b.rng.uniform(0.32, 0.44)
        curve = [(cos(turn) * long * t, 0.1 + sin(turn) * long * 0.6 * t + 0.32 * t - 0.3 * t * t)
                 for t in np.linspace(0, 1, 11).tolist()]
        light = 0.9 - 0.25 * cos(turn) + 0.12 * sin(turn)
        b.limb(curve, 0.018, 0.006, _lit(leaf, light * 0.65))
        for i in range(1, 11):
            (px, py), (x, y) = curve[i - 1], curve[i]
            along = np.arctan2(y - py, x - px)
            size = (0.085 if broad else 0.062) * sin(pi * (0.12 + 0.86 * i / 11)) + 0.008
            for side in (-1, 1):
                away, tone = along + side * 1.15, light + 0.12 * side * (1 if cos(turn) > 0 else -1)
                b.dab(x + cos(away) * size * 0.8, y + sin(away) * size * 0.8, size, 0.02 if broad else 0.013,
                      along + side, _lit(leaf, tone))
        if curling:
            x, y = curve[-1]
            pg.draw.circle(b.sheet, _lit(leaf, light * 1.1), b.at(x, y - 0.01), 0.034 * UNIT, round(0.014 * UNIT))


def _tall_grass(b: _Brush, m: dict) -> None:
    leaf = _leaf_tone(m["colour"])
    b.shade(0.0, 0.05, 0.46, 0.22, 90)
    reeds = any(word in m["name"] for word in ("reed", "cane", "rush"))
    wide = float(b.kind.uniform(0.026, 0.042))
    blades = sorted(((b.rng.uniform(-0.46, 0.46), b.rng.uniform(-0.34, 0.4)) for _ in range(84)), key=lambda p: -p[1])
    for i, (x, y) in enumerate(blades):
        tall, lean = b.rng.uniform(0.4, 0.62), b.rng.uniform(-0.16, 0.2)
        tone = 0.55 + 0.4 * i / len(blades) + b.rng.uniform(-0.12, 0.14)
        way = [(x + lean * t * t, y + tall * t) for t in (0, 0.35, 0.7, 1)]
        b.limb(way, wide, 0.006, _lit(leaf, tone))
        if reeds and i % 5 == 0:
            head = _lit(toned((124, 96, 66), 82), tone + 0.15)
            b.dab(way[-1][0], way[-1][1] - 0.05, 0.075, 0.021, pi / 2 - lean, head)


def _flower(b: _Brush, m: dict) -> None:
    leaf = _leaf_tone(m["colour"])
    petal = toned(m["accent"] or (210, 200, 160), 48 + 0.6 * brightness(m["accent"] or (210, 200, 160)), 0.78)
    look = m["look"]
    nodding, large = "nodding" in look, "large" in look
    size = 0.07 if large else 0.055 if nodding else 0.042
    b.shade(0.02, 0.06, 0.3, 0.14, 50)
    for _ in range(26):
        x, y = b.rng.uniform(-0.3, 0.3), b.rng.uniform(-0.12, 0.2)
        b.dab(x, y + 0.05, 0.07, 0.016, pi / 2 + b.rng.uniform(-0.8, 0.8), _lit(leaf, b.rng.uniform(0.6, 1.0)))
    count = int(b.kind.integers(3, 6)) + (0 if large else 3)
    petals = int(b.kind.integers(4, 7))
    heads = sorted(((b.rng.uniform(-0.32, 0.32), b.rng.uniform(-0.1, 0.24)) for _ in range(count)), key=lambda p: -p[1])
    for x, y in heads:
        tall, lean = b.rng.uniform(0.16, 0.28), b.rng.uniform(-0.07, 0.07)
        b.limb([(x, y), (x + lean * 0.4, y + tall * 0.6), (x + lean, y + tall)], 0.02, 0.012, _lit(leaf, 0.75))
        x, y, tone = x + lean, y + tall, b.rng.uniform(0.84, 1.06)
        if nodding:
            for i in (-1, 0, 1):
                b.dab(x + i * 0.024, y - 0.035, size * 0.9, 0.022, -pi / 2 + i * 0.35, _lit(petal, tone - 0.12 * i))
            continue
        turn = b.rng.random() * tau
        for i in range(petals):
            a = turn + i * tau / petals
            b.dab(x + cos(a) * size * 0.75, y + sin(a) * size * 0.6, size * 0.75, size * 0.4, a,
                  _lit(petal, tone - 0.13 * cos(a) + 0.07 * sin(a)))
        b.dab(x, y, size * 0.32, size * 0.26, 0, _lit(petal, 0.55))


def _fungus(b: _Brush, m: dict) -> None:
    cap = _leaf_tone(m["colour"])
    stalk = toned(m["accent"] or (200, 190, 170), 122, 0.4)
    look = m["look"]
    b.shade(0.04, 0.04, 0.32, 0.14, 55)
    if "ring" in look:
        places = [(cos(turn) * 0.27 * far, 0.05 + sin(turn) * 0.18 * far)
                 for turn, far in zip(b.rng.random(9) * tau, b.rng.uniform(0.8, 1.2, 9), strict=True)]
    elif "cluster" in look:
        places = [(b.rng.normal(0, 0.11), b.rng.uniform(-0.05, 0.13)) for _ in range(8)]
    else:
        places = [(b.rng.uniform(-0.36, 0.36), b.rng.uniform(-0.18, 0.28)) for _ in range(6)]
    wide = float(b.kind.uniform(0.85, 1.25))
    puff = "puffball" in m["name"]
    for x, y in sorted(places, key=lambda p: -p[1]):
        r, tall = b.rng.uniform(0.06, 0.1) * wide, b.rng.uniform(0.07, 0.15)
        b.shade(x + 0.03, y, r, r * 0.5, 80)
        if puff:
            _dome(b, x, y + r * 0.7, r, r * 0.85, cap, stalk)
            continue
        b.limb([(x, y), (x, y + tall)], 0.052, 0.036, _lit(stalk, 0.6))
        b.limb([(x - 0.008, y), (x - 0.008, y + tall)], 0.03, 0.022, stalk)
        spots = stalk if b.rng.random() < 0.5 else None
        _dome(b, x, y + tall + r * 0.15, r, r * (0.62 if wide > 1 else 0.85), cap, spots)


# ---- stones ------------------------------------------------------------------


def _crystal(b: _Brush, m: dict) -> None:
    """Many-sided shards; one side in the light, one in the shade."""
    stone = toned(m["colour"], 58 + 0.5 * brightness(m["colour"]), 0.95)
    b.shade(0.08, 0.02, 0.42, 0.17)
    square = "salt" in m["name"]
    shards = []
    for _ in range(int(b.kind.integers(6, 9))):
        x = b.rng.uniform(-0.3, 0.3)
        y = b.rng.uniform(-0.1, 0.16)
        tall = b.rng.uniform(0.3, 0.8) * (1 - abs(x) * 1.2) * (0.55 if square else 1)
        lean = x * b.rng.uniform(0.6, 1.3) + b.rng.uniform(-0.06, 0.06)
        shards.append((y, x, tall, lean, b.rng.uniform(0.09, 0.15)))
    for y, x, tall, lean, wide in sorted(shards, reverse=True):
        if square:
            wide *= 1.7
            lean *= 0.15
        half, tip = wide / 2, wide * (0.25 if square else 0.9)
        shift = b.rng.uniform(-0.25, 0.15) * wide
        base = [(x - half, y), (x + shift, y - 0.04), (x + half, y)]
        up = [(px + lean, py + tall) for px, py in base]
        top = (x + lean * 1.2 + shift * 0.3, y + tall + tip)

        def face(points, tone):
            pg.draw.polygon(b.sheet, _lit(stone, tone), [b.at(*p) for p in points])

        face([base[0], base[1], up[1], up[0]], 1.0)
        face([base[1], base[2], up[2], up[1]], 0.6)
        face([up[0], up[1], top], 1.2)
        face([up[1], up[2], top], 0.78)
        b.limb([base[1], up[1], top], 0.009, 0.007, _lit(stone, 1.3))
        for _ in range(3):
            py = b.rng.uniform(0.1, 0.8) * tall
            px = x - half * 0.6 + lean * py / tall
            b.limb([(px, y + py), (px + half * 0.5, y + py + 0.05)], 0.008, 0.003, _lit(stone, 0.82))


def _portal(b: _Brush, m: dict) -> None:
    """Standing stones around a pale light."""
    pale = toned(m["colour"], 190, 0.3)
    y0 = 0.08
    for i in range(18):  # light on the ground, stronger towards the middle
        share = 1 - i / 18
        layer = pg.Surface((W, H), pg.SRCALPHA)
        box = pg.Rect(0, 0, 1.3 * share * UNIT, 0.92 * share * UNIT)
        box.center = b.at(0, y0)
        pg.draw.ellipse(layer, (*pale, 4 + i), box)
        b.sheet.blit(layer, (0, 0))
    stones, stone = 9, toned((128, 126, 134), 112, 1.0)
    for i in sorted(range(stones), key=lambda i: -sin(tau * i / stones + 0.35)):
        turn = tau * i / stones + 0.35 + b.rng.uniform(-0.08, 0.08)
        x, y = cos(turn) * 0.62, y0 + sin(turn) * 0.43
        tall, half = b.rng.uniform(0.2, 0.33), b.rng.uniform(0.065, 0.09)
        b.shade(x + 0.04, y - 0.01, 0.12, 0.05, 110)
        lean = b.rng.uniform(-0.03, 0.03)
        outline = [(x - half, y - 0.03), (x - half * 0.8 + lean, y + tall * 0.9), (x - half * 0.1 + lean, y + tall),
                   (x + half * 0.8 + lean, y + tall * 0.82), (x + half, y - 0.02)]
        pg.draw.polygon(b.sheet, _lit(stone, 0.55), [b.at(*p) for p in outline])
        light = [(px - half * 0.18, py) for px, py in outline[:3]]
        light += [(x + lean, y + tall * 0.9), (x + half * 0.2, y - 0.03)]
        pg.draw.polygon(b.sheet, stone, [b.at(*p) for p in light])
        # The inner side catches the light.
        inner = x - half * 0.8 * np.sign(cos(turn)) if abs(cos(turn)) > 0.3 else x
        if sin(turn) > -0.3:
            b.limb([(inner, y - 0.02), (inner, y + tall * 0.7)], 0.035, 0.012, _lit(pale, 0.85))
        for _ in range(3):
            px, py = x + b.rng.uniform(-0.6, 0.4) * half, y + b.rng.uniform(0.1, 0.7) * tall
            b.dab(px, py, 0.02, 0.008, b.rng.uniform(0.5, 2.6), _lit(stone, 0.75))


_DRAW = {
    "broadleaf": _broadleaf, "conifer": _conifer, "palm": _palm, "dead tree": _dead_tree, "cactus": _cactus,
    "giant fungus": _giant_fungus, "shrub": _shrub, "thorns": _thorns, "fern": _fern, "tall grass": _tall_grass,
    "flower": _flower, "fungus": _fungus, "crystal": _crystal, "portal": _portal,
}
STANDING = frozenset(_DRAW)  # forms that are drawn on top of a ground


def key_of(material: dict) -> tuple:
    """All that decides how a material looks."""
    accent = material.get("accent")
    return (material["name"], material["form"], tuple(material["colour"]), tuple(accent) if accent else None,
            material.get("look", ""))


@lru_cache(maxsize=160)
def _large(key: tuple, shape: int) -> pg.Surface:
    name, form, colour, accent, look = key
    brush = _Brush(name, shape)
    _DRAW[form](brush, {"name": name, "colour": colour, "accent": accent, "look": look})
    return brush.sheet


@lru_cache(maxsize=2048)
def picture(key: tuple, shape: int, size: int) -> pg.Surface:
    """A plant for cells of this size, WIDE x HIGH cells large. Shapes from SHAPES on are mirrored."""
    sheet = _large(key, shape % SHAPES)
    small = pg.transform.smoothscale(sheet, (WIDE * size, HIGH * size))
    return pg.transform.flip(small, True, False) if shape >= SHAPES else small


@lru_cache(maxsize=512)
def icon(key: tuple, size: int) -> pg.Surface:
    """The plant by itself, as large as fits a square."""
    sheet = _large(key, 0)
    box = sheet.get_bounding_rect(min_alpha=90)
    side = max(box.size)
    whole = pg.Surface((side, side), pg.SRCALPHA)
    whole.blit(sheet, ((side - box.width) // 2, side - box.height), box)
    return pg.transform.smoothscale(whole, (size, size))


def undergrowth(colour: Colour) -> Colour:
    """Earth under plants that stand too thick to show what they grow on."""
    return tuple((3 * a + 2 * b) // 5 for a, b in zip((70, 58, 44), colour, strict=True))


def forget() -> None:
    _large.cache_clear()
    picture.cache_clear()
    icon.cache_clear()

