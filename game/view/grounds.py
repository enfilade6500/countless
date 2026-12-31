"""What one walks on or runs into: soils, water, rock and walls. Each has marks of its own in its own colour.

Ground is calm and covers its cell. Rock and walls are lighter raised blocks, so what is in the way shows at a glance.
Marks are placed by hand and never by chance.
"""

from .canvas import Canvas, Colour, brightness, ground_tone, lit, rock_tone, toned

DARK, LIGHT = 0.76, 1.24  # marks on the ground, against its own colour
ROCKY = ("rock", "masonry")
WET = ("shallow", "deep")


def tone(form: str, name: str, colour: Colour) -> Colour:
    """A material's colour, brought within limits."""
    if form in ROCKY:
        return rock_tone(colour)
    if form in WET:
        if "lava" in name:
            return toned(colour, 100 if form == "deep" else 78, 1.1)
        level = 0.4 * brightness(colour)
        return toned(colour, 58 + level if form == "shallow" else 24 + level, 1.0)
    return ground_tone(colour)


def draw(name: str, form: str, colour: Colour) -> Canvas:
    base = tone(form, name, colour)
    canvas = Canvas(base)
    if form == "masonry":
        _masonry(canvas, base)
    elif form == "rock":
        _rock(canvas, base, name)
    elif form in WET:
        (_lava if "lava" in name else _water)(canvas, base, form == "deep")
    else:
        marks_of(name, form)(canvas, base)
    return canvas


# ---- soils -------------------------------------------------------------------


def _dots(c: Canvas, colour: Colour, places, size: float) -> None:
    for x, y in places:
        c.oval(colour, x, y, size)


def _wave(c: Canvas, colour: Colour, x: float, y: float, wide: float, high: float, thick: float) -> None:
    c.line(colour, [(x + wide * i / 8, y - high * (0, 0.7, 1, 0.7, 0, -0.7, -1, -0.7, 0)[i]) for i in range(9)], thick)


def _tuft(c: Canvas, colour: Colour, x: float, y: float, tall: float, thick: float = 0.045) -> None:
    for lean in (-0.5, 0, 0.5):
        c.line(colour, [(x, y), (x + lean * tall, y - tall * (1 - abs(lean) * 0.4))], thick)


def _soil(c, base):
    _dots(c, lit(base, DARK), ((0.2, 0.25), (0.65, 0.15), (0.45, 0.55), (0.85, 0.6), (0.2, 0.8), (0.65, 0.88)), 0.05)
    _dots(c, lit(base, LIGHT), ((0.42, 0.3), (0.82, 0.35), (0.15, 0.52), (0.62, 0.7)), 0.035)


def _dry(c, base):
    _dots(c, lit(base, LIGHT), ((0.2, 0.2), (0.75, 0.3), (0.35, 0.75), (0.85, 0.8)), 0.05)
    c.line(lit(base, DARK), [(0.4, 0.3), (0.5, 0.45), (0.45, 0.6)], 0.035)
    c.line(lit(base, DARK), [(0.5, 0.45), (0.65, 0.55)], 0.035)


def _clay(c, base):
    for x, y in ((0.15, 0.25), (0.55, 0.5), (0.15, 0.75)):
        c.line(lit(base, 0.84), [(x, y), (x + 0.3, y)], 0.06)


def _silt(c, base):
    for y in (0.2, 0.5, 0.8):
        c.line(lit(base, 0.84), [(0.12, y), (0.88, y)], 0.035)


def _peat(c, base):
    for x, y in ((0.12, 0.2), (0.6, 0.2), (0.35, 0.5), (0.12, 0.8), (0.6, 0.8)):
        c.line(lit(base, 1.4), [(x, y), (x + 0.26, y)], 0.045)


def _wet_peat(c, base):
    _peat(c, base)
    c.oval((58, 74, 82), 0.5, 0.5, 0.28, 0.15)


def _mud(c, base):
    for x, y, wide in ((0.33, 0.3, 0.22), (0.66, 0.7, 0.24)):
        c.oval(lit(base, 1.35), x, y, wide, wide * 0.6)
        c.oval(lit(base, 0.6), x, y + 0.02, wide - 0.05, wide * 0.6 - 0.05)


