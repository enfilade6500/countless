"""Paints a view. It is given plain data only, never the game, so it cannot show hidden state.

The land itself is painted by `tiles.py`, whoever is on it by `figures.py`, the
panels by `panels.py`, and what covers the map by `sheets.py`.
"""

from dataclasses import dataclass, field

import pygame as pg

from game.core.rules import CHUNK
from game.core.state import PLAYER_ID

from . import figures, ink, panels, sheets, tiles
from .ink import ACCENT, BAD, EDGE, GOOD, PANEL, TEXT, WHITE, font, in_middle, measure, panel, write
from .layout import Layout, wrap
from .tiles import BACKGROUND, MARGIN


@dataclass
class Scene:
    """Everything one frame shows."""

    view: dict
    messages: list[tuple[int, str]]  # (turn, text), oldest first
    hint: list[str]  # shown at the foot of the side panel
    scroll: int = 0  # how many lines the messages are scrolled back
    compass: bool = False  # draw the movement keys in the side panel
    warning: str | None = None
    look: dict | None = None  # the cell being looked at; see look.describe
    looking: bool = False  # with the keyboard, so that keys move the eye
    prompt: str | None = None  # something the player can do right here
    banner: tuple[str, str] | None = None  # on arriving in a world: its name, and a line below it
    full: bool = False  # the view holds more than the player knows
    progress: dict | None = None  # playback only; see panels.bar
    help: list[tuple[str, str]] | None = None
    page: int = 0  # of the help, if it takes more than one
    sheet: str | None = None  # "pack", "character" or "start", over the map
    row: int = 0  # the line chosen in it
    working: dict | None = None  # a job in hand: x, y, and the share done, or None if that is not known
    playing: bool = True  # not a playback, so that things can be done
    ending: list[str] = field(default_factory=list)  # the death panel; the first line is its title


def forget() -> None:
    """Fonts and pictures belong to a window, so drop them when it closes."""
    ink.forget()
    figures.forget()
    tiles.forget()


def paint(surface: pg.Surface, layout: Layout, scene: Scene) -> None:
    surface.fill(BACKGROUND)
    surface.set_clip(layout.map)
    _map(surface, layout, scene)
    if scene.full:
        _label(surface, layout, "FULL STATE: includes what the player cannot know")
    if scene.prompt:
        _prompt(surface, layout, scene.prompt)
    if scene.banner:
        _banner(surface, layout, *scene.banner)
    if scene.ending and not scene.help and not scene.sheet:
        _ending(surface, layout, scene.ending)
    for rect, part in ((layout.side, panels.side), (layout.log, panels.log), (layout.bar, panels.bar)):
        if rect[3]:
            surface.set_clip(rect)
            surface.fill(PANEL, rect)
            pg.draw.rect(surface, EDGE, rect, 1)
            part(surface, layout, scene)
    surface.set_clip(None)
    if scene.sheet:
        sheets.paint(surface, layout, scene)
    if scene.help:
        sheets.help_(surface, layout, scene)


# ---- the map ---------------------------------------------------------------


def _map(surface, layout: Layout, scene: Scene) -> None:
    view, size = scene.view, layout.cell
    # The view reaches MARGIN cells further than the window on every side.
    left, top = view["map"]["left"], view["map"]["top"]
    origin = layout.cell_at(-MARGIN, -MARGIN)
    tiles.draw(surface, view["map"], view["materials"], size, pg.Rect(layout.map), origin)
    if scene.full:
        _chunk_lines(surface, layout, left, top, origin)

    def place(x: int, y: int) -> pg.Rect:
        return pg.Rect(origin[0] + (x - left) * size, origin[1] + (y - top) * size, size, size)

    for pile in view["piles"]:
        figures.pile(surface, place(pile["x"], pile["y"]), pile["items"])
    if scene.working:
        figures.work(surface, place(scene.working["x"], scene.working["y"]), scene.working["share"])
    for creature in reversed(view["creatures"]):  # the nearest on top
        figures.creature(surface, place(creature["x"], creature["y"]), creature)
    figures.player(surface, place(view["x"], view["y"]), view["alive"])
    _blows(surface, layout, view, place)
    if scene.look:
        _mark(surface, place(scene.look["x"], scene.look["y"]), scene.look["eye"])


def _chunk_lines(surface, layout: Layout, left: int, top: int, origin: tuple[int, int]) -> None:
    x0, y0, width, height = layout.map
    for column in range(-left % CHUNK, layout.columns + 2 * MARGIN, CHUNK):
        x = origin[0] + column * layout.cell
        pg.draw.line(surface, ACCENT, (x, y0), (x, y0 + height))
    for row in range(-top % CHUNK, layout.rows + 2 * MARGIN, CHUNK):
        y = origin[1] + row * layout.cell
        pg.draw.line(surface, ACCENT, (x0, y), (x0 + width, y))


