"""Whoever and whatever is on the land: creatures, the player, things lying about, and work in hand.

Creatures are letters on a dark square. Nothing that matters is told by colour alone.
"""

import pygame as pg

from . import heaps
from .canvas import brightness, toned
from .ink import DIM, GOOD, WHITE, in_middle, meter
from .tiles import BACKGROUND

HUNTING = (236, 122, 84)
FLEEING = (150, 176, 196)
SMALLEST = 15  # pixels across for a creature, however small the cells, so that it can be found and read


def _plate(surface, rect: pg.Rect) -> None:
    """The dark square under every creature, so that its letter looks the same on any ground."""
    surface.fill(BACKGROUND, rect)


def ink_of(colour: tuple[int, int, int]) -> tuple[int, int, int]:
    """A creature's own colour, light enough to read on its dark square."""
    return toned(colour, 150 + 0.25 * brightness(colour), 0.6)


def _at_least(rect: pg.Rect, side: int) -> pg.Rect:
    if rect.width >= side:
        return rect
    large = pg.Rect(0, 0, side, side)
    large.center = rect.center
    return large


def creature(surface, rect: pg.Rect, creature: dict) -> None:
    """A letter on a dark square. Hunting you: with "!". Fleeing: with ">>". Unaware: neither."""
    rect = _at_least(rect, SMALLEST)
    size, mood = rect.width, creature["mood"]
    _plate(surface, rect)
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
    _plate(surface, rect)
    if alive:
        pg.draw.rect(surface, (214, 204, 178), rect, max(1, size // 14))
    in_middle(surface, "@" if alive else "%", rect, round(size * 0.98), WHITE if alive else DIM)


def pile(surface, rect: pg.Rect, items: list[dict]) -> None:
    """The thing there is most of, and a folded corner if there are others."""
    rect = _at_least(rect, heaps.SMALLEST)
    top = max(items, key=lambda item: item["count"])
    surface.blit(heaps.picture(*heaps.look_of(top), rect.width, len(items) > 1), rect)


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
    heaps.forget()
