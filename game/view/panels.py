"""The panels beside and below the map: the player's state, what is near, messages, and the playback bar."""

import pygame as pg

from game.agent.view import offset

from . import figures, pages, tiles
from .ink import ACCENT, BAD, DIM, EDGE, GOOD, TEXT, font, in_middle, measure, meter, shortened, write
from .layout import Layout, Rect, wrap
from .look import bearing, distance

DONE = (92, 112, 132)  # the part of a playback that is over
MOST_LISTED = 6  # materials in the side panel; a look tells of any other
NEAR = 14  # creatures within this many steps are told of at length


def side(surface, layout: Layout, scene) -> None:
    view, size, line, pad = scene.view, layout.text, layout.line, layout.pad
    x, y, width, height = layout.side
    right, bottom = x + width - pad, y + height - pad
    x, y = x + pad, y + pad
    write(surface, f"Turn {view['turn']}", x, y, size)
    write(surface, f"x {view['x']}  y {view['y']}", right, y, size, DIM, 1)
    y += line * 5 // 4

    share = view["hp"] / view["max_hp"]
    low = share <= 0.3
    write(surface, f"HP {view['hp']}/{view['max_hp']}", x, y, size, BAD if low else TEXT)
    if low:
        write(surface, "LOW" if view["alive"] else "DEAD", right, y, size, BAD, 1)
    y += line
    meter(surface, pg.Rect(x, y, right - x, size * 2 // 3), share, BAD if low else GOOD)
    y += line * 5 // 4

    c = view["character"]
    write(surface, f"Load {pages.load_words(c)}", x, y, size, TEXT if pages.slowed(c) else DIM)
    if pages.slowed(c):
        write(surface, "slowed", right, y, size, figures.HUNTING, 1)
    y += line
    meter(surface, pg.Rect(x, y, right - x, max(3, size // 5)), c["load"] / c["capacity"],
           figures.HUNTING if pages.slowed(c) else (128, 122, 108))
    y += line * 3 // 4

    for part in wrap(f"World {view['world']['number']}: {view['world']['name']}", right - x, measure(size)):
        write(surface, part, x, y, size, ACCENT)
        y += line
    write(surface, view["place"], x, y, size)
    y += line * 5 // 4

    # The foot of the panel is laid out first, from the bottom up; creatures get what is left.
    notes = [part for text in scene.hint for part in wrap(text, right - x, measure(size))]
    bottom -= len(notes) * line
    for i, note in enumerate(notes):
        write(surface, note, x, bottom + i * line, size, DIM)
    bottom -= pad
    # It is in the help too, so a low window can do without.
    if scene.compass and not scene.look and height > 31 * line:
        key = round(size * 1.5)
        bottom -= 3 * key + pad
        compass(surface, x, bottom, key)
        label = x + 3 * key + pad
        words = "Move or attack. Corners go diagonally."
        for i, text in enumerate(wrap(words, right - label, measure(size))):
            write(surface, text, label, bottom + i * line, size, DIM)
        bottom -= pad
    if scene.warning:
        lines = wrap(scene.warning, right - x, measure(size))
        bottom -= len(lines) * line
        for i, text in enumerate(lines):
            write(surface, text, x, bottom + i * line, size, BAD)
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
    lines = [(part, DIM) for part in wrap(look["where"], right - x, measure(size))]
    lines += [(part, TEXT) for part in wrap(look["text"], right - x, measure(size))]
    top = bottom - (len(lines) + 1) * line
    write(surface, "Looking at", x, top, size, ACCENT)
    for i, (text, color) in enumerate(lines, 1):
        write(surface, text, x, top + i * line, size, color)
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
    write(surface, "Around you", x, y, size, ACCENT)
    if room < len(materials):
        write(surface, f"{len(materials) - room} more", right, y, size, DIM, 1)
    for i, material in enumerate(materials[:room], 1):
        middle = y + i * line + font(size).get_height() // 2
        surface.blit(tiles.sample(material, line - 2, layout.cell), (x, middle - line // 2 + 1))
        text = x + line + layout.pad // 2
        effect = _effect(material)
        known = effect not in ("?", "in the way", "harmless")
        used = write(surface, effect, right, y + i * line, size, TEXT if known else DIM, 1)
        name = shortened(material["name"], right - text - used - layout.pad, size)
        write(surface, name, text, y + i * line, size)


def compass(surface, x: int, y: int, key: int) -> None:
    for i, letter in enumerate("yku" "h.l" "bjn"):
        rect = pg.Rect(x + i % 3 * key, y + i // 3 * key, key - 2, key - 2)
        diagonal = letter in "yubn"
        pg.draw.rect(surface, EDGE, rect, border_radius=key // 5)
        if diagonal:
            pg.draw.rect(surface, ACCENT, rect, 1, border_radius=key // 5)
        in_middle(surface, letter, rect, key * 9 // 10, ACCENT if diagonal else TEXT)


def _nearby(surface, layout: Layout, scene, x: int, y: int, right: int, bottom: int) -> None:
    """Creatures, the nearest first: at length while they are near or after you, further away on one line each."""
    view, size, line = scene.view, layout.text, layout.line
    creatures = [c for c in view["creatures"] if not c.get("hidden") or _on_show(view, c)]
    if y + 2 * line > bottom:
        return
    write(surface, "On this map" if scene.full else "In sight", x, y, size, ACCENT)
    y += line
    if not creatures:
        write(surface, "no creatures", x, y, size, DIM)
        return
    gap = layout.pad // 2
    tall = [2 * line + gap if distance(view, c) <= NEAR or c["mood"] == "hunting" else line for c in creatures]
    if bottom - y < 2 * tall[0]:
        tall = [line] * len(creatures)  # hardly any room, so none at length
    room = _fitting(tall, bottom - y)
    if room < len(creatures):
        room = _fitting(tall, bottom - y - line)
    # The nearest is described in words, if every creature still fits.
    look = wrap(pages.sentence(creatures[0]["look"]), right - x, measure(size))
    if y + sum(tall) + len(look) * line > bottom:
        look = []
    for i, (creature, high) in enumerate(zip(creatures[:room], tall, strict=False)):
        name = f"{creature['kind']} #{creature['id']}" + (" (unseen)" if creature.get("hidden") else "")
        whole = {**creature, "hp": creature["max_hp"]}
        if high == line:
            icon = pg.Rect(x + gap, y + (font(size).get_height() - line) // 2 + 2, line - 4, line - 4)
            figures.creature(surface, icon, whole)
            text = icon.right + layout.pad
            where = f"{distance(view, creature)} {bearing(view, creature['x'], creature['y'])}"
            used = write(surface, where, right, y, size, DIM, 1)
            write(surface, shortened(name, right - text - used - gap, size), text, y, size, DIM)
        else:
            icon = pg.Rect(x + gap // 2, y + line // 6, line * 5 // 3, line * 5 // 3)
            figures.creature(surface, icon, whole)
            text = icon.right + layout.pad
            used = write(surface, f"{creature['hp']}/{creature['max_hp']}", right, y, size, DIM, 1)
            write(surface, shortened(name, right - text - used - gap, size), text, y, size)
            where = offset(creature["x"] - view["x"], creature["y"] - view["y"])
            for word in ("east", "west", "south", "north"):
                where = where.replace(f" {word}", word[0].upper())
            write(surface, f"{creature['mood']}, {where.replace(',', '')}", text, y + line, size, DIM)
        y += high
        for part in look if i == 0 else ():
            write(surface, part, x, y, size)
            y += line
    if room < len(creatures):
        more = creatures[room:]
        write(surface, f"and {len(more)} more, from {distance(view, more[0])} steps on", x, y, size, DIM)


def _fitting(tall: list[int], room: int) -> int:
    count = 0
    for high in tall:
        room -= high
        if room < 0:
            break
        count += 1
    return count


def _on_show(view: dict, creature: dict) -> bool:
    known, more = view["map"], tiles.MARGIN
    return (more <= creature["x"] - known["left"] < len(known["tiles"][0]) - more
            and more <= creature["y"] - known["top"] < len(known["tiles"]) - more)


def log(surface, layout: Layout, scene) -> None:
    x, y, width, height = layout.log
    size, line, pad = layout.text, layout.line, layout.pad
    room = (height - 2 * pad) // line
    fits = measure(size)
    lines: list[tuple[int, str]] = []  # newest first
    for turn, text in reversed(scene.messages):
        lines += [(turn, part) for part in reversed(wrap(f"{turn}: {text}", width - 2 * pad, fits))]
        if len(lines) >= room + scene.scroll:
            break
    back = min(scene.scroll, max(0, len(lines) - room))
    for i, (turn, text) in enumerate(reversed(lines[back : back + room])):
        write(surface, text, x + pad, y + pad + i * line, size, TEXT if turn == scene.view["turn"] else DIM)
    if back:
        write(surface, "older messages", x + width - pad, y + pad, size, ACCENT, 1)


def bar_track(layout: Layout) -> Rect:
    """The part of the playback bar that stands for the whole run; a click there jumps."""
    x, y, width, _ = layout.bar
    pad = layout.pad
    return x + pad, y + pad + layout.line + layout.line // 4, width - 2 * pad, layout.line * 3 // 4


def bar(surface, layout: Layout, scene) -> None:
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
    used = write(surface, text, icon.right + pad, y + pad, size)

    good, words = p["verdict"]
    color = {True: GOOD, False: BAD, None: DIM}[good]
    space = width - 4 * pad - icon.width - used
    while len(words) > 4 and measure(size)(words) > space:
        words = words[:-4].rstrip() + "..."
    write(surface, words, x + width - pad, y + pad, size, color, 1)

    track = pg.Rect(bar_track(layout))
    end = max(1, p["end"])
    meter(surface, track, p["position"] / end, DONE)
    if len(p["expected"]) * 6 < track.width:  # more would hide the bar
        for place in p["expected"]:
            at = track.x + round((track.width - 3) * place / end)
            color = {True: GOOD, False: BAD, None: DIM}[p["matches"].get(place)]
            tall = track.height if p["matches"].get(place) is not False else track.height + 6
            surface.fill(color, (at, track.y, 3, tall))
    pg.draw.rect(surface, EDGE, track, 1)