def _cracked(c, base):
    dark = lit(base, 0.55)
    for way in ([(0, 0.35), (0.35, 0.42), (0.6, 0.3), (1, 0.35)], [(0.35, 0.42), (0.42, 0.72), (0.35, 1)],
                [(0.42, 0.72), (0.75, 0.7), (1, 0.8)], [(0.35, 0), (0.6, 0.3)], [(0, 0.8), (0.42, 0.72)]):
        c.line(dark, way, 0.045)


def _sand(c, base):
    for y in (0.2, 0.52, 0.84):
        _wave(c, lit(base, 0.86), 0.1, y, 0.8, 0.045, 0.04)


def _dunes(c, base):
    for y in (0.42, 0.88):
        c.area(lit(base, 1.16), [(0, y), (0.25, y - 0.22), (0.55, y - 0.28), (0.8, y - 0.2), (1, y)])
        c.area(lit(base, 0.74), [(0, y), (0.55, y - 0.28), (0.5, y - 0.12), (0.7, y - 0.03), (1, y)])


def _gravel(c, base):
    for i, (x, y) in enumerate(((0.17, 0.18), (0.5, 0.14), (0.82, 0.22), (0.33, 0.42), (0.67, 0.46), (0.14, 0.66),
                                (0.48, 0.74), (0.84, 0.72), (0.25, 0.9), (0.68, 0.93))):
        c.oval(lit(base, 0.6), x, y + 0.025, 0.085, 0.07)
        c.oval(lit(base, (1.3, 1.1)[i % 2]), x, y, 0.08, 0.062)


def _scree(c, base):
    for x, y, size, turn in ((0.28, 0.27, 0.23, 0.2), (0.74, 0.35, 0.21, 1.0), (0.34, 0.72, 0.22, 0.7),
                             (0.78, 0.8, 0.17, 0.1)):
        c.stone(lit(base, 1.05), x, y, size, size * 0.85, turn, 3 if size > 0.2 else 4)


def _rubble(c, base):
    c.stone(lit(base, 1.1), 0.3, 0.32, 0.24, 0.2, 0.8, 4)
    c.stone(lit(base, 1.0), 0.76, 0.28, 0.17, 0.16, 0.5, 5)
    c.stone(lit(base, 1.1), 0.66, 0.72, 0.27, 0.2, 0.6, 4)
    c.stone(lit(base, 0.95), 0.2, 0.76, 0.15, 0.14, 0.2, 5)


def _turf(c, base):
    for x, y in ((0.25, 0.3), (0.72, 0.42), (0.35, 0.68), (0.8, 0.88)):
        _tuft(c, lit(base, 1.28), x, y, 0.13)


def _grass(c, base):
    for i, (x, y) in enumerate(((0.22, 0.42), (0.6, 0.36), (0.86, 0.62), (0.4, 0.78), (0.74, 0.95), (0.12, 0.92))):
        _tuft(c, lit(base, (1.36, 1.2)[i % 2]), x, y, 0.24)


def _dry_grass(c, base):
    for i, (x, y) in enumerate(((0.1, 0.4), (0.4, 0.32), (0.68, 0.45), (0.2, 0.75), (0.5, 0.7), (0.78, 0.85),
                                (0.35, 0.97))):
        c.line(lit(base, (1.3, 0.78)[i % 2]), [(x, y), (x + 0.16, y - 0.24)], 0.045)


def _stony_turf(c, base):
    _tuft(c, lit(base, 1.28), 0.7, 0.32, 0.14)
    _tuft(c, lit(base, 1.28), 0.28, 0.9, 0.14)
    grey = toned((132, 128, 120), brightness(base) * 1.3)
    c.stone(grey, 0.28, 0.35, 0.15, 0.12)
    c.stone(grey, 0.72, 0.72, 0.17, 0.13)


def _moss(c, base):
    for x, y, size in ((0.26, 0.26, 0.2), (0.72, 0.3, 0.22), (0.46, 0.66, 0.22), (0.85, 0.8, 0.15), (0.12, 0.82, 0.15)):
        c.oval(lit(base, 0.8), x, y + 0.03, size, size * 0.8)
        c.oval(lit(base, 1.2), x, y - 0.01, size * 0.86, size * 0.66)


