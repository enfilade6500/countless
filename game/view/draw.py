"""Paints a view. It is given plain data only, never the game, so it cannot show hidden state.

The look is a placeholder: letters and simple shapes on coloured cells. Nothing
that matters is told by colour alone.
"""

from dataclasses import dataclass, field

import pygame as pg

from game.agent.view import offset
from game.core.observe import KNOWN_WALL, REMEMBERED_FLOOR, UNKNOWN, VISIBLE_FLOOR
from game.core.rules import CHUNK
from game.core.state import PLAYER_ID

from .layout import Layout, Rect, wrap
from .playback import HIDDEN_FLOOR, HIDDEN_WALL

BACKGROUND = (11, 12, 18)
PANEL = (24, 26, 36)
EDGE = (52, 56, 74)
TEXT = (226, 228, 236)
DIM = (150, 156, 176)
ACCENT = (242, 198, 96)
GOOD = (112, 200, 130)
BAD = (240, 104, 92)
WHITE = (255, 255, 255)

FLOOR_NOW, FLOOR_DOT = (74, 68, 62), (124, 114, 102)
FLOOR_BEFORE = (38, 42, 56)
WALL_NOW, WALL_NOW_TOP = (134, 118, 98), (176, 158, 132)
WALL_BEFORE, WALL_BEFORE_TOP = (58, 63, 82), (76, 82, 104)
FLOOR_HIDDEN = (46, 28, 58)
WALL_HIDDEN, WALL_HIDDEN_TOP = (84, 54, 108), (106, 72, 132)

YOU = (44, 104, 178)
HUNTING = (196, 48, 44)
UNAWARE = (150, 206, 160)


@dataclass
class Scene:
    """Everything one frame shows."""

    view: dict
    messages: list[tuple[int, str]]  # (turn, text), oldest first
    hint: list[str]  # shown at the foot of the side panel
    scroll: int = 0  # how many lines the messages are scrolled back
    compass: bool = False  # draw the movement keys in the side panel
    warning: str | None = None
    full: bool = False  # the view holds more than the player knows
    progress: dict | None = None  # playback only; see _bar
    help: list[tuple[str, str]] | None = None
    ending: list[str] = field(default_factory=list)  # the death panel; the first line is its title


_fonts: dict[int, pg.font.Font] = {}


def _font(size: int) -> pg.font.Font:
    if size not in _fonts:
        _fonts[size] = pg.font.Font(None, size)  # None is the font that comes with pygame-ce
    return _fonts[size]


def forget_fonts() -> None:
    """Fonts die with pygame.font.quit(), so drop them when a window closes."""
    _fonts.clear()


def paint(surface: pg.Surface, layout: Layout, scene: Scene) -> None:
    surface.fill(BACKGROUND)
    surface.set_clip(layout.map)
    _map(surface, layout, scene)
    if scene.full:
        _label(surface, layout, "FULL STATE: includes what the player cannot know")
    if scene.ending and not scene.help:
        _ending(surface, layout, scene.ending)
    for rect, part in ((layout.side, _side), (layout.log, _log), (layout.bar, _bar)):
        if rect[3]:
            surface.set_clip(rect)
            surface.fill(PANEL, rect)
            pg.draw.rect(surface, EDGE, rect, 1)
            part(surface, layout, scene)
    surface.set_clip(None)
    if scene.help:
        _help(surface, layout, scene)


def _write(surface, text: str, x: int, y: int, size: int, color=TEXT, align: float = 0) -> int:
    """Write one line. `align` 0 puts x at the left, 0.5 in the middle, 1 at the right. Returns the width."""
    image = _font(size).render(text, True, color)
    surface.blit(image, (x - round(image.get_width() * align), y))
    return image.get_width()


def _in_middle(surface, text: str, rect: pg.Rect, size: int, color) -> None:
    """Centre the ink of the glyph, not its line box, so that letters sit in the middle of a cell."""
    image = _font(size).render(text, True, color)
    ink = image.get_bounding_rect()
    surface.blit(image, (rect.centerx - ink.centerx, rect.centery - ink.centery))


