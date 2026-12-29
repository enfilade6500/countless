"""Whoever and whatever is on the land: creatures, the player, things lying about, and work in hand.

Creatures are letters on a soft shadow. Nothing that matters is told by colour alone.
"""

from functools import lru_cache

import numpy as np
import pygame as pg

from . import heaps
from .ink import DIM, GOOD, WHITE, in_middle, meter
from .plants import FOOT, HIGH, WIDE
from .textures import brightness, toned
from .tiles import BACKGROUND

HUNTING = (236, 122, 84)
FLEEING = (150, 176, 196)
SMALLEST = 15  # pixels across for a creature, however small the cells, so that it can be found and read


@lru_cache(maxsize=64)
def _shadow(side: int, dark: int) -> pg.Surface:
    """A round shadow that fades out at its edge, `side` pixels across."""
    y, x = np.mgrid[0:side, 0:side].astype(np.float32) + 0.5
    far = np.hypot(x - side / 2, y - side / 2) / (side / 2)
    image = pg.Surface((side, side), pg.SRCALPHA)
    image.fill(BACKGROUND)
    alpha = pg.surfarray.pixels_alpha(image)
    alpha[:] = (dark * np.clip((1 - far) * 2.6, 0, 1)).astype(np.uint8)
    del alpha
    return image


def ink_of(colour: tuple[int, int, int]) -> tuple[int, int, int]:
    """A creature's own colour, light enough to read on its shadow."""
    return toned(colour, 150 + 0.25 * brightness(colour), 0.6)


def _at_least(rect: pg.Rect, side: int) -> pg.Rect:
    if rect.width >= side:
        return rect
    large = pg.Rect(0, 0, side, side)
    large.center = rect.center
    return large


def creature(surface, rect: pg.Rect, creature: dict) -> None:
    """A letter on a soft shadow. Hunting you: with "!". Fleeing: with ">>". Unaware: neither."""
    rect = _at_least(rect, SMALLEST)
    size, mood = rect.width, creature["mood"]
    side = round(size * 1.2)
    surface.blit(_shadow(side, 190), (rect.centerx - side // 2, rect.centery - side // 2))
    in_middle(surface, creature["glyph"], rect, round(size * 1.12), ink_of(creature["colour"]))
    if mood == "hunting":
        _badge(surface, "!", rect.right - size // 12, rect.top + size // 5, size, HUNTING)
    elif mood == "fleeing":
        _badge(surface, ">>", rect.right - size // 6, rect.top + size // 8, size, FLEEING)
    if creature["hp"] < creature["max_hp"]:
        thick = max(2, size // 11)
        meter(surface, pg.Rect(rect.x + 2, rect.bottom - thick, size - 4, thick), creature["hp"] / creature["max_hp"],
              GOOD)


def _badge(surface, text: str, x: int, y: int, size: int, color) -> None:
    """A small sign beside a creature, with a dark edge to be read on any ground."""
    small = max(13, size * 7 // 8)
    box = pg.Rect(0, 0, 0, 0)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        box.center = x + dx, y + dy
        in_middle(surface, text, box, small, BACKGROUND)
    box.center = x, y
    in_middle(surface, text, box, small, color)


def player(surface, rect: pg.Rect, alive: bool) -> None:
    rect = _at_least(rect, SMALLEST + 2)
    size = rect.width
    side = round(size * 1.14)
    surface.blit(_shadow(side, 225), (rect.centerx - side // 2, rect.centery - side // 2))
    if alive:
        pg.draw.circle(surface, (186, 178, 158), rect.center, size * 0.5, max(1, size // 18))
    in_middle(surface, "@" if alive else "%", rect, round(size * 0.98), WHITE if alive else DIM)


def pile(surface, rect: pg.Rect, items: list[dict]) -> None:
    """What lies in a cell: a heap of each of the first few things, the largest at the back."""
    size = max(rect.width, heaps.SMALLEST)
    most = sorted(items, key=lambda item: -item["count"])[:3]
    places = {1: ((0, 0),), 2: ((-0.17, -0.08), (0.17, 0.1)), 3: ((-0.2, -0.05), (0.21, -0.02), (0, 0.16))}[len(most)]
    grown = round(size * (1.3 if len(most) == 1 else 1))
    for item, (dx, dy) in zip(most, places, strict=True):
        image = heaps.picture(*heaps.look_of(item), heaps.amount(item["count"]), grown)
        surface.blit(image, (rect.centerx + dx * size - WIDE * grown / 2,
                             rect.centery + (dy + 0.24) * size - (HIGH - FOOT) * grown))


def work(surface, rect: pg.Rect, share: float | None) -> None:
    """How far a job has come, as a thin line under its cell. None: begun, and left for now."""
    thick = max(2, rect.width // 9)
    bar = pg.Rect(rect.x + 1, rect.bottom - thick, rect.width - 2, thick)
    pg.draw.rect(surface, BACKGROUND, bar.inflate(2, 2))
    if share is None:
        for x in range(bar.x, bar.right, 2 * thick):
            surface.fill(DIM, pg.Rect(x, bar.y, thick, thick).clip(bar))
    else:
        surface.fill((206, 194, 164), (bar.x, bar.y, max(1, round(bar.width * min(1, share))), thick))


def forget() -> None:
    _shadow.cache_clear()
    heaps.forget()
