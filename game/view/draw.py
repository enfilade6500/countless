"""Paints a view. It is given plain data only, never the game, so it cannot show hidden state.

The land itself is painted by `tiles.py`. Creatures are letters on a soft
shadow. Nothing that matters is told by colour alone.
"""

from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pygame as pg

from game.agent.view import offset
from game.core.rules import CHUNK
from game.core.state import PLAYER_ID

from . import tiles
from .layout import Layout, Rect, wrap
from .textures import brightness, toned
from .tiles import BACKGROUND, MARGIN

PANEL = (24, 24, 25)
EDGE = (62, 60, 57)
TEXT = (224, 220, 210)
DIM = (152, 148, 139)
ACCENT = (214, 186, 126)
GOOD = (128, 174, 112)
BAD = (222, 104, 86)
WHITE = (240, 236, 226)

DONE = (92, 112, 132)  # the part of a playback that is over
HUNTING = (236, 122, 84)
FLEEING = (150, 176, 196)


MOST_LISTED = 6  # materials in the side panel; a look tells of any other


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
    progress: dict | None = None  # playback only; see _bar
    help: list[tuple[str, str]] | None = None
    ending: list[str] = field(default_factory=list)  # the death panel; the first line is its title


_fonts: dict[int, pg.font.Font] = {}


def _font(size: int) -> pg.font.Font:
    if size not in _fonts:
        _fonts[size] = pg.font.Font(None, size)  # None is the font that comes with pygame-ce
    return _fonts[size]


def forget() -> None:
    """Fonts die with pygame.font.quit(), so drop them, and the cells, when a window closes."""
    _fonts.clear()
    _shadow.cache_clear()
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
    # The view reaches MARGIN cells further than the window on every side.
    left, top = view["map"]["left"], view["map"]["top"]
    origin = layout.cell_at(-_beyond(view, layout), -_beyond(view, layout))
    tiles.draw(surface, view["map"], view["materials"], size, pg.Rect(layout.map), origin)
    if scene.full:
        _chunk_lines(surface, layout, left, top, origin)

    def place(x: int, y: int) -> pg.Rect:
        return pg.Rect(origin[0] + (x - left) * size, origin[1] + (y - top) * size, size, size)

    for creature in view["creatures"]:
        _creature(surface, place(creature["x"], creature["y"]), creature)
    _player(surface, place(view["x"], view["y"]), view["alive"])
    _blows(surface, layout, view, place)
    if scene.look:
        _mark(surface, place(scene.look["x"], scene.look["y"]), scene.look["eye"])