def _measure(size: int):
    return lambda text: _font(size).size(text)[0]


# ---- the map ---------------------------------------------------------------


def _map(surface, layout: Layout, scene: Scene) -> None:
    view, size = scene.view, layout.cell
    left, top, rows = view["map"]["left"], view["map"]["top"], view["map"]["rows"]
    for row, line in enumerate(rows):
        for column, glyph in enumerate(line):
            if glyph != UNKNOWN:
                rect = pg.Rect(*layout.cell_at(column, row), size, size)
                _cell(surface, rect, glyph, glyph == KNOWN_WALL and _beside_visible(rows, column, row))
    if scene.full:
        _chunk_lines(surface, layout, left, top)

    def place(x: int, y: int) -> pg.Rect:
        return pg.Rect(*layout.cell_at(x - left, y - top), size, size)

    for creature in view["creatures"]:
        _creature(surface, place(creature["x"], creature["y"]), creature)
    _player(surface, place(view["x"], view["y"]), view["alive"])
    _blows(surface, layout, view["events"], place)


def _beside_visible(rows: list[str], column: int, row: int) -> bool:
    """The view does not say which walls are in sight, so light those that touch floor in sight."""
    around = rows[max(0, row - 1) : row + 2]
    return any(VISIBLE_FLOOR in line[max(0, column - 1) : column + 2] for line in around)


