"""The land, as a plain grid: every cell shows the one picture of what is there.

A picture is made from the material alone. It takes nothing from the cells
around it or from the place it is in, so the same thing always looks the same.
What is remembered is the same picture, darker and greyer.
"""

from functools import lru_cache

import numpy as np
import pygame as pg

from . import grounds, plants
from .plants import STANDING

BACKGROUND = (13, 14, 17)

SEEN, REMEMBERED, HIDDEN = range(3)  # how a cell is known to whoever looks; hidden ones show only in a playback
_FADED = 0.52  # how bright a memory is
_GREYED = 0.65  # how much of its colour it has lost


def key_of(material: dict) -> tuple:
    """All that decides how a material looks."""
    accent = material.get("accent")
    return (material["name"], material["form"], tuple(material["colour"]), tuple(accent) if accent else None,
            material.get("look", ""))


@lru_cache(maxsize=1024)
def picture(key: tuple, size: int, state: int = SEEN) -> np.ndarray:
    """The one picture of a material, `size` pixels to a side, as rows of red, green and blue."""
    name, form, colour, accent, look = key
    if state == SEEN:
        canvas = plants.draw(*key) if form in STANDING else grounds.draw(name, form, colour)
        return canvas.pixels(size)
    out = picture(key, size).astype(np.float32)
    grey = out @ np.array((0.299, 0.587, 0.114), np.float32)
    out = (out * (1 - _GREYED) + grey[..., None] * _GREYED) * _FADED
    if state == HIDDEN:  # stripes tell it from memory without colour
        y, x = np.mgrid[0:size, 0:size]
        out[(x + y) % max(4, size // 3) == 0] = 118, 106, 138
    return out.astype(np.uint8)


@lru_cache(maxsize=8)
def _sheet(keys: tuple, size: int) -> np.ndarray:
    """All pictures of a world: nothing first, then each material in its three states."""
    nothing = np.empty((size, size, 3), np.uint8)
    nothing[:] = BACKGROUND
    return np.stack([nothing, *(picture(key, size, state) for key in keys for state in (SEEN, REMEMBERED, HIDDEN))])


def _numbers(known: dict, letters: list[str]) -> np.ndarray:
    """Which picture of the sheet each cell shows."""
    which = np.zeros(128, np.uint8)
    for i, letter in enumerate(letters):
        which[ord(letter)], which[ord(letter.lower())] = 1 + 3 * i + SEEN, 1 + 3 * i + REMEMBERED

    def cells(rows: list[str]) -> np.ndarray:
        return which[np.frombuffer("".join(rows).encode("ascii"), np.uint8)].reshape(len(rows), len(rows[0]))

    numbers = cells(known["tiles"])
    if "hidden" in known:
        hidden = cells(known["hidden"])  # in capitals
        numbers = np.where((numbers == 0) & (hidden > 0), hidden - SEEN + HIDDEN, numbers)
    return numbers


def draw(target: pg.Surface, known: dict, materials: dict, size: int, area: pg.Rect, origin: tuple[int, int]) -> None:
    """Fill `area` with the map. `origin` is where the corner of the view's first cell comes to lie.

    `known` is a view's map, as `observe` or `full_view` gives it.
    """
    letters = sorted(materials)
    numbers = _numbers(known, letters)
    # Only the cells that show, so that a wide view costs no more than the window.
    x0, y0 = (max(0, (corner - start) // size) for corner, start in zip(area.topleft, origin, strict=True))
    x1, y1 = (max(0, -((start - corner) // size)) for corner, start in zip(area.bottomright, origin, strict=True))
    numbers = numbers[y0:y1, x0:x1]
    clip = target.get_clip()
    target.set_clip(area.clip(clip) if clip.size else area)
    target.fill(BACKGROUND, area)
    if numbers.size:
        high, wide = numbers.shape
        pixels = _sheet(tuple(key_of(materials[letter]) for letter in letters), size)[numbers]
        pixels = pixels.transpose(0, 2, 1, 3, 4).tobytes()
        image = pg.image.frombuffer(pixels, (wide * size, high * size), "RGB")
        target.blit(image, (origin[0] + x0 * size, origin[1] + y0 * size))
    target.set_clip(clip)


def sample(material: dict, size: int) -> pg.Surface:
    """The same picture in a list."""
    return pg.image.frombuffer(picture(key_of(material), size).tobytes(), (size, size), "RGB")


def forget() -> None:
    picture.cache_clear()
    _sheet.cache_clear()
