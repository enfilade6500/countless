"""The look of each kind of cell, made from the glyph and colour of its material.

A world's colours are random, so they are never used as they are. Each role has
its own brightness: ground is dark, solid things are light. So walls, ground,
creatures and the player can be told apart in every world, also without colour.

A cell is drawn once for each material, size and neighbourhood, then copied.
"""

from functools import lru_cache, partial
from math import pi, sin

import pygame as pg

BACKGROUND = (11, 12, 18)

# How a cell is known to whoever looks.
SEEN, REMEMBERED, HIDDEN = range(3)

GROUND, PATCH, SHALLOW, DEEP, SOLID = 62, 84, 88, 46, 158  # brightness, from 0 to 255
BLOCKS = "#&*"  # glyphs of what stands on the ground
VARIANTS = 4  # each material looks a little different from cell to cell


def brightness(colour: tuple[int, int, int]) -> float:
    return 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]


def toned(colour: tuple[int, int, int], level: float, vivid: float = 1.7) -> tuple[int, int, int]:
    """The same hue at this brightness. `vivid` multiplies how far it is from grey."""
    grey = max(1.0, brightness(colour))
    away = [(c - grey) * vivid * level / grey for c in colour]
    # Hold back a colour too strong for this brightness, or it would come out brighter or darker.
    room = min([1.0, *((255 - level if a > 0 else -level) / a for a in away if a)])
    return tuple(round(level + a * room) for a in away)


def _shade(colour, level: float, state: int) -> tuple[int, int, int]:
    if state == SEEN:
        return toned(colour, level)
    red, green, blue = toned(colour, 13 + level * 0.36, 0.7)
    return (red + 14, green, blue + 18) if state == HIDDEN else (red, green, blue + 6)


def cells(known: dict, materials: dict, size: int, origin: tuple[int, int]) -> list[tuple[pg.Surface, tuple]]:
    """What to copy where, for a map as `observe` gives it, or `full_view`."""
    result = []
    rows, left, top = known["tiles"], known["left"], known["top"]
    hidden = known.get("hidden")
    looks = {}
    for letter, m in materials.items():
        looks[letter] = looks[letter.lower()] = m["glyph"], tuple(m["colour"])
    nothing = (" ", None)
    last = len(rows) - 1
    for row, line in enumerate(rows):
        y = origin[1] + row * size
        beneath = rows[row + 1] if row < last else None
        for column, letter in enumerate(line):
            state = SEEN if letter.isupper() else REMEMBERED
            if letter == " ":
                letter = hidden[row][column] if hidden else " "
                if letter == " ":
                    continue
                state = HIDDEN
            glyph, colour = looks[letter]
            under, front = None, False
            if glyph == "#":  # its front shows where ground is known to lie before it
                front = beneath is not None and looks.get(beneath[column], nothing)[0] not in " #"
            elif glyph in "&*>\"":
                under = _ground_near(rows, column, row, looks)
            variant = ((left + column) * 5 + (top + row) * 3 + ((left + column) * (top + row) >> 2)) % VARIANTS
            result.append((_cell(glyph, colour, under, state, front, variant, size), (origin[0] + column * size, y)))
    return result


def _ground_near(rows: list[str], column: int, row: int, looks: dict) -> tuple | None:
    """Colour and brightness of known ground beside a cell, for what does not fill its cell."""
    other = None
    for y in (row, row + 1, row - 1):
        if 0 <= y < len(rows):
            for x in (column - 1, column + 1, column):
                if 0 <= x < len(rows[y]):
                    glyph, colour = looks.get(rows[y][x], (" ", None))
                    if glyph == ".":
                        return colour, GROUND
                    if glyph in ":;^=+":
                        other = colour, PATCH
    return other


def sample(material: dict, size: int) -> pg.Surface:
    """A cell of this material by itself, as in a legend."""
    return _cell(material["glyph"], tuple(material["colour"]), None, SEEN, True, 0, size)