def _mark(surface, rect: pg.Rect, eye: bool) -> None:
    """Corners around the cell being looked at; heavier for the keyboard's eye."""
    if rect.width < 12:
        rect = rect.inflate(12 - rect.width, 12 - rect.width)
    rect = rect.inflate(2 + rect.width // 5, 2 + rect.width // 5)
    arm, wide = max(3, rect.width // (3 if eye else 4)), max(1, rect.width // 14) + (1 if eye else 0)
    for x, dx in ((rect.left, 1), (rect.right - 1, -1)):
        for y, dy in ((rect.top, 1), (rect.bottom - 1, -1)):
            for color, more in ((BACKGROUND, 2), (WHITE if eye else (196, 190, 176), 0)):
                pg.draw.line(surface, color, (x, y), (x + dx * arm, y), wide + more)
                pg.draw.line(surface, color, (x, y), (x, y + dy * arm), wide + more)


def _blows(surface, layout: Layout, view: dict, place) -> None:
    """What this turn did to health, beside whoever it happened to, and a line for each shot."""
    struck: dict[tuple, int] = {}
    mended = False
    at_now = {c["id"]: (c["x"], c["y"]) for c in view["creatures"]}
    for event in view["events"]:
        if event["type"] == "attack":
            key = event["target"] == PLAYER_ID, tuple(event["at"])
            struck[key] = struck.get(key, 0) + event["damage"]
            if event.get("far") and event["id"] in at_now:
                _shot(surface, place(*at_now[event["id"]]), place(*event["at"]))
        elif event["type"] == "harm":
            key = True, tuple(event["at"])
            struck[key] = struck.get(key, 0) + event["damage"]
        elif event["type"] == "mend":
            mended = True
    size = max(14, layout.cell * 3 // 4)

    def edged(text: str, x: int, y: int, color) -> None:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1), (2, 2)):
            write(surface, text, x + dx, y + dy, size, BACKGROUND, 0.5)
        write(surface, text, x, y, size, color, 0.5)

    for (you, at), damage in struck.items():
        rect = place(*at)
        # Yours goes below you, so that it does not cover a creature's.
        y = rect.bottom if you else rect.top - font(size).get_height()
        edged(f"-{damage}" if damage else "miss", rect.centerx, y, BAD if you else ACCENT)
    if mended:
        rect = place(view["x"], view["y"])
        edged("+", rect.right, rect.top - size // 3, GOOD)


def _shot(surface, start: pg.Rect, end: pg.Rect) -> None:
    """A dashed line, from the edge of the one who shot to the edge of the one shot at."""
    way = pg.Vector2(end.center) - start.center
    length = way.length() - start.width
    if length <= 0:
        return
    way.normalize_ip()
    first, dash = pg.Vector2(start.center) + way * (start.width / 2), max(3, start.width // 5)
    for wide, color in ((max(3, start.width // 8), BACKGROUND), (max(1, start.width // 16), BAD)):
        for at in range(0, round(length), 2 * dash):
            pg.draw.line(surface, color, first + way * at, first + way * min(at + dash, length), wide)


def _label(surface, layout: Layout, text: str) -> None:
    x, y, width, _ = layout.map
    size = layout.text
    lines = wrap(text, width - 4 * layout.pad, measure(size))
    band = pg.Rect(x, y, width, len(lines) * layout.line + layout.pad)
    surface.fill(ACCENT, band)
    for i, line in enumerate(lines):
        write(surface, line, band.centerx, y + layout.pad // 2 + i * layout.line, size, BACKGROUND, 0.5)


# ---- panels over the map ---------------------------------------------------


def _prompt(surface, layout: Layout, text: str) -> None:
    """At the foot of the map."""
    x, y, width, height = layout.map
    wide, tall = measure(layout.text)(text) + 3 * layout.pad, layout.line + layout.pad
    rect = pg.Rect(x + (width - wide) // 2, y + height - tall - layout.pad, wide, tall)
    panel(surface, rect, WHITE)
    in_middle(surface, text, rect, layout.text, WHITE)


def _banner(surface, layout: Layout, name: str, below: str) -> None:
    """High on the map, clear of the player in the middle."""
    x, y, width, height = layout.map
    big, size, pad = layout.text * 5 // 2, layout.text, layout.pad
    wide = min(width, max(measure(big)(name), measure(size)(below)) + 8 * pad)
    tall = font(big).get_height() + font(size).get_height() + 2 * pad
    rect = pg.Rect(x + (width - wide) // 2, y + max(3 * pad, height // 5 - tall // 2), wide, tall)
    panel(surface, rect, ACCENT)
    write(surface, name, rect.centerx, rect.y + pad, big, ACCENT, 0.5)
    write(surface, below, rect.centerx, rect.bottom - pad - font(size).get_height(), size, TEXT, 0.5)


def _ending(surface, layout: Layout, lines: list[str]) -> None:
    """Below the middle of the map, so that the body and its killers stay in view."""
    size, line, pad = layout.text, layout.line, layout.pad
    x, y, width, height = layout.map
    title, title_size = lines[0], size * 2
    parts = [p for text in lines[1:] for p in wrap(text, width - 6 * pad, measure(size))]
    wide = max([measure(title_size)(title), *map(measure(size), parts)]) + 4 * pad
    tall = 2 * line + len(parts) * line + 2 * pad
    top = min(y + height // 2 + layout.cell * 3 // 2, y + height - tall - pad)
    rect = pg.Rect(x + (width - wide) // 2, top, wide, tall)
    panel(surface, rect, BAD)
    write(surface, title, rect.centerx, rect.y + pad, title_size, BAD, 0.5)
    for i, text in enumerate(parts):
        write(surface, text, rect.centerx, rect.y + pad + 2 * line + i * line, size, TEXT, 0.5)