def _leaves(c, base):
    level = brightness(base) * 1.2
    kinds = [toned(hue, level) for hue in ((168, 78, 40), (168, 132, 58), (124, 96, 60))]
    for i, (x, y, turn) in enumerate(((0.08, 0.3, 0.6), (0.45, 0.2, -0.4), (0.7, 0.42, 1.0), (0.15, 0.55, -0.6),
                                      (0.5, 0.75, 0.5), (0.1, 0.92, 0.2), (0.7, 0.72, -0.7))):
        c.leaf(kinds[i % 3], x, y, 0.27, 0.14, turn)


def _needles(c, base):
    for i, (x, y, dx, dy) in enumerate(((0.1, 0.15, 0.2, 0.12), (0.5, 0.1, 0.1, 0.2), (0.75, 0.3, 0.17, -0.14),
                                        (0.15, 0.5, 0.2, -0.1), (0.45, 0.45, 0.22, 0.08), (0.8, 0.55, 0.05, 0.22),
                                        (0.12, 0.72, 0.12, 0.18), (0.4, 0.85, 0.2, -0.14), (0.66, 0.85, 0.22, 0.05))):
        c.line(lit(base, (1.35, 0.7)[i % 2]), [(x, y), (x + dx, y + dy)], 0.03)


def _lichen(c, base):
    for x, y, size in ((0.3, 0.3, 0.2), (0.74, 0.62, 0.22)):
        c.oval(lit(base, 1.22), x, y, size, size * 0.8, 0.05)
        c.oval(lit(base, 1.22), x, y, size * 0.4)
    _dots(c, lit(base, 0.78), ((0.75, 0.2), (0.25, 0.75), (0.45, 0.9)), 0.05)


def _snow(c, base):
    _dots(c, lit(base, 1.14), ((0.25, 0.3), (0.7, 0.2), (0.5, 0.6), (0.85, 0.75), (0.2, 0.82)), 0.045)


def _deep_snow(c, base):
    blue = toned((120, 146, 186), brightness(base) * 0.74)
    for x, y in ((0.08, 0.38), (0.4, 0.68), (0.04, 0.98)):
        c.line(blue, [(x, y), (x + 0.14, y - 0.12), (x + 0.32, y - 0.15), (x + 0.5, y)], 0.06)


def _ice(c, base):
    for x, y, long in ((0.15, 0.6, 0.4), (0.3, 0.7, 0.25), (0.6, 0.9, 0.3)):
        c.line(lit(base, 1.3), [(x, y), (x + long, y - long)], 0.045)


def _ash(c, base):
    _dots(c, lit(base, 1.45), ((0.2, 0.2), (0.55, 0.35), (0.85, 0.15), (0.3, 0.6), (0.75, 0.65), (0.5, 0.88)), 0.04)


def _cinders(c, base):
    for i, (x, y) in enumerate(((0.2, 0.2), (0.6, 0.15), (0.85, 0.45), (0.4, 0.45), (0.15, 0.7), (0.6, 0.72),
                                (0.88, 0.88), (0.35, 0.92))):
        c.area(lit(base, (0.5, 1.45)[i % 2]), [(x - 0.09, y + 0.06), (x, y - 0.09), (x + 0.09, y + 0.05)])


def _frozen(c, base):
    pale = toned((200, 214, 228), brightness(base) * 1.4)
    for x, y in ((0.3, 0.32), (0.7, 0.7)):
        for dx, dy in ((0.15, 0), (0.075, 0.13), (-0.075, 0.13)):
            c.line(pale, [(x - dx, y - dy), (x + dx, y + dy)], 0.035)


def _cave(c, base):
    c.line(lit(base, DARK), [(0.1, 0.35), (0.35, 0.22), (0.6, 0.3)], 0.045)
    c.line(lit(base, DARK), [(0.4, 0.75), (0.65, 0.62), (0.92, 0.72)], 0.045)


def _flags(c, base):
    c.box(lit(base, 0.6), 0, 0, 1, 1)
    for x, y, wide, share in ((0.03, 0.03, 0.55, 1.1), (0.64, 0.03, 0.33, 0.98), (0.03, 0.53, 0.33, 0.98),
                              (0.42, 0.53, 0.55, 1.1)):
        c.box(lit(base, share), x, y, wide, 0.44)


