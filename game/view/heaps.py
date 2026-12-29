"""Things lying about: small heaps of logs, stones, earth, or bundles of what was picked."""

from functools import lru_cache
from math import cos, pi, sin, tau

import pygame as pg

from . import textures
from .plants import HIGH, UNIT, WIDE, _bark_tone, _Brush, _leaf_tone, _lit
from .textures import Colour

SMALLEST = 13  # pixels to a cell; drawn smaller, a heap would be lost on the ground


def amount(count: int) -> int:
    """Heaps come in three sizes."""
    return 0 if count < 3 else 1 if count < 9 else 2


def look_of(item: dict) -> tuple[str, Colour, Colour | None]:
    accent = item["accent"]
    return item["form"], tuple(item["colour"]), tuple(accent) if accent else None


@lru_cache(maxsize=256)
def picture(form: str, colour: Colour, accent: Colour | None, much: int, size: int) -> pg.Surface:
    """A heap for cells of this size, on a sheet like that of a plant."""
    brush = _Brush(form, much)
    brush.shade(0.03, 0.12, 0.3 + 0.06 * much, 0.15 + 0.02 * much, 95)
    _SHAPES.get(form, _bundle)(brush, colour, accent, much)
    return pg.transform.smoothscale(brush.sheet, (WIDE * size, HIGH * size))