def _beyond(view: dict, layout: Layout) -> int:
    return (len(view["map"]["tiles"][0]) - layout.columns) // 2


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
    rect = rect.inflate(2 + rect.width // 5, 2 + rect.width // 5)
    arm, wide = max(3, rect.width // (3 if eye else 4)), max(1, rect.width // 14) + (1 if eye else 0)
    for x, dx in ((rect.left, 1), (rect.right - 1, -1)):
        for y, dy in ((rect.top, 1), (rect.bottom - 1, -1)):
            for color, more in ((BACKGROUND, 2), (WHITE if eye else (196, 190, 176), 0)):
                pg.draw.line(surface, color, (x, y), (x + dx * arm, y), wide + more)
                pg.draw.line(surface, color, (x, y), (x, y + dy * arm), wide + more)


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


def _creature(surface, rect: pg.Rect, creature: dict) -> None:
    """A letter on a soft shadow. Hunting you: with "!". Fleeing: with ">>". Unaware: neither."""
    size, mood = rect.width, creature["mood"]
    side = round(size * 1.2)
    surface.blit(_shadow(side, 190), (rect.centerx - side // 2, rect.centery - side // 2))
    _in_middle(surface, creature["glyph"], rect, round(size * 1.12), ink_of(creature["colour"]))
    if mood == "hunting":
        _badge(surface, "!", rect.right - size // 12, rect.top + size // 5, size, HUNTING)
    elif mood == "fleeing":
        _badge(surface, ">>", rect.right - size // 6, rect.top + size // 8, size, FLEEING)
    if creature["hp"] < creature["max_hp"]:
        thick = max(2, size // 11)
        bar = pg.Rect(rect.x + 2, rect.bottom - thick, size - 4, thick)
        _meter(surface, bar, creature["hp"] / creature["max_hp"], GOOD)


def _badge(surface, text: str, x: int, y: int, size: int, color) -> None:
    """A small sign beside a creature, with a dark edge to be read on any ground."""
    small = max(13, size * 7 // 8)
    box = pg.Rect(0, 0, 0, 0)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        box.center = x + dx, y + dy
        _in_middle(surface, text, box, small, BACKGROUND)
    box.center = x, y
    _in_middle(surface, text, box, small, color)


def _player(surface, rect: pg.Rect, alive: bool) -> None:
    size = rect.width
    side = round(size * 1.14)
    surface.blit(_shadow(side, 225), (rect.centerx - side // 2, rect.centery - side // 2))
    if alive:
        pg.draw.circle(surface, (186, 178, 158), rect.center, size * 0.5, max(1, size // 18))
    _in_middle(surface, "@" if alive else "%", rect, round(size * 0.98), WHITE if alive else DIM)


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

    def write(text: str, x: int, y: int, color) -> None:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1), (2, 2)):
            _write(surface, text, x + dx, y + dy, size, BACKGROUND, 0.5)
        _write(surface, text, x, y, size, color, 0.5)

    for (you, at), damage in struck.items():
        rect = place(*at)
        # Yours goes below you, so that it does not cover a creature's.
        y = rect.bottom if you else rect.top - _font(size).get_height()
        write(f"-{damage}" if damage else "miss", rect.centerx, y, BAD if you else ACCENT)
    if mended:
        rect = place(view["x"], view["y"])
        write("+", rect.right, rect.top - size // 3, GOOD)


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

    for part in wrap(f"World {view['world']['number']}: {view['world']['name']}", right - x, _measure(size)):
        _write(surface, part, x, y, size, ACCENT)
        y += line
    _write(surface, view["place"], x, y, size)
    y += line * 5 // 4

    # The foot of the panel is laid out first, from the bottom up; creatures get what is left.
    notes = [part for text in scene.hint for part in wrap(text, right - x, _measure(size))]
    bottom -= len(notes) * line
    for i, note in enumerate(notes):
        _write(surface, note, x, bottom + i * line, size, DIM)
    bottom -= pad
    # It is in the help too, so a low window can do without.
    if scene.compass and not scene.look and height > 28 * line:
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
    if scene.look:
        bottom = _looked(surface, layout, scene.look, x, right, bottom)
    else:
        # Creatures matter most, so leave room for some, and for words about the nearest, before the materials.
        met = len(view["creatures"])
        wanted = line * (4 + 2 * min(3, met) if met else 2) + 2 * pad
        materials = _in_sight(view)
        free = (bottom - y) // line - 1
        room = min(len(materials), MOST_LISTED, max(2, free - round(wanted / line)))
        if room > 0 and free - room > 2:
            bottom -= (room + 1) * line
            _materials(surface, layout, materials, room, x, bottom, right)
            bottom -= pad
    _nearby(surface, layout, scene, x, y, right, bottom)


def _looked(surface, layout: Layout, look: dict, x: int, right: int, bottom: int) -> int:
    """What is known of the cell being looked at. Returns where this part begins."""
    size, line = layout.text, layout.line
    lines = [(part, DIM) for part in wrap(look["where"], right - x, _measure(size))]
    lines += [(part, TEXT) for part in wrap(look["text"], right - x, _measure(size))]
    top = bottom - (len(lines) + 1) * line
    _write(surface, "Looking at", x, top, size, ACCENT)
    for i, (text, color) in enumerate(lines, 1):
        _write(surface, text, x, top + i * line, size, color)
    return top - layout.pad


def _in_sight(view: dict) -> list[dict]:
    """The materials in sight, the most common first, so that the list does not jump about."""
    text = "".join(view["map"]["tiles"])
    return [m for letter, m in sorted(view["materials"].items(), key=lambda item: (-text.count(item[0]), item[0]))
            if letter in text]


def _effect(material: dict) -> str:
    """What the player has found out. "?" stands on everything untried alike, so it hints at nothing."""
    if material["form"] == "portal":
        return ""
    if not material["walk"]:
        return "in the way"
    return "?" if material["effect"] is None else material["effect"] or "harmless"


def _materials(surface, layout: Layout, materials: list[dict], room: int, x: int, y: int, right: int) -> None:
    size, line = layout.text, layout.line
    _write(surface, "Around you", x, y, size, ACCENT)
    if room < len(materials):
        _write(surface, f"{len(materials) - room} more", right, y, size, DIM, 1)
    for i, material in enumerate(materials[:room], 1):
        surface.blit(tiles.sample(material, line - 2, layout.cell), (x, y + i * line))
        text = x + line + layout.pad // 2
        effect = _effect(material)
        known = effect not in ("?", "in the way", "harmless")
        used = _write(surface, effect, right, y + i * line, size, TEXT if known else DIM, 1)
        name = _shortened(material["name"], right - text - used - layout.pad, size)
        _write(surface, name, text, y + i * line, size)


def _shortened(text: str, width: int, size: int) -> str:
    if _measure(size)(text) <= width:
        return text
    while text and _measure(size)(text + "..") > width:
        text = text[:-1]
    return text.rstrip() + ".."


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
    creatures = [c for c in view["creatures"] if not c.get("hidden") or _on_show(view, layout, c)]
    if y + 2 * line > bottom:
        return
    _write(surface, "On this map" if scene.full else "In sight", x, y, size, ACCENT)
    y += line
    if not creatures:
        _write(surface, "nothing", x, y, size, DIM)
        return
    gap = layout.pad // 2
    entry = 2 * line + gap
    room = max(0, bottom - y) // entry
    if room < len(creatures):
        room = max(0, bottom - y - line) // entry
    # The nearest is described in words, if every creature still fits.
    words = creatures[0]["look"].rstrip(".")
    look = wrap(f"{words[:1].upper()}{words[1:]}.", right - x, _measure(size))
    if y + len(creatures) * entry + len(look) * line > bottom:
        look = []
    for i, creature in enumerate(creatures[:room]):
        icon = pg.Rect(x + gap // 2, y + line // 6, line * 5 // 3, line * 5 // 3)
        _creature(surface, icon, {**creature, "hp": creature["max_hp"]})
        text = icon.right + layout.pad
        hidden = " (unseen)" if creature.get("hidden") else ""
        used = _write(surface, f"{creature['hp']}/{creature['max_hp']}", right, y, size, DIM, 1)
        name = _shortened(f"{creature['kind']} #{creature['id']}{hidden}", right - text - used - gap, size)
        _write(surface, name, text, y, size)
        where = offset(creature["x"] - view["x"], creature["y"] - view["y"])
        for word in ("east", "west", "south", "north"):
            where = where.replace(f" {word}", word[0].upper())
        _write(surface, f"{creature['mood']}, {where.replace(',', '')}", text, y + line, size, DIM)
        y += entry
        for part in look if i == 0 else ():
            _write(surface, part, x, y, size)
            y += line
    if room < len(creatures):
        _write(surface, f"and {len(creatures) - room} more", x, y, size, DIM)


def _on_show(view: dict, layout: Layout, creature: dict) -> bool:
    return (abs(creature["x"] - view["x"]) <= layout.columns // 2
            and abs(creature["y"] - view["y"]) <= layout.rows // 2)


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
    _meter(surface, track, p["position"] / end, DONE)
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


def _prompt(surface, layout: Layout, text: str) -> None:
    """At the foot of the map."""
    x, y, width, height = layout.map
    wide, tall = _measure(layout.text)(text) + 3 * layout.pad, layout.line + layout.pad
    rect = pg.Rect(x + (width - wide) // 2, y + height - tall - layout.pad, wide, tall)
    _panel(surface, rect, WHITE)
    _in_middle(surface, text, rect, layout.text, WHITE)


def _banner(surface, layout: Layout, name: str, below: str) -> None:
    """High on the map, clear of the player in the middle."""
    x, y, width, height = layout.map
    big, size, pad = layout.text * 5 // 2, layout.text, layout.pad
    wide = min(width, max(_measure(big)(name), _measure(size)(below)) + 8 * pad)
    tall = _font(big).get_height() + _font(size).get_height() + 2 * pad
    rect = pg.Rect(x + (width - wide) // 2, y + max(3 * pad, height // 5 - tall // 2), wide, tall)
    _panel(surface, rect, ACCENT)
    _write(surface, name, rect.centerx, rect.y + pad, big, ACCENT, 0.5)
    _write(surface, below, rect.centerx, rect.bottom - pad - _font(size).get_height(), size, TEXT, 0.5)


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
    key = size * 2 if scene.compass and not scene.looking else 0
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
