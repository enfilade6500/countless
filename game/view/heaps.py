"""Things one can carry, as they lie about or are listed: logs, stones, earth, bundles of what was picked.

One thing has one picture, however many there are of it.
"""

from functools import lru_cache

import pygame as pg

from .canvas import Canvas, Colour, bark_tone, brightness, leaf_tone, lit, rock_tone, toned
from .plants import GROUND

SMALLEST = 13  # pixels across, however small the cells, so that it is not lost
FRAME = (150, 138, 104)  # around what lies about, which tells it from what grows


def look_of(item: dict) -> tuple[str, Colour, Colour | None]:
    accent = item["accent"]
    return item["form"], tuple(item["colour"]), tuple(accent) if accent else None


@lru_cache(maxsize=512)
def picture(form: str, colour: Colour, accent: Colour | None, size: int, more: bool = False) -> pg.Surface:
    """Fills a cell of this size. `more` marks a cell with other things beneath this one."""
    canvas = Canvas(GROUND)
    _SHAPES.get(form, _bundle)(canvas, colour, accent)
    canvas.line(FRAME, [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)], 0.1)
    if more:
        canvas.area(FRAME, [(1, 0), (0.62, 0), (1, 0.38)])
    return pg.image.frombuffer(canvas.pixels(size).tobytes(), (size, size), "RGB")


def _logs(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    """Three logs, their pale ends towards us."""
    bark, wood = bark_tone(accent or (104, 84, 64)), (204, 168, 118)
    for x, y in ((0.5, 0.34), (0.3, 0.66), (0.7, 0.66)):
        c.oval(bark, x, y, 0.19)
        c.oval(wood, x, y, 0.13)
        c.oval(lit(wood, 0.7), x, y, 0.06)


def _stones(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    stone = lit(rock_tone(colour), 1.1)
    for x, y in ((0.5, 0.34), (0.3, 0.68), (0.71, 0.68)):
        c.stone(stone, x, y, 0.2, 0.17)


def _shards(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    stone = toned(colour, 86 + 0.5 * brightness(colour), 1.1)
    for x, y, turn, share in ((0.52, 0.86, 1.95, 0.85), (0.42, 0.86, 0.75, 1.0), (0.48, 0.88, 1.35, 1.25)):
        c.leaf(lit(stone, share), x, y, 0.66, 0.2, turn)


def _mound(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    earth = toned(colour, 60 + 0.55 * brightness(colour), 0.95)
    c.area(lit(earth, 0.7), [(0.14, 0.8), (0.34, 0.42), (0.5, 0.28), (0.68, 0.42), (0.86, 0.8)])
    c.area(earth, [(0.14, 0.8), (0.34, 0.42), (0.5, 0.28), (0.56, 0.5), (0.5, 0.8)])


def _rubble(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    _mound(c, colour, accent)
    for x, y in ((0.32, 0.72), (0.66, 0.68)):
        c.stone(rock_tone(colour), x, y, 0.12, 0.1, 0.5, 4)


def _bundle(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    """Stems tied together, fanned out above and below."""
    leaf = leaf_tone(colour)
    tint = toned(accent, 96 + 0.55 * brightness(accent), 1.1) if accent else lit(leaf, 1.2)
    for i, lean in enumerate((-0.26, -0.09, 0.09, 0.26)):
        c.line(lit(leaf, (0.8, 1.1)[i % 2]), [(0.5 - lean * 0.6, 0.86), (0.5, 0.6), (0.5 + lean, 0.24)], 0.07)
        c.oval(tint, 0.5 + lean, 0.24, 0.075)
    c.box((186, 160, 110), 0.38, 0.55, 0.24, 0.1)


def _pieces(c: Canvas, colour: Colour, accent: Colour | None) -> None:
    """Soft lumps: pieces of a cactus, or fungi."""
    flesh, inside = leaf_tone(colour), toned(accent or (190, 180, 160), 172, 0.5)
    for x, y in ((0.5, 0.34), (0.3, 0.66), (0.7, 0.66)):
        c.oval(flesh, x, y, 0.19, 0.15)
        c.oval(inside, x, y, 0.1, 0.07)


_SHAPES = {
    "broadleaf": _logs, "conifer": _logs, "palm": _logs, "dead tree": _logs, "rock": _stones, "masonry": _stones,
    "crystal": _shards, "ground": _mound, "rough": _rubble, "cactus": _pieces, "giant fungus": _pieces,
    "fungus": _pieces,
}


def forget() -> None:
    picture.cache_clear()