@lru_cache(maxsize=256)
def icon(form: str, colour: Colour, accent: Colour | None, much: int, size: int) -> pg.Surface:
    """The heap by itself, as large as fits a square."""
    sheet = picture(form, colour, accent, much, UNIT)
    box = sheet.get_bounding_rect(min_alpha=90)
    side = max(box.size)
    whole = pg.Surface((side, side), pg.SRCALPHA)
    whole.blit(sheet, ((side - box.width) // 2, (side - box.height) // 2), box)
    return pg.transform.smoothscale(whole, (size, size))


def _logs(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    """Cut lengths, lying side by side, their pale ends towards us."""
    bark = _bark_tone(accent or (104, 84, 64))
    wood = textures.toned((176, 146, 106), 122, 0.8)
    rows = ((1, 2), (2, 3), (1, 2, 3))[much]
    thick = 0.125
    for level, count in enumerate(rows):  # from the top one down, so that the lower lie in front
        y = 0.05 + (len(rows) - 1 - level) * thick * 0.95
        for i in range(count):
            x = (i - (count - 1) / 2) * thick * 1.9 - 0.08 + b.rng.uniform(-0.012, 0.012)
            tone = b.rng.uniform(0.82, 1.08)
            b.limb([(x + 0.02, y), (x + 0.24, y + 0.16)], thick * 1.75, thick * 1.6, _lit(bark, tone * 0.6))
            b.limb([(x, y + 0.02), (x + 0.21, y + 0.18)], thick * 1.0, thick * 0.9, _lit(bark, tone))
            for r, light in ((0.115, 0.55), (0.1, tone), (0.06, tone * 0.86), (0.035, tone)):
                pg.draw.circle(b.sheet, _lit(wood, light), b.at(x, y), r * UNIT)


def _stones(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    stone = textures.rock_tone(colour)
    places = [(-0.17, 0.05, 0.13), (0.12, 0.03, 0.15), (-0.02, 0.16, 0.12), (0.26, 0.12, 0.1), (-0.3, 0.12, 0.1),
              (0.1, 0.24, 0.11), (-0.13, 0.26, 0.09), (0.02, 0.34, 0.08)][: (3, 5, 8)[much]]
    for x, y, r in sorted(places, key=lambda place: -place[1]):
        turn, corners = b.rng.random() * tau, 7
        rim = [(x + cos(turn + i * tau / corners) * r * b.rng.uniform(0.85, 1.12),
                y + r * 0.5 + sin(turn + i * tau / corners) * r * 0.78) for i in range(corners)]
        tone = b.rng.uniform(0.85, 1.05)
        pg.draw.polygon(b.sheet, _lit(stone, tone * 0.5), [b.at(px, py - 0.015) for px, py in rim])
        pg.draw.polygon(b.sheet, _lit(stone, tone * 0.78), [b.at(*p) for p in rim])
        face = [(x + (px - x) * 0.72 - r * 0.16, y + r * 0.5 + (py - y - r * 0.5) * 0.66 + r * 0.2) for px, py in rim]
        pg.draw.polygon(b.sheet, _lit(stone, tone * 1.12), [b.at(*p) for p in face])


def _shards(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    stone = textures.toned(colour, 58 + 0.5 * textures.brightness(colour), 0.95)
    for _ in range((4, 7, 11)[much]):
        x, y = b.rng.uniform(-0.24, 0.24), b.rng.uniform(0, 0.2)
        turn, long = b.rng.uniform(0.1, pi - 0.1), b.rng.uniform(0.1, 0.17)
        b.dab(x, y + 0.03, long, 0.05, turn, _lit(stone, 0.6))
        b.dab(x - 0.012, y + 0.045, long * 0.85, 0.024, turn, _lit(stone, b.rng.uniform(0.95, 1.25)))


def _mound(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    """Loose earth, with a few lumps."""
    earth = textures.toned(textures.ground_tone(colour), textures.brightness(textures.ground_tone(colour)) * 1.25)
    wide, high = 0.24 + 0.05 * much, 0.2 + 0.06 * much
    for i in range(320):
        far = (i / 320) ** 0.5
        turn = b.rng.random() * tau
        x, y = cos(turn) * wide * far, 0.03 + (1 - far ** 1.5) * high + sin(turn) * 0.1 * far
        tone = 0.95 - 0.34 * cos(turn) * far + b.rng.uniform(-0.14, 0.14)
        b.dab(x, y, 0.045, 0.03, b.rng.random() * pi, _lit(earth, tone))


def _rubble(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    _mound(b, colour, accent, much)
    stone = textures.rock_tone(colour)
    for _ in range(5 + 3 * much):
        x, y = b.rng.uniform(-0.2, 0.2), b.rng.uniform(0, 0.16)
        b.dab(x, y, 0.06, 0.045, b.rng.random() * pi, _lit(stone, 0.6))
        b.dab(x - 0.01, y + 0.012, 0.045, 0.03, b.rng.random() * pi, _lit(stone, b.rng.uniform(0.9, 1.1)))


def _bundle(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    """Stems laid together and tied."""
    leaf = _leaf_tone(colour)
    tint = textures.toned(accent, 48 + 0.6 * textures.brightness(accent), 0.78) if accent else leaf
    for bunch in range(much, -1, -1):
        cx, cy, lean = 0.1 * (bunch % 2) - 0.05 * much, 0.08 + 0.1 * bunch, 0.45 + 0.3 * (bunch % 2)
        for _ in range(26):
            turn = lean + b.rng.normal(0, 0.16)
            long, tone = b.rng.uniform(0.2, 0.32), b.rng.uniform(0.6, 1.1)
            b.limb([(cx - cos(turn) * long * 0.8, cy - sin(turn) * long * 0.4), (cx, cy),
                    (cx + cos(turn) * long, cy + sin(turn) * long * 0.7)], 0.022, 0.012, _lit(leaf, tone))
            if b.rng.random() < 0.4:
                b.dab(cx + cos(turn) * long, cy + sin(turn) * long * 0.7, 0.035, 0.02, turn, _lit(tint, tone + 0.05))
        b.limb([(cx - 0.03, cy + 0.06), (cx + 0.03, cy - 0.06)], 0.035, 0.035, (112, 94, 66))


def _pieces(b: _Brush, colour: Colour, accent: Colour | None, much: int) -> None:
    """Soft lumps: pieces of a cactus, or fungi."""
    flesh, inside = _leaf_tone(colour), textures.toned(accent or (190, 180, 160), 128, 0.4)
    for _ in range((3, 6, 9)[much]):
        x, y, r = b.rng.uniform(-0.22, 0.22), b.rng.uniform(0, 0.18), b.rng.uniform(0.08, 0.12)
        box = pg.Rect(0, 0, 2 * r * UNIT, 1.5 * r * UNIT)
        box.center = b.at(x, y + r * 0.6)
        pg.draw.ellipse(b.sheet, _lit(flesh, 0.55), box.move(0, round(0.02 * UNIT)))
        pg.draw.ellipse(b.sheet, _lit(flesh, 0.95), box)
        pg.draw.ellipse(b.sheet, _lit(inside, 0.9), box.inflate(-r * UNIT, -r * 0.9 * UNIT).move(-2, -2))


_SHAPES = {
    "broadleaf": _logs, "conifer": _logs, "palm": _logs, "dead tree": _logs, "rock": _stones, "masonry": _stones,
    "crystal": _shards, "ground": _mound, "rough": _rubble, "cactus": _pieces, "giant fungus": _pieces,
    "fungus": _pieces,
}


def forget() -> None:
    picture.cache_clear()
    icon.cache_clear()