# What the words in a name say about a ground. The first that fits counts.
MARKS = (
    ("cracked", _cracked), ("flagstone", _flags), ("rubble", _rubble), ("scree", _scree), ("gravel", _gravel),
    ("dune", _dunes), ("sand", _sand), ("stony turf", _stony_turf), ("turf", _turf), ("dry grass", _dry_grass),
    ("grass", _grass), ("moss", _moss), ("needle", _needles), ("leaf", _leaves), ("lichen", _lichen),
    ("deep snow", _deep_snow), ("snow", _snow), ("ice", _ice), ("ash drift", _dunes), ("ash", _ash),
    ("cinder", _cinders), ("mud", _mud), ("wet peat", _wet_peat), ("peat", _peat), ("silt", _silt), ("clay", _clay),
    ("frozen", _frozen), ("dry", _dry), ("cave", _cave), ("floor", _cave), ("loam", _soil), ("soil", _soil),
)


def marks_of(name: str, form: str = "ground"):
    return next((marks for word, marks in MARKS if word in name), _scree if form == "rough" else _soil)


# ---- water -------------------------------------------------------------------


def _water(c, base, deep):
    """Pale waves mark all water, whatever its colour. Shallow water is light; deep water dark, with double waves."""
    foam = toned((190, 214, 228), brightness(base) * (1.7 if deep else 1.5) + 14)
    if deep:
        for x, y in ((0.08, 0.3), (0.42, 0.74)):
            _wave(c, foam, x, y, 0.5, 0.05, 0.05)
            _wave(c, foam, x, y + 0.13, 0.5, 0.05, 0.05)
    else:
        _wave(c, foam, 0.08, 0.32, 0.48, 0.06, 0.06)
        _wave(c, foam, 0.44, 0.74, 0.48, 0.06, 0.06)


def _lava(c, base, deep):
    glow = (255, 206, 96)
    if deep:
        _wave(c, glow, 0.1, 0.32, 0.5, 0.06, 0.08)
        _wave(c, glow, 0.4, 0.74, 0.5, 0.06, 0.08)
    else:  # a crust, with fire in its cracks
        c.box((62, 44, 42), 0, 0, 1, 1)
        for way in ([(0, 0.3), (0.4, 0.45), (1, 0.3)], [(0.4, 0.45), (0.5, 1)], [(0.4, 0), (0.4, 0.45)]):
            c.line(toned(base, 132, 1.2), way, 0.09)


# ---- rock and walls ----------------------------------------------------------


def _raised(c: Canvas, base: Colour) -> None:
    """Lit from the top left, so that a block stands up from the ground."""
    edge = 0.09
    c.area(lit(base, 1.28), [(0, 0), (1, 0), (1 - edge, edge), (edge, edge), (edge, 1 - edge), (0, 1)])
    c.area(lit(base, 0.5), [(1, 1), (0, 1), (edge, 1 - edge), (1 - edge, 1 - edge), (1 - edge, edge), (1, 0)])


def _speckled(c, base):
    _dots(c, lit(base, 0.7), ((0.25, 0.28), (0.55, 0.22), (0.76, 0.42), (0.38, 0.52), (0.64, 0.68), (0.26, 0.76)),
          0.045)
    _dots(c, lit(base, 1.25), ((0.4, 0.34), (0.7, 0.26), (0.24, 0.5), (0.52, 0.62), (0.44, 0.8), (0.78, 0.76)), 0.035)


def _columns(c, base):
    for x in (0.36, 0.64):
        c.line(lit(base, 0.62), [(x, 0.13), (x, 0.87)], 0.05)


def _pitted(c, base):
    for x, y in ((0.32, 0.32), (0.66, 0.4), (0.4, 0.68), (0.72, 0.74)):
        c.oval(lit(base, 0.68), x, y, 0.075, 0.055)


def _layered(c, base):
    for y in (0.3, 0.5, 0.7):
        c.line(lit(base, 0.78), [(0.15, y), (0.85, y)], 0.05)


