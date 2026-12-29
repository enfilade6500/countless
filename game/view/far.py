"""The land when cells are small: the same materials and shapes as near by, in simpler paint.

Every pixel asks one cell what it shows. Which one wanders a little near the
edges of cells, always the same way in the same place, so that nothing looks
square. That is a few lookups for each pixel, whatever lies there, so a whole
world can be shown at once.
"""

from functools import lru_cache

import numpy as np
import pygame as pg

from . import textures
from .land import EARTH, NOTHING, UNKNOWN, WET, Land, scatter
from .plants import undergrowth
from .textures import APRON, PERIOD

DRAWN = 24  # the size at which textures are made, before they are made small
RIM = 2  # cells worked out around a part, for shadows and wandering edges
ONE = 128  # shades are whole numbers, this many to a full one


def paint(land: Land, column: int, row: int, wide: int, high: int, size: int) -> pg.Surface:
    """The ground and rock of a part of the land. The column and row count from the view's corner."""
    x, y, side = land.left + column, land.top + row, PERIOD * size
    around = slice(row - RIM, row + high + RIM), slice(column - RIM, column + wide + RIM)
    ground, rock = land.ground[around], land.rock[around]
    unknown = land.state[around] == UNKNOWN
    across = ground.shape[1]

    # One cell more on every side is painted, and cut off at the end.
    down_px, across_px = np.arange((high + 2) * size), np.arange((wide + 2) * size)
    ty, tx = (down_px + (y - 1) * size) % side, (across_px + (x - 1) * size) % side
    cy, cx = down_px // size + RIM - 1, across_px // size + RIM - 1
    texel = ty[:, None] * side + tx
    straight = cy[:, None] * across + cx
    soil_at, rock_at = (straight + lean.ravel()[texel] for lean in _leans(size, across))

    codes = [code for code in np.unique(np.concatenate([ground, rock], axis=None)).tolist() if code != NOTHING]
    slots = np.zeros(256, np.int64)
    sheets = [np.zeros((side, side), np.uint32)]
    for code in codes:
        slots[code + 1] = len(sheets)
        sheets.append(_texture(land.looks[code % EARTH], code >= EARTH, size))
    sheets = np.stack(sheets).ravel()

    soil = ground.ravel()[soil_at]
    shade = _broad(x - RIM, y - RIM, across, ground.shape[0]).ravel()[soil_at]
    wets = [code for code in codes if code < EARTH and land.looks[code][1] in WET]
    if wets:
        wet = np.isin(soil, wets)
        dry_near = ~(_moved(wet, 0, 1) & _moved(wet, 1, 0) & _moved(wet, -1, 0) & _moved(wet, 0, -1))
        shade[wet & dry_near] += 0.13
        shade[~wet & (_moved(wet, 0, 1) | _moved(wet, 0, -1) | _moved(wet, 1, 0) | _moved(wet, -1, 0))] -= 0.16
        shade[wet & ~_moved(wet, 0, max(1, size // 6))] -= 0.2
    shown = soil
    if (rock != NOTHING).any():
        built = [code for code in codes if code < EARTH and land.looks[code][1] == "masonry"]
        stone = np.where(np.isin(rock, built), NOTHING, rock).ravel()[rock_at] if built else rock.ravel()[rock_at]
        if built:
            fitted = rock.ravel()[straight]
            stone = np.where(np.isin(fitted, built), fitted, stone)
        solid = stone != NOTHING
        blocked = solid | unknown.ravel()[straight]
        shown = np.where(solid, stone, soil)
        inner = -0.3 * np.clip((_near(rock != NOTHING) - 0.6) / 0.4, 0, 1)
        shade = np.where(solid, 0.6 * shade + inner.ravel()[rock_at], shade)
        front = max(2, round(size * 0.36))
        above = _moved(blocked, 0, -front)
        shade[solid & ~above] = -0.5
        shade[solid & above & ~_moved(blocked, 0, -front - 1)] = 0.18
        shade[solid & ~_moved(blocked, 1, 0) & above] += 0.12
        for far in range(1, max(2, size // 4) + 1):
            shade[_moved(solid, far, far) & ~solid] -= 0.16

    pixels = sheets[slots[shown + 1] * side * side + texel]
    inner = slice(size, -size), slice(size, -size)
    light = np.clip((1 + shade[inner]) * ONE, 0, 250).astype(np.uint16)
    out = pixels[inner].copy().view(np.uint8).reshape(high * size, wide * size, 4)
    out = np.minimum(out * light[..., None] // ONE, 255).astype(np.uint8)
    return pg.image.frombuffer(out.tobytes(), (wide * size, high * size), "RGBX")


def _moved(mask: np.ndarray, right: int, down: int) -> np.ndarray:
    return np.roll(mask, (down, right), (0, 1))


@lru_cache(maxsize=16)
def _leans(size: int, across: int) -> tuple[np.ndarray, np.ndarray]:
    """For each pixel of a texture, the cell it shows rather than its own, as a step in a map `across` cells wide.

    One for the ground and one for rock.
    """
    edge = APRON * size
    fields = [field[edge:-edge, edge:-edge] for field in textures.bends(size)[:4]]
    at = (np.arange(PERIOD * size) % size + 0.5) / size
    steps = []
    for one, other in (fields[:2], fields[2:]):
        right, down = (np.floor(at + 0.42 * one).astype(int), np.floor(at[:, None] + 0.42 * other).astype(int))
        steps.append(np.clip(down, -1, 1) * across + np.clip(right, -1, 1))
    return tuple(steps)


@lru_cache(maxsize=256)
def _texture(look: tuple, earth: bool, size: int) -> np.ndarray:
    """A surface made small, four bytes to a pixel in one number."""
    name, form, colour, _, _ = look
    if earth:
        name, form, colour = "earth", "ground", undergrowth(colour)
    large = textures.texture(name, form, colour, DRAWN)
    cells = PERIOD + 2 * APRON
    image = pg.image.frombuffer(large.tobytes(), (cells * DRAWN,) * 2, "RGB")
    small = pg.transform.smoothscale(image, (cells * size,) * 2)
    out = np.frombuffer(pg.image.tobytes(small, "RGBX"), np.uint32).reshape(cells * size, cells * size)
    edge = APRON * size
    return out[edge:-edge, edge:-edge]


def _broad(x: int, y: int, wide: int, high: int) -> np.ndarray:
    """Light and dark over several cells, by place in the world: one value to a cell."""
    total = np.zeros((high, wide), np.float32)
    for step, strong in ((7, 0.09), (3, 0.06)):
        cx, fx = _between(x, wide, step)
        cy, fy = _between(y, high, step)
        first_x, first_y = int(cx[0]), int(cy[0])
        nx, ny = np.meshgrid(np.arange(first_x, cx[-1] + 2), np.arange(first_y, cy[-1] + 2))
        points = scatter(nx, ny, step) / 32768 - 1
        rows = points[cy - first_y] * (1 - fy[:, None]) + points[cy - first_y + 1] * fy[:, None]
        total += strong * (rows[:, cx - first_x] * (1 - fx) + rows[:, cx - first_x + 1] * fx)
    return total


def _between(start: int, count: int, step: int) -> tuple[np.ndarray, np.ndarray]:
    at = (np.arange(start, start + count) + 0.5) / step
    cell = np.floor(at).astype(np.int64)
    part = at - cell
    return cell, part * part * (3 - 2 * part)


def _near(cells: np.ndarray) -> np.ndarray:
    """The share of the nine cells in and around each that are marked."""
    wide = np.pad(cells.astype(np.float32), 1, mode="edge")
    rows = wide[:-2] + wide[1:-1] + wide[2:]
    return (rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:]) / 9


def forget() -> None:
    _leans.cache_clear()
    _texture.cache_clear()
