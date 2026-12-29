"""What covers the map for a while: the help, the pack, the character, and the first question."""

import pygame as pg

from . import heaps, pages
from .ink import ACCENT, CHOSEN, DIM, TEXT, font, measure, panel, row, shade, shortened, write
from .layout import Layout, wrap
from .panels import compass


def paint(surface, layout: Layout, scene) -> None:
    shade(surface, 150 if scene.sheet == "start" else 170)
    {"pack": _pack, "character": _character, "start": _start}[scene.sheet](surface, layout, scene)


def _frame(surface, layout: Layout, title: str, wide: int, tall: int, note: str = "") -> pg.Rect:
    """An empty sheet in the middle of the window. Returns the room inside, below the title."""
    window, pad, size = surface.get_rect(), layout.pad, layout.text
    rect = pg.Rect(0, 0, min(wide + 4 * pad, window.width - pad), min(tall + 4 * pad + 2 * layout.line,
                                                                       window.height - pad))
    rect.center = window.center
    panel(surface, rect, ACCENT)
    x, y = rect.x + 2 * pad, rect.y + 2 * pad
    used = write(surface, title, x, y, size * 3 // 2, ACCENT)
    if note:
        room = rect.width - 4 * pad - used - pad
        write(surface, shortened(note, room, size), rect.right - 2 * pad, y + size // 4, size, DIM, 1)
    return pg.Rect(x, y + 2 * layout.line, rect.width - 4 * pad, rect.height - 4 * pad - 2 * layout.line)


def _lines(surface, layout: Layout, texts: list[str], x: int, y: int, wide: int, color=TEXT) -> int:
    """Write paragraphs below one another. Returns where the next line goes."""
    for text in texts:
        for part in wrap(text, wide, measure(layout.text)):
            write(surface, part, x, y, layout.text, color)
            y += layout.line
    return y


def _keys(surface, layout: Layout, box: pg.Rect, text: str) -> int:
    """The keys that work here, at the foot. Returns where they begin."""
    parts = wrap(text, box.width, measure(layout.text))
    top = box.bottom - len(parts) * layout.line
    for i, part in enumerate(parts):
        write(surface, part, box.x, top + i * layout.line, layout.text, DIM)
    return top


def _pack(surface, layout: Layout, scene) -> None:
    view, size, line, pad = scene.view, layout.text, layout.line, layout.pad
    items, c = view["pack"], view["character"]
    note = f"{pages.load_words(c)}" + (", slowed" if pages.slowed(c) else "")
    wide = 38 * size
    tall = (max(4, len(items)) + 9) * line
    box = _frame(surface, layout, "Your pack", wide, tall, note)
    if not scene.playing:
        keys = "Up and down: choose.  i: close"
    elif items:
        keys = "d: drop one.  D: drop all of it." + "  e: eat." * items[scene.row]["edible"] + "  i or Esc: close"
    else:
        keys = "i or Esc: close"
    foot = _keys(surface, layout, box, keys) - pad
    if not items:
        words = "It is empty. g gathers what grows or lies beside you; t takes what lies at your feet."
        _lines(surface, layout, [words], box.x, box.y, box.width)
        return
    # What is known of the chosen one goes at the foot; the list gets what is left, and scrolls.
    about = [part for text in pages.about_item(items[scene.row], view["world"]["number"])
             for part in wrap(text, box.width, measure(size))]
    room = max(2, (foot - box.y - pad) // line - min(len(about), 7))
    first = max(0, min(scene.row - room // 2, len(items) - room))
    y = box.y
    for i, item in enumerate(items[first : first + room], first):
        if i == scene.row:
            row(surface, box.x, y, box.width, line, size)
        icon = heaps.icon(*heaps.look_of(item), heaps.amount(item["count"]), line - 2)
        surface.blit(icon, (box.x, y - (line - 2 - font(size).get_height()) // 2))
        weight = write(surface, pages.kg(item["weight"]), box.right, y, size, DIM, 1)
        x = box.x + line + pad // 2
        x += write(surface, f"{item['count']} x ", x, y, size, DIM)
        name = shortened(item["name"], box.right - x - weight - pad, size)
        x += write(surface, name, x, y, size)
        known = item["known"].replace("something you know inside out", "known inside out")
        if x + measure(size)(known) + 2 * pad < box.right - weight:
            write(surface, known, box.right - max(weight, 5 * size) - pad, y, size, DIM, 1)
        y += line
    if len(items) > room:
        write(surface, f"{scene.row + 1} of {len(items)}", box.right, box.y - line, size, DIM, 1)
    y += pad
    pg.draw.line(surface, CHOSEN, (box.x, y - pad // 2), (box.right, y - pad // 2))
    for part in about[: max(0, (foot - y) // line)]:
        write(surface, part, box.x, y, size)
        y += line


def _character(surface, layout: Layout, scene) -> None:
    view, size, line, pad = scene.view, layout.text, layout.line, layout.pad
    c = view["character"]
    stats, skills = pages.stat_rows(c), pages.skill_rows(c)
    most = min(surface.get_width() - pad, 52 * size) - 4 * pad
    # Side by side if there is room, or else the skills below, in fewer words.
    aside = most >= 42 * size
    top = [part for text in (pages.who(c), *pages.body_lines(view)) for part in wrap(text, most, measure(size))]
    rows = max(len(stats), len(skills)) if aside else len(stats) + 1 + len(skills)
    tall = (len(top) + 1 + rows + 1 + 1) * line + 2 * pad
    box = _frame(surface, layout, "You", most, tall)
    foot = _keys(surface, layout, box, "Skills grow by doing, and base stats slowly with them.  c or Esc: close") - pad
    y = box.y
    for part in top:
        write(surface, part, box.x, y, size)
        y += line
    y += pad
    half = (box.width - 2 * pad) // 2 if aside else box.width
    end = _table(surface, layout, "Base stats", stats, box.x, y, half, foot)
    x, y = (box.x + half + 2 * pad, y) if aside else (box.x, end + pad // 2)
    if skills:
        _table(surface, layout, "Skills", skills, x, y, half, foot)
    else:
        write(surface, "Skills", x, y, size, ACCENT)
        write(surface, "none to speak of yet", x, y + line, size, DIM)


def _table(surface, layout: Layout, title: str, rows: list, x: int, y: int, wide: int, foot: int) -> int:
    size, line = layout.text, layout.line
    write(surface, title, x, y, size, ACCENT)
    y += line
    number = x + max(measure(size)(name) for name, _, _ in rows) + layout.pad + size
    for i, (name, value, words) in enumerate(rows):
        if y + 2 * line > foot and i < len(rows) - 1:
            write(surface, "and " + ", ".join(f"{name} {value}" for name, value, _ in rows[i:]), x, y, size, DIM)
            return y + line
        write(surface, name, x, y, size)
        write(surface, value, number, y, size, TEXT, 1)
        write(surface, shortened(words, x + wide - number - layout.pad, size), number + layout.pad, y, size, DIM)
        y += line
    return y


def _start(surface, layout: Layout, scene) -> None:
    size, line, pad = layout.text, layout.line, layout.pad
    wide = min(27 * size, surface.get_width() - 5 * pad)
    about_room = max(len([part for text in pages.about_background(name) for part in wrap(text, wide, measure(size))])
                     for name in pages.CHOICES)
    tall = line + pad + (len(pages.CHOICES) + about_room + 1) * line + 3 * pad
    box = _frame(surface, layout, "Who were you?", wide, tall)
    y = _lines(surface, layout, ["It is where you begin, not what you will stay."], box.x, box.y, box.width, DIM) + pad
    for i, name in enumerate(pages.CHOICES):
        if i == scene.row:
            row(surface, box.x, y, box.width, line, size)
        write(surface, str(i + 1), box.x, y, size, DIM)
        write(surface, name, box.x + 3 * size // 2, y, size, ACCENT if i == scene.row else TEXT)
        y += line
    y += pad
    pg.draw.line(surface, CHOSEN, (box.x, y - pad // 2), (box.right, y - pad // 2))
    _lines(surface, layout, pages.about_background(pages.CHOICES[scene.row]), box.x, y, box.width)
    _keys(surface, layout, box, "Up and down: choose.  Enter: begin")


# ---- help --------------------------------------------------------------------


def help_pages(layout: Layout, height: int, lines: list, compass_: bool) -> list[list]:
    """The help cut into as many pages as a window this high needs. The first has the movement keys, if any."""
    room = max(3, (height - layout.pad) // layout.line - 5)
    first = max(3, room - _compass_lines(layout)) if compass_ else room
    if len(lines) <= first:
        return [lines]
    return [lines[:first], *(lines[i : i + room] for i in range(first, len(lines), room))]


def _compass_lines(layout: Layout) -> int:
    return -(-(6 * layout.text + layout.pad) // layout.line)


def help_(surface, layout: Layout, scene) -> None:
    shade(surface)
    size, line, pad = layout.text, layout.line, layout.pad
    with_compass = scene.compass and not scene.looking and not scene.sheet
    parts = help_pages(layout, surface.get_height(), scene.help, with_compass)
    page = min(scene.page, len(parts) - 1)
    with_compass = with_compass and page == 0
    first = max(measure(size)(name) for name, _ in scene.help) + 2 * pad
    second = max(measure(size)(text) for _, text in scene.help)
    tall = (len(parts[page]) + _compass_lines(layout) * with_compass) * line
    note = f"{page + 1} of {len(parts)}: any key goes on" if page + 1 < len(parts) else "Any key closes this"
    box = _frame(surface, layout, "Keys", first + second, tall, note)
    x, y = box.topleft
    if with_compass:
        key = size * 2
        compass(surface, x, y, key)
        label = x + 3 * key + 2 * pad
        words = "Each key moves you the way it points. Diagonals need no numpad: use the four corners."
        _lines(surface, layout, [words], label, y, box.right - label)
        y += _compass_lines(layout) * line
    for name, text in parts[page]:
        write(surface, name, x, y, size, ACCENT)
        write(surface, shortened(text, box.right - x - first, size), x + first, y, size)
        y += line
