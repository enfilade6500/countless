"""Colours, letters and simple shapes that all panels share."""

import pygame as pg

from .tiles import BACKGROUND

PANEL = (24, 24, 25)
EDGE = (62, 60, 57)
CHOSEN = (46, 44, 40)
TEXT = (224, 220, 210)
DIM = (152, 148, 139)
ACCENT = (214, 186, 126)
GOOD = (128, 174, 112)
BAD = (222, 104, 86)
WHITE = (240, 236, 226)

_fonts: dict[int, pg.font.Font] = {}


def font(size: int) -> pg.font.Font:
    if size not in _fonts:
        _fonts[size] = pg.font.Font(None, size)  # None is the font that comes with pygame-ce
    return _fonts[size]


def forget() -> None:
    """Fonts die with pygame.font.quit()."""
    _fonts.clear()


def write(surface, text: str, x: int, y: int, size: int, color=TEXT, align: float = 0) -> int:
    """Write one line. `align` 0 puts x at the left, 0.5 in the middle, 1 at the right. Returns the width."""
    image = font(size).render(text, True, color)
    surface.blit(image, (x - round(image.get_width() * align), y))
    return image.get_width()


def in_middle(surface, text: str, rect: pg.Rect, size: int, color) -> None:
    """Centre the ink of the glyph, not its line box, so that letters sit in the middle of a cell."""
    image = font(size).render(text, True, color)
    ink = image.get_bounding_rect()
    surface.blit(image, (rect.centerx - ink.centerx, rect.centery - ink.centery))


def measure(size: int):
    return lambda text: font(size).size(text)[0]


def shortened(text: str, width: int, size: int) -> str:
    if measure(size)(text) <= width:
        return text
    while text and measure(size)(text + "..") > width:
        text = text[:-1]
    return text.rstrip() + ".."


def meter(surface, rect: pg.Rect, share: float, color) -> None:
    surface.fill(BACKGROUND, rect)
    filled = rect.copy()
    filled.width = max(1 if share > 0 else 0, round(rect.width * min(1, share)))
    surface.fill(color, filled)


def panel(surface, rect: pg.Rect, border) -> None:
    pg.draw.rect(surface, PANEL, rect, border_radius=8)
    pg.draw.rect(surface, border, rect, 2, border_radius=8)


def row(surface, x: int, y: int, wide: int, line: int, size: int) -> pg.Rect:
    """Mark a line of text as the chosen one. `y` is where the text is written."""
    box = pg.Rect(x - line // 4, y - (line - font(size).get_height()) // 2, wide + line // 2, line)
    pg.draw.rect(surface, CHOSEN, box, border_radius=4)
    return box


def shade(surface, much: int = 190) -> None:
    """Darken everything drawn so far, for a sheet on top."""
    dark = pg.Surface(surface.get_size(), pg.SRCALPHA)
    dark.fill((*BACKGROUND, much))
    surface.blit(dark, (0, 0))