def _sheets(c, base):
    for x in (0.18, 0.38, 0.58):
        c.line(lit(base, 0.68), [(x, 0.82), (x + 0.24, 0.18)], 0.04)


def _banded(c, base):
    c.box(lit(base, 0.76), 0.09, 0.26, 0.82, 0.14)
    c.box(lit(base, 1.18), 0.09, 0.4, 0.82, 0.1)
    c.box(lit(base, 0.76), 0.09, 0.62, 0.82, 0.14)


def _veined(c, base, vein: Colour | None = None):
    vein = vein or lit(base, 0.7)
    c.line(vein, [(0.15, 0.4), (0.4, 0.35), (0.6, 0.6), (0.86, 0.62)], 0.055)
    c.line(vein, [(0.4, 0.35), (0.52, 0.16)], 0.045)


def _glittering(c, base):
    for x, y in ((0.3, 0.3), (0.7, 0.42), (0.42, 0.7)):
        for dx, dy in ((0.09, 0), (0, 0.09)):
            c.line(lit(base, 1.5), [(x - dx, y - dy), (x + dx, y + dy)], 0.03)


def _flinty(c, base):
    for x, y in ((0.28, 0.35), (0.55, 0.35), (0.42, 0.68), (0.72, 0.68)):
        c.oval(lit(base, 0.55), x, y, 0.08, 0.045)


def _crumbling(c, base):
    for y in (0.32, 0.52, 0.72):
        c.line(lit(base, 0.65), [(0.16, y), (0.4, y)], 0.045)
        c.line(lit(base, 0.65), [(0.55, y + 0.06), (0.84, y + 0.06)], 0.045)


def _facets(c, base):
    c.area(lit(base, 1.2), [(0.09, 0.09), (0.91, 0.09), (0.45, 0.5)])
    c.area(lit(base, 0.8), [(0.91, 0.09), (0.91, 0.91), (0.45, 0.5)])


def _glass(c, base):
    c.area(lit(base, 1.7), [(0.2, 0.62), (0.62, 0.2), (0.74, 0.2), (0.2, 0.74)])
    c.line(lit(base, 1.7), [(0.42, 0.8), (0.8, 0.42)], 0.04)


def _pebbled(c, base):
    for x, y, size in ((0.32, 0.34, 0.14), (0.68, 0.32, 0.1), (0.62, 0.66, 0.16), (0.28, 0.72, 0.09)):
        c.oval(lit(base, 0.62), x, y + 0.02, size, size * 0.8)
        c.oval(lit(base, 1.22), x, y - 0.01, size * 0.9, size * 0.7)


def _marbled(c, base):
    _veined(c, base, toned((130, 132, 146), brightness(base) * 0.72))


def _moonlit(c, base):
    c.oval(lit(base, 1.2), 0.5, 0.5, 0.27)
    c.oval(lit(base, 1.45), 0.5, 0.5, 0.14)


def _bloody(c, base):
    _veined(c, base, (206, 58, 48))


def _starry(c, base):
    _facets(c, base)
    _glittering(c, base)


ROCKS = {
    "granite": _speckled, "basalt": _columns, "limestone": _pitted, "sandstone": _layered, "slate": _sheets,
    "marble": _marbled, "gneiss": _banded, "schist": _glittering, "chalk": _flinty, "shale": _crumbling,
    "rhyolite": _facets, "quartzite": _facets, "tuff": _pitted, "conglomerate": _pebbled, "serpentine": _veined,
    "obsidian": _glass, "moonstone": _moonlit, "bloodstone": _bloody, "star iron": _starry,
}


def _rock(c, base, name):
    ROCKS.get(name, _speckled)(c, base)
    _raised(c, base)


def _masonry(c, base):
    c.box(lit(base, 0.5), 0, 0, 1, 1)
    for row, cuts in enumerate(((0, 0.5, 1), (0, 0.25, 0.75, 1), (0, 0.5, 1))):
        for x, end in zip(cuts, cuts[1:], strict=False):
            top = row / 3
            c.box(lit(base, 1.25), x + 0.025, top + 0.025, end - x - 0.05, 1 / 3 - 0.05)
            c.box(base, x + 0.025, top + 0.07, end - x - 0.05, 1 / 3 - 0.095)
