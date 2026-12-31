"""Colours held within limits, and a square to draw one picture on.

Every picture fills one cell and is made from the thing's own properties alone,
so it is the same wherever the thing is.
"""

from collections.abc import Iterable
from math import cos, sin, tau
from zlib import crc32

import numpy as np
import pygame as pg

SIDE = 128  # pixels while drawing; making it smaller afterwards smooths the edges

Colour = tuple[int, int, int]
Point = tuple[float, float]


def seed_of(*parts) -> int:
    """The same number for the same words, in every run."""
    # Checksums of names that are alike are alike too, so they are stirred.
    mixed = crc32(repr(parts).encode())
    mixed = (mixed ^ mixed >> 15) * 0x2C1B3C6D & 0xFFFFFFFF
    mixed = (mixed ^ mixed >> 12) * 0x297A2D39 & 0xFFFFFFFF
    return mixed ^ mixed >> 15


# ---- colours -----------------------------------------------------------------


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


def lit(colour: Colour, share: float) -> Colour:
    return tuple(max(0, min(255, round(c * share))) for c in colour)


def ground_tone(colour: Colour) -> Colour:
    """Ground keeps its hue and its place between dark and light, but stays below rock and what stands about."""
    light = brightness(colour)
    # Snow must still look like snow, so the brightest grounds are held back less.
    return toned(colour, min(152, 34 + 0.5 * light + 0.4 * max(0.0, light - 160)), 0.9)


def rock_tone(colour: Colour) -> Colour:
    return toned(colour, 56 + 0.6 * brightness(colour), 0.75)


def leaf_tone(colour: Colour) -> Colour:
    return toned(colour, 62 + 0.62 * brightness(colour), 0.95)


def bark_tone(colour: Colour) -> Colour:
    return toned(colour, 50 + 0.6 * brightness(colour), 0.85)


# ---- drawing -----------------------------------------------------------------


class Canvas:
    """A square from (0, 0) at the top left to (1, 1). What sticks out is cut off."""

    def __init__(self, colour: Colour | None = None):
        self.sheet = pg.Surface((SIDE, SIDE), pg.SRCALPHA)
        if colour:
            self.sheet.fill(colour)

    def area(self, colour: Colour, points: Iterable[Point]) -> None:
        pg.draw.polygon(self.sheet, colour, [(x * SIDE, y * SIDE) for x, y in points])

    def box(self, colour: Colour, x: float, y: float, wide: float, high: float) -> None:
        self.area(colour, [(x, y), (x + wide, y), (x + wide, y + high), (x, y + high)])

    def oval(self, colour: Colour, x: float, y: float, wide: float, high: float | None = None, ring: float = 0) -> None:
        """Around (x, y), `wide` and `high` to each side. With `ring`, only a rim that thick."""
        high = wide if high is None else high
        rect = pg.Rect(round((x - wide) * SIDE), round((y - high) * SIDE), round(2 * wide * SIDE),
                       round(2 * high * SIDE))
        pg.draw.ellipse(self.sheet, colour, rect, round(ring * SIDE))

    def line(self, colour: Colour, points: Iterable[Point], thick: float) -> None:
        """Through these points, with round ends and corners."""
        dots = [pg.Vector2(x * SIDE, y * SIDE) for x, y in points]
        half = thick * SIDE / 2
        for a, b in zip(dots, dots[1:], strict=False):
            side = pg.Vector2(a.y - b.y, b.x - a.x)
            if side.length():
                side.scale_to_length(half)
                pg.draw.polygon(self.sheet, colour, [a + side, b + side, b - side, a - side])
        for dot in dots:
            pg.draw.circle(self.sheet, colour, dot, half)

    def leaf(self, colour: Colour, x: float, y: float, long: float, wide: float, turn: float) -> None:
        """Pointed at both ends, starting at (x, y). A turn of 0 is to the right, a quarter of a circle is up."""
        ax, ay, bx, by = cos(turn) * long, -sin(turn) * long, sin(turn) * wide / 2, cos(turn) * wide / 2
        self.area(colour, [(x, y), (x + ax * 0.35 + bx, y + ay * 0.35 + by), (x + ax * 0.7 + bx * 0.8,
                  y + ay * 0.7 + by * 0.8), (x + ax, y + ay), (x + ax * 0.7 - bx * 0.8, y + ay * 0.7 - by * 0.8),
                  (x + ax * 0.35 - bx, y + ay * 0.35 - by)])

    def stone(self, colour: Colour, x: float, y: float, wide: float, high: float, turn: float = 0.3,
              corners: int = 6) -> None:
        """A lump around (x, y) with a dark lower side and a light top."""
        rim = [(cos(turn + i * tau / corners), sin(turn + i * tau / corners)) for i in range(corners)]
        self.area(lit(colour, 0.5), [(x + a * wide, y + b * high + 0.03) for a, b in rim])
        self.area(lit(colour, 0.85), [(x + a * wide, y + b * high) for a, b in rim])
        self.area(lit(colour, 1.15), [(x + (a * 0.62 - 0.16) * wide, y + (b * 0.62 - 0.2) * high) for a, b in rim])

    def pixels(self, size: int) -> np.ndarray:
        """The finished picture, on whatever it was filled with, as rows of red, green and blue."""
        small = pg.transform.smoothscale(self.sheet, (size, size))
        return pg.surfarray.array3d(small).transpose(1, 0, 2)