def forget() -> None:
    _cell.cache_clear()


@lru_cache(maxsize=4096)
def _cell(glyph: str, colour, under, state: int, front: bool, variant: int, size: int) -> pg.Surface:
    image = pg.Surface((size, size))
    draw = _DRAW.get(glyph) or partial(_patch, glyph=glyph)
    image.fill(_shade(*(under or (colour, GROUND * 0.7)), state))
    draw(image, size, colour, state, variant, front)
    if state == HIDDEN:  # stripes, so that it can be told from what is remembered without colour
        for start in range(-size, size, max(4, size // 3)):
            pg.draw.line(image, (112, 74, 138), (start, size), (start + size, 0))
    if pg.display.get_init() and pg.display.get_surface():
        return image.convert()
    return image


def _line(size: int) -> int:
    return max(1, size // 14)


def _ground(image, size, colour, state, variant, front) -> None:
    image.fill(_shade(colour, GROUND + variant, state))
    if state == SEEN:  # the dot tells it from remembered ground without colour
        dot = max(2, size // 11)
        x, y = ((3, 3), (6, 4), (4, 6), (6, 7))[variant]
        image.fill(_shade(colour, GROUND + 48, state), (size * x // 10, size * y // 10, dot, dot))


def _solid(image, size, colour, state, variant, front) -> None:
    """A raised block. Its front, darker, shows only above ground."""
    image.fill(_shade(colour, SOLID - 6 + 4 * variant, state))
    mark, wide = _shade(colour, SOLID - 38, state), _line(size)
    y = size // 3
    pg.draw.line(image, mark, (0, y), (size, y), wide)
    x = (size // 4, size * 3 // 4, size // 2, size * 2 // 5)[variant]
    pg.draw.line(image, mark, (x, y), (x, size), wide)
    if front:
        tall = max(3, size // 3)
        image.fill(_shade(colour, SOLID * 0.52, state), (0, size - tall, size, tall))
        image.fill(_shade(colour, SOLID + 50, state), (0, size - tall - wide, size, wide))


def _tree(image, size, colour, state, variant, front) -> None:
    """A round crown on a trunk, with a dark edge."""
    middle, edge = size // 2, _shade(colour, 24, state)
    trunk = max(3, size // 6)
    image.fill(edge, (middle - trunk // 2 - 1, size // 2, trunk + 2, size // 2))
    image.fill(_shade(colour, 95, state), (middle - trunk // 2, size // 2, trunk, size // 2 - 1))
    radius = size * (38 + variant) // 100
    centre = middle, radius + 1
    pg.draw.circle(image, edge, centre, radius + max(1, size // 16))
    pg.draw.circle(image, _shade(colour, SOLID - 12, state), centre, radius)
    light = middle - radius // 3, radius * 2 // 3
    pg.draw.circle(image, _shade(colour, SOLID + 40, state), light, max(2, radius // 3))


def _crystal(image, size, colour, state, variant, front) -> None:
    """A cut stone one can see through: facets, and light along an edge."""
    a, b, c = size // 12, size // 2, size - 1 - size // 12
    outline = [(b, a), (c, size // 3), (c - size // 8, c), (a + size // 8, c), (a, size // 3)]
    pg.draw.polygon(image, _shade(colour, SOLID - 40, state), outline)
    pg.draw.polygon(image, _shade(colour, SOLID + 36, state), [(b, a), (a, size // 3), (b, size // 2)])
    pg.draw.polygon(image, _shade(colour, SOLID + 6, state), [(a, size // 3), (b, size // 2), (a + size // 8, c)])
    light = _shade(colour, 232, state)
    pg.draw.lines(image, light, True, outline, _line(size))
    pg.draw.line(image, light, (b, size // 2), (b, c), _line(size))


def _liquid(image, size, colour, state, level: int, waves: tuple[int, ...]) -> None:
    """Long smooth waves that run on from cell to cell."""
    image.fill(_shade(colour, level, state))
    mark, high = _shade(colour, level + 62, state), max(1, size // 12)
    for wave in waves:
        y, turn = size * wave // 10, -1 if wave < 5 else 1
        points = [(size * i // 8, y + round(turn * high * sin(pi * i / 4))) for i in range(9)]
        pg.draw.lines(image, mark, False, points, _line(size))


def _shallow(image, size, colour, state, variant, front) -> None:
    _liquid(image, size, colour, state, SHALLOW, (5,))


def _deep(image, size, colour, state, variant, front) -> None:
    _liquid(image, size, colour, state, DEEP, (3, 7))


def _growth(image, size, colour, state, variant, front) -> None:
    """Tall strokes that fill the cell."""
    image.fill(_shade(colour, 50, state))
    wide = max(2, size // 9)
    for i in range(4):
        x = size * (2 * i + 1) // 8
        lean = ((variant + i) % 3 - 1) * size // 10
        top = size * ((variant * 3 + i * 5) % 4) // 14
        pg.draw.line(image, _shade(colour, (150, 112)[i % 2], state), (x, size), (x + lean, top), wide)


def _portal(image, size, colour, state, variant, front) -> None:
    """A glowing ring. It stays bright in memory, because it is the way out."""
    fade = 1.0 if state == SEEN else 0.6
    middle = (size // 2, size // 2)
    violet, white = (150, 84, 255), (240, 226, 255)

    def lit(colour, share=1.0):
        return tuple(round(c * fade * share) for c in colour)

    image.fill(lit(violet, 0.3))
    pg.draw.circle(image, lit(violet, 0.6), middle, size * 48 // 100)
    pg.draw.circle(image, lit(violet), middle, size * 43 // 100)
    pg.draw.circle(image, lit(white), middle, size * 37 // 100)
    pg.draw.circle(image, (26, 8, 54), middle, size * 28 // 100)
    pg.draw.circle(image, lit(violet), middle, max(2, size // 10))


def _patch(image, size, colour, state, variant, front, glyph: str) -> None:
    """What lies or grows on the ground, with a texture that repeats its glyph."""
    image.fill(_shade(colour, PATCH, state))
    mark, dot, wide = _shade(colour, PATCH + 66, state), max(2, size // 8), _line(size)
    quarter = size // 4
    shift = (variant % 2) * size // 8
    if glyph in ":;":
        for x, y in ((1, 1), (3, 1), (2, 2), (1, 3), (3, 3)) if glyph == ":" else ((1, 2), (3, 1), (2, 3)):
            place = x * quarter - dot // 2 + (shift if glyph == ";" else 0), y * quarter - dot // 2
            image.fill(mark, (*place, dot, dot if glyph == ":" else 2 * dot))
    elif glyph == "=":
        for i, y in enumerate((1, 2, 3)):
            start = (i % 2) * quarter + shift
            pg.draw.line(image, mark, (start, y * quarter), (start + size // 2, y * quarter), wide)
    elif glyph == "^":
        for x, y in ((1, 2), (3, 2), (2, 3)):
            x, y = x * quarter, y * quarter + shift
            points = [(x - size // 8, y), (x, y - size // 6), (x + size // 8, y)]
            pg.draw.lines(image, mark, False, points, wide)
    else:  # "+", and whatever is added later
        for x, y in ((1, 1), (3, 3), (3, 1), (1, 3)) if variant % 2 else ((2, 1), (1, 3), (3, 3)):
            x, y, arm = x * quarter, y * quarter, size // 9
            pg.draw.line(image, mark, (x - arm, y), (x + arm, y), wide)
            pg.draw.line(image, mark, (x, y - arm), (x, y + arm), wide)


_DRAW = {
    ".": _ground, "#": _solid, "&": _tree, "*": _crystal, "-": _shallow, "~": _deep, '"': _growth, ">": _portal,
}