def _cell(surface, rect: pg.Rect, glyph: str, lit: bool) -> None:
    if glyph in (KNOWN_WALL, HIDDEN_WALL):
        if glyph == HIDDEN_WALL:
            front, face = WALL_HIDDEN, WALL_HIDDEN_TOP
        else:
            front, face = (WALL_NOW, WALL_NOW_TOP) if lit else (WALL_BEFORE, WALL_BEFORE_TOP)
        surface.fill(front, rect)
        surface.fill(face, (rect.x, rect.y, rect.width - 1, rect.height * 3 // 4))
        return
    color = {VISIBLE_FLOOR: FLOOR_NOW, REMEMBERED_FLOOR: FLOOR_BEFORE, HIDDEN_FLOOR: FLOOR_HIDDEN}[glyph]
    surface.fill(color, rect)
    if glyph == VISIBLE_FLOOR:  # the dot tells it from remembered floor without colour
        dot = max(2, rect.width // 10)
        surface.fill(FLOOR_DOT, (rect.centerx - dot // 2, rect.centery - dot // 2, dot, dot))


def _chunk_lines(surface, layout: Layout, left: int, top: int) -> None:
    x0, y0, width, height = layout.map
    for column in range(-left % CHUNK, layout.columns, CHUNK):
        x = layout.cell_at(column, 0)[0]
        pg.draw.line(surface, ACCENT, (x, y0), (x, y0 + height))
    for row in range(-top % CHUNK, layout.rows, CHUNK):
        y = layout.cell_at(0, row)[1]
        pg.draw.line(surface, ACCENT, (x0, y), (x0 + width, y))


def _creature(surface, rect: pg.Rect, creature: dict) -> None:
    """Hunting you: a filled disc with "!". Unaware: an empty ring."""
    radius = rect.width * 9 // 20
    letter = creature["kind"][0]
    if creature["alert"]:
        pg.draw.circle(surface, HUNTING, rect.center, radius)
        pg.draw.circle(surface, WHITE, rect.center, radius, max(1, rect.width // 20))
        _in_middle(surface, letter, rect, rect.width, WHITE)
        badge = pg.Rect(0, 0, max(9, rect.width * 2 // 5), max(9, rect.width * 2 // 5))
        badge.center = rect.right - badge.width // 3, rect.top + badge.height // 3
        pg.draw.circle(surface, ACCENT, badge.center, badge.width // 2)
        _in_middle(surface, "!", badge, badge.width * 5 // 4, BACKGROUND)
    else:
        pg.draw.circle(surface, BACKGROUND, rect.center, radius)
        pg.draw.circle(surface, UNAWARE, rect.center, radius, max(1, rect.width // 14))
        _in_middle(surface, letter, rect, rect.width * 9 // 10, UNAWARE)
    if creature["hp"] < creature["max_hp"]:
        thick = max(3, rect.height // 8)
        bar = pg.Rect(rect.x + 1, rect.bottom - thick, rect.width - 2, thick)
        _meter(surface, bar, creature["hp"] / creature["max_hp"], GOOD)


def _player(surface, rect: pg.Rect, alive: bool) -> None:
    body = rect.inflate(-rect.width // 10, -rect.height // 10)
    fill, ink = (YOU, WHITE) if alive else (EDGE, DIM)
    pg.draw.rect(surface, fill, body, border_radius=rect.width // 5)
    pg.draw.rect(surface, ink, body, max(1, rect.width // 16), border_radius=rect.width // 5)
    _in_middle(surface, "@" if alive else "%", body, rect.width * 9 // 10, ink)


def _blows(surface, layout: Layout, events: list[dict], place) -> None:
    """The damage dealt this turn, above whoever took it."""
    struck: dict[tuple, int] = {}
    for event in events:
        if event["type"] == "attack":
            key = event["target"] == PLAYER_ID, tuple(event["at"])
            struck[key] = struck.get(key, 0) + event["damage"]
    size = max(14, layout.cell * 3 // 4)
    for (you, at), damage in struck.items():
        rect = place(*at)
        text = f"-{damage}" if damage else "miss"
        # Yours goes below you, so that it does not cover a creature's.
        y = rect.bottom if you else rect.top - _font(size).get_height()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1), (2, 2)):
            _write(surface, text, rect.centerx + dx, y + dy, size, BACKGROUND, 0.5)
        _write(surface, text, rect.centerx, y, size, BAD if you else ACCENT, 0.5)


def _meter(surface, rect: pg.Rect, share: float, color) -> None:
    surface.fill(BACKGROUND, rect)
    filled = rect.copy()
    filled.width = max(1 if share > 0 else 0, round(rect.width * min(1, share)))
    surface.fill(color, filled)


def _label(surface, layout: Layout, text: str) -> None:
    x, y, width, _ = layout.map
    size = layout.text
    lines = wrap(text, width - 4 * layout.pad, _measure(size))
    band = pg.Rect(x, y, width, len(lines) * layout.line + layout.pad)
    surface.fill(ACCENT, band)
    for i, line in enumerate(lines):
        _write(surface, line, band.centerx, y + layout.pad // 2 + i * layout.line, size, BACKGROUND, 0.5)


# ---- the panels ------------------------------------------------------------


def _side(surface, layout: Layout, scene: Scene) -> None:
    view, size, line, pad = scene.view, layout.text, layout.line, layout.pad
    x, y, width, height = layout.side
    right, bottom = x + width - pad, y + height - pad
    x, y = x + pad, y + pad
    _write(surface, f"Turn {view['turn']}", x, y, size)
    _write(surface, f"x {view['x']}  y {view['y']}", right, y, size, DIM, 1)
    y += line * 5 // 4

    share = view["hp"] / view["max_hp"]
    low = share <= 0.3
    _write(surface, f"HP {view['hp']}/{view['max_hp']}", x, y, size, BAD if low else TEXT)
    if low:
        _write(surface, "LOW" if view["alive"] else "DEAD", right, y, size, BAD, 1)
    y += line
    _meter(surface, pg.Rect(x, y, right - x, size * 2 // 3), share, BAD if low else GOOD)
    y += line * 5 // 4

    # The foot of the panel is laid out first, from the bottom up; creatures get what is left.
    notes = [part for text in scene.hint for part in wrap(text, right - x, _measure(size))]
    bottom -= len(notes) * line
    for i, note in enumerate(notes):
        _write(surface, note, x, bottom + i * line, size, DIM)
    if scene.compass:
        key = round(size * 1.5)
        bottom -= 3 * key + pad
        _compass(surface, x, bottom, key)
        label = x + 3 * key + pad
        words = "Move or attack. Corners go diagonally."
        for i, text in enumerate(wrap(words, right - label, _measure(size))):
            _write(surface, text, label, bottom + i * line, size, DIM)
        bottom -= pad
    if scene.warning:
        lines = wrap(scene.warning, right - x, _measure(size))
        bottom -= len(lines) * line
        for i, text in enumerate(lines):
            _write(surface, text, x, bottom + i * line, size, BAD)
        bottom -= pad
    _nearby(surface, layout, scene, x, y, right, bottom)


def _compass(surface, x: int, y: int, key: int) -> None:
    for i, letter in enumerate("yku" "h.l" "bjn"):
        rect = pg.Rect(x + i % 3 * key, y + i // 3 * key, key - 2, key - 2)
        diagonal = letter in "yubn"
        pg.draw.rect(surface, EDGE, rect, border_radius=key // 5)
        if diagonal:
            pg.draw.rect(surface, ACCENT, rect, 1, border_radius=key // 5)
        _in_middle(surface, letter, rect, key * 9 // 10, ACCENT if diagonal else TEXT)


def _nearby(surface, layout: Layout, scene: Scene, x: int, y: int, right: int, bottom: int) -> None:
    view, size, line = scene.view, layout.text, layout.line
    creatures = view["creatures"]
    if y + 2 * line > bottom:
        return
    _write(surface, "On this map" if scene.full else "In sight", x, y, size, ACCENT)
    y += line
    if not creatures:
        _write(surface, "nothing", x, y, size, DIM)
        return
    entry = 2 * line + layout.pad // 2
    room = max(0, bottom - y) // entry
    if room < len(creatures):
        room = max(0, bottom - y - line) // entry
    for creature in creatures[:room]:
        icon = pg.Rect(x, y + line // 6, line * 5 // 3, line * 5 // 3)
        _creature(surface, icon, {**creature, "hp": creature["max_hp"]})
        text = icon.right + layout.pad
        hidden = " (unseen)" if creature.get("hidden") else ""
        _write(surface, f"{creature['kind']} #{creature['id']}{hidden}", text, y, size)
        _write(surface, f"{creature['hp']}/{creature['max_hp']}", right, y, size, DIM, 1)
        mood = "hunting" if creature["alert"] else "unaware"
        where = offset(creature["x"] - view["x"], creature["y"] - view["y"])
        for word in ("east", "west", "south", "north"):
            where = where.replace(f" {word}", word[0].upper())
        _write(surface, f"{mood}, {where.replace(',', '')}", text, y + line, size, DIM)
        y += entry
    if room < len(creatures):
        _write(surface, f"and {len(creatures) - room} more", x, y, size, DIM)


def _log(surface, layout: Layout, scene: Scene) -> None:
    x, y, width, height = layout.log
    size, line, pad = layout.text, layout.line, layout.pad
    room = (height - 2 * pad) // line
    measure = _measure(size)
    lines: list[tuple[int, str]] = []  # newest first
    for turn, text in reversed(scene.messages):
        lines += [(turn, part) for part in reversed(wrap(f"{turn}: {text}", width - 2 * pad, measure))]
        if len(lines) >= room + scene.scroll:
            break
    back = min(scene.scroll, max(0, len(lines) - room))
    for i, (turn, text) in enumerate(reversed(lines[back : back + room])):
        _write(surface, text, x + pad, y + pad + i * line, size, TEXT if turn == scene.view["turn"] else DIM)
    if back:
        _write(surface, "older messages", x + width - pad, y + pad, size, ACCENT, 1)


def bar_track(layout: Layout) -> Rect:
    """The part of the playback bar that stands for the whole run; a click there jumps."""
    x, y, width, _ = layout.bar
    pad = layout.pad
    return x + pad, y + pad + layout.line + layout.line // 4, width - 2 * pad, layout.line * 3 // 4


def _bar(surface, layout: Layout, scene: Scene) -> None:
    """`progress` holds position, end, playing, speed, matches and expected (by position), and verdict."""
    p, size, pad = scene.progress, layout.text, layout.pad
    x, y, width, _ = layout.bar
    icon = pg.Rect(x + pad, y + pad, size * 3 // 4, size * 3 // 4)
    if p["playing"]:
        pg.draw.polygon(surface, GOOD, [icon.topleft, icon.bottomleft, icon.midright])
    else:
        third = icon.width // 3
        surface.fill(ACCENT, (icon.x, icon.y, third, icon.height))
        surface.fill(ACCENT, (icon.right - third, icon.y, third, icon.height))
    state = "Playing" if p["playing"] else "Paused"
    text = f"{state}  {p['position']} / {p['end']}   {p['speed']} a second"
    used = _write(surface, text, icon.right + pad, y + pad, size)

    good, words = p["verdict"]
    color = {True: GOOD, False: BAD, None: DIM}[good]
    space = width - 4 * pad - icon.width - used
    while len(words) > 4 and _measure(size)(words) > space:
        words = words[:-4].rstrip() + "..."
    _write(surface, words, x + width - pad, y + pad, size, color, 1)

    track = pg.Rect(bar_track(layout))
    end = max(1, p["end"])
    _meter(surface, track, p["position"] / end, YOU)
    if len(p["expected"]) * 6 < track.width:  # more would hide the bar
        for place in p["expected"]:
            at = track.x + round((track.width - 3) * place / end)
            color = {True: GOOD, False: BAD, None: DIM}[p["matches"].get(place)]
            tall = track.height if p["matches"].get(place) is not False else track.height + 6
            surface.fill(color, (at, track.y, 3, tall))
    pg.draw.rect(surface, EDGE, track, 1)


# ---- panels over the map ---------------------------------------------------


def _panel(surface, rect: pg.Rect, border) -> None:
    pg.draw.rect(surface, PANEL, rect, border_radius=8)
    pg.draw.rect(surface, border, rect, 2, border_radius=8)


def _ending(surface, layout: Layout, lines: list[str]) -> None:
    """Below the middle of the map, so that the body and its killers stay in view."""
    size, line, pad = layout.text, layout.line, layout.pad
    x, y, width, height = layout.map
    title, title_size = lines[0], size * 2
    parts = [p for text in lines[1:] for p in wrap(text, width - 6 * pad, _measure(size))]
    wide = max([_measure(title_size)(title), *map(_measure(size), parts)]) + 4 * pad
    tall = 2 * line + len(parts) * line + 2 * pad
    top = min(y + height // 2 + layout.cell * 3 // 2, y + height - tall - pad)
    rect = pg.Rect(x + (width - wide) // 2, top, wide, tall)
    _panel(surface, rect, BAD)
    _write(surface, title, rect.centerx, rect.y + pad, title_size, BAD, 0.5)
    for i, text in enumerate(parts):
        _write(surface, text, rect.centerx, rect.y + pad + 2 * line + i * line, size, TEXT, 0.5)


def _help(surface, layout: Layout, scene: Scene) -> None:
    window = surface.get_rect()
    shade = pg.Surface(window.size, pg.SRCALPHA)
    shade.fill((*BACKGROUND, 190))
    surface.blit(shade, (0, 0))

    size, line, pad = layout.text, layout.line, layout.pad
    first = max(_measure(size)(name) for name, _ in scene.help) + 2 * pad
    second = max(_measure(size)(text) for _, text in scene.help)
    key = size * 2 if scene.compass else 0
    middle = 3 * key + pad if key else 0
    rect = pg.Rect(0, 0, first + second + 4 * pad, 4 * pad + (2 + len(scene.help)) * line + middle)
    rect.center = window.center
    _panel(surface, rect, ACCENT)
    x, y = rect.x + 2 * pad, rect.y + 2 * pad
    _write(surface, "Keys", x, y, size * 3 // 2, ACCENT)
    y += 2 * line
    if key:
        _compass(surface, x, y, key)
        label = x + 3 * key + 2 * pad
        words = "Each key moves you the way it points. Diagonals need no numpad: use the four corners."
        for i, text in enumerate(wrap(words, rect.right - 2 * pad - label, _measure(size))):
            _write(surface, text, label, y + i * line, size)
        y += middle
    for name, text in scene.help:
        _write(surface, name, x, y, size, ACCENT)
        _write(surface, text, x + first, y, size)
        y += line
    _write(surface, "Any key closes this", rect.right - 2 * pad, rect.y + 2 * pad, size, DIM, 1)
