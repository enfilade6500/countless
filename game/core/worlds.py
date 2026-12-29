"""What each world is like: its laws, substances, biomes and species.

A `Nature` is a pure function of the run's seed and the world's number. World 0
is home, the plain caves. Every other world is drawn from the lists below.

Nothing here is scaled to the player or to the world's number. A world may be
gentle or murderous, and nothing says which.

Things act through a few shared properties: what can be walked on or seen
through, what harms, slows or mends, and who is immune to what. New systems
should use the same properties, so that they combine with the ones already here.
"""

from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from .rng import Rng, derive
from .rules import CHASE_RANGE, KINDS, MAX_SPAWNS_PER_CHUNK, PLAYER_REGEN, SIGHT
from .state import FLOOR, PORTAL, WALL

HOME = 0


@dataclass(frozen=True)
class Material:
    """What a cell is made of. A tile code is a place in the world's list of materials."""

    name: str
    glyph: str
    colour: tuple[int, int, int]
    walk: bool = True  # on foot
    see: bool = True  # light passes
    liquid: bool = False
    harm: int = 0  # damage per turn to those who are not immune
    element: str = ""  # what kind of harm
    slow: bool = False  # a step into it takes two turns
    mend: int = 0  # health per turn


@dataclass(frozen=True)
class Species:
    name: str
    glyph: str
    colour: tuple[int, int, int]
    look: str  # what can be seen of it, in words
    hp: int
    damage: tuple[int, int]
    regen: int  # turns per health point
    memory: int  # turns it keeps chasing, or fleeing, after losing the player
    speed: int = 2  # actions in two turns
    temper: str = "hunter"  # see _TEMPERS
    notices: int = SIGHT  # how near the player must be
    scent: bool = False  # notices without seeing
    movement: str = "walks"  # walks, swims, flies, burrows or stays (rooted to its place)
    reach: int = 1  # above 1 it attacks from a distance, if it can see
    drains: bool = False  # heals by what it deals
    immune: frozenset[str] = frozenset()  # elements
    prey: frozenset[str] = frozenset()  # species it attacks when beside them
    group: tuple[int, int] = (1, 1)
    enters: bytes = b""  # for each tile code, whether it goes there


@dataclass(frozen=True)
class Biome:
    name: str
    pattern: str  # how solid ground is laid out; see generate.py
    density: int  # how much of it, out of 256
    solid: int  # tile codes
    ground: int
    bias: int = 0  # a larger one covers more of the world
    wet: int = 0  # how much liquid, out of 256
    patch: int = 0  # the tile code of what grows or lies here, 0 for nothing
    cover: int = 0  # how much of that, out of 256
    dwellers: tuple[tuple[str, int], ...] = ()  # species and their weight


@dataclass(frozen=True)
class Nature:
    number: int
    name: str
    key: int  # every random choice about this world starts from it
    sight: int  # what is nearer than this can be seen
    regen: int  # turns in which the player heals one point; 0 for never
    materials: tuple[Material, ...]
    biomes: tuple[Biome, ...]
    species: dict[str, Species]
    crowding: int = MAX_SPAWNS_PER_CHUNK  # most groups of creatures in a chunk
    shallow: int = 0  # tile codes of the world's liquid, 0 if it has none
    deep: int = 0
    # Lookup tables by tile code, made from the materials.
    walk: bytes = field(default=b"", repr=False)
    slow: bytes = field(default=b"", repr=False)  # empty if nothing slows
    see: np.ndarray = field(default=None, repr=False)
    safe: np.ndarray = field(default=None, repr=False)  # walkable and harmless


@lru_cache(maxsize=256)
def nature(seed: int, number: int) -> Nature:
    return _home(seed) if number == HOME else _imagine(seed, number)


def destination(seed: int, number: int, x: int, y: int) -> int:
    """Where the portal at that place leads. Never home, and never the same world."""
    found = 1 + derive(seed, "portal", number, x, y) % 999_999
    return found if found != number else found + 1


def _finish(world: Nature) -> Nature:
    """Fill in the tables, and work out where each species can go."""
    materials = world.materials
    walk = bytes(m.walk for m in materials).ljust(256, b"\0")
    species = {}
    for s in world.species.values():
        species[s.name] = replace(s, enters=bytes(_enters(s, m) for m in materials).ljust(256, b"\0"))
    return replace(
        world, species=species, walk=walk,
        slow=bytes(m.slow for m in materials).ljust(256, b"\0") if any(m.slow for m in materials) else b"",
        see=np.frombuffer(bytes(m.see for m in materials).ljust(256, b"\0"), np.uint8),
        safe=np.frombuffer(bytes(m.walk and not m.harm for m in materials).ljust(256, b"\0"), np.uint8),
    )


def _enters(species: Species, material: Material) -> bool:
    if species.movement == "burrows":
        return not material.liquid
    if species.movement == "flies":
        return material.walk or material.liquid
    if species.movement == "swims":
        return material.liquid
    return material.walk and (not material.harm or material.element in species.immune)


# ---- home --------------------------------------------------------------------

_BASE = (
    Material("wall", "#", (154, 136, 112), walk=False, see=False),
    Material("floor", ".", (74, 68, 62)),
    Material("portal", ">", (150, 110, 230)),
)
assert (WALL, FLOOR, PORTAL) == (0, 1, 2)

GOBLIN = Species(
    "goblin", "g", (120, 180, 90), "a wiry goblin with a chipped knife",
    hp=KINDS["goblin"]["hp"], damage=KINDS["goblin"]["damage"],
    regen=KINDS["goblin"]["regen"], memory=KINDS["goblin"]["memory"],
)


def _home(seed: int) -> Nature:
    return _finish(Nature(
        number=HOME, name="Home", key=derive(seed, "world", HOME), sight=SIGHT, regen=PLAYER_REGEN,
        materials=_BASE,
        biomes=(Biome("Old Caves", "caves", 108, WALL, FLOOR, dwellers=(("goblin", 1),)),),
        species={"goblin": GOBLIN},
    ))


# ---- other worlds --------------------------------------------------------------

_ELEMENTS = ("heat", "cold", "acid", "spores", "shock")

# (name, element it carries if it harms)
_LIQUIDS = (
    ("water", "cold"), ("brine", "acid"), ("tar", "heat"), ("quicksilver", "acid"), ("black milk", "spores"),
    ("molten glass", "heat"), ("liquid light", "shock"), ("sap", "spores"), ("ink", "cold"), ("honey", "heat"),
    ("blood", "acid"), ("slush", "cold"),
)
_PATCHES = (
    "moss", "ash", "frost", "glowing fungus", "salt crust", "red lichen", "glass sand", "soft mould", "embers",
    "blue flowers", "bone dust", "wet clay", "spider silk", "rust", "pollen", "pale roots", "static dust",
    "sugar", "scales", "warm fog", "eggshell", "singing pebbles",
)
_GROWTHS = ("tall reeds", "hanging curtains", "thick steam", "giant ferns", "drifting veils", "hollow stalks",
            "dense bramble", "standing smoke")
_SOLIDS = ("basalt", "limestone", "bone", "red brick", "packed ice", "iron", "coral", "salt", "obsidian", "wax",
           "petrified wood", "sandstone", "chitin", "slate")
_CLEAR_SOLIDS = ("crystal", "clear ice", "green glass", "amber")
_TREES = ("pines", "bone trees", "giant mushrooms", "coral trees", "iron thorns", "wax trees", "weeping trees",
          "stone pillars", "ribs", "cactus")
_GROUNDS = ("soil", "sand", "grey dust", "cracked clay", "grass", "black gravel", "snow", "tiles", "peat", "shale",
            "ochre earth", "cinders")
_BIOME_WORDS = ("Quiet", "Hollow", "Drowned", "Pale", "Burning", "Broken", "Humming", "Endless", "Crooked", "Glass",
                "Rusted", "Silver", "Forgotten", "Blind", "Sunken", "Painted", "Thirsty", "Dreaming", "Split",
                "Velvet", "Bitter", "Shivering")
# How solid ground is laid out: (pattern, least and most density, nouns, whether it is made of trees)
_PATTERNS = (
    ("caves", (96, 112), ("Caves", "Warrens", "Hollows"), False),
    ("scatter", (18, 60), ("Forest", "Grove", "Thicket"), True),
    ("open", (0, 6), ("Plain", "Flats", "Waste"), False),
    ("ridges", (22, 44), ("Canyons", "Ridges", "Folds"), False),
    ("ruins", (120, 210), ("Ruins", "Streets", "Halls"), False),
    ("pillars", (150, 256), ("Colonnade", "Orchard", "Rows"), True),
    ("islands", (0, 10), ("Mire", "Shallows", "Lagoons"), False),
)

_SKINS = ("ashen", "glass", "ember", "pale", "rust", "velvet", "bone", "copper", "moss", "salt", "ink", "amber",
          "frost", "lantern", "thorn", "wax", "silver", "blood", "dust", "opal")
_FEATURES = ("too many eyes", "a split jaw", "no eyes at all", "a lantern in its throat", "long folded arms",
             "a crown of spines", "wet translucent skin", "a mouth in its belly", "bells tied to its legs",
             "a human-looking face", "feathers of thin metal", "a shell carved with marks", "smoke for breath",
             "legs that bend both ways", "a second, smaller head", "slow blinking lights along its back")
_MOVES = {"walks": "walks", "swims": "swims", "flies": "hovers", "burrows": "burrows",
          "stays": "is rooted to the spot"}

# How a creature takes the player. `notices` is limited to its range.
_TEMPERS = {
    "hunter": "attacks on sight",
    "guard": "attacks those who come close",
    "ambusher": "keeps still until something is near, then attacks",
    "calm": "minds its own business until it is hurt",
    "timid": "runs away, and bites if cornered",
}


@dataclass(frozen=True)
class _Form:
    """A body plan. It says roughly what a species is like; the rest is rolled."""

    noun: str
    hp: tuple[int, int]
    damage: tuple[int, int]  # the least and the most its hardest blow can be
    speeds: tuple[int, ...]
    tempers: tuple[str, ...]
    movement: str = "walks"
    group: tuple[int, int] = (1, 1)
    reach: tuple[int, int] = (1, 1)


# No two share a first letter, and none starts with "g", so letters tell species apart.
_FORMS = (
    _Form("crawler", (4, 12), (2, 4), (1, 2, 2), ("hunter", "guard", "calm")),
    _Form("hound", (5, 12), (2, 5), (3, 3, 4), ("hunter",), group=(1, 4)),
    _Form("drifter", (3, 9), (2, 5), (1, 1, 2), ("hunter", "calm", "guard"), "flies"),
    _Form("lurker", (8, 20), (4, 8), (2, 3, 4), ("ambusher",)),
    _Form("ox", (15, 40), (3, 8), (2, 2, 3), ("calm", "calm", "guard"), group=(1, 5)),
    _Form("eel", (4, 12), (2, 5), (2, 3), ("hunter",), "swims", group=(1, 3)),
    _Form("titan", (40, 90), (6, 14), (1, 1, 2), ("hunter", "guard", "calm")),
    _Form("rat", (1, 3), (1, 2), (2, 3), ("hunter", "timid"), group=(3, 6)),
    _Form("moth", (1, 5), (1, 3), (3, 4), ("timid", "hunter", "calm"), "flies", group=(1, 5)),
    _Form("worm", (6, 24), (3, 7), (1, 2), ("hunter", "ambusher"), "burrows"),
    _Form("spitter", (3, 10), (1, 4), (1, 2), ("hunter", "guard"), reach=(3, 6)),
    _Form("bird", (2, 6), (1, 3), (3, 4), ("timid", "calm"), "flies", group=(2, 6)),
    _Form("knight", (12, 28), (3, 7), (2, 2), ("guard", "hunter")),
    _Form("vine", (6, 18), (2, 6), (1,), ("ambusher", "guard"), "stays", reach=(2, 3)),
    _Form("priest", (6, 14), (2, 6), (2,), ("guard", "calm", "hunter"), reach=(4, 6), group=(1, 3)),
)


def _pick(rng: Rng, options):
    return options[rng.below(len(options))]


def _some(rng: Rng, options, count: int) -> list:
    """Different ones, in random order."""
    left = list(options)
    return [left.pop(rng.below(len(left))) for _ in range(min(count, len(left)))]


def _colour(rng: Rng, low: int, high: int) -> tuple[int, int, int]:
    return rng.between(low, high), rng.between(low, high), rng.between(low, high)


def _tint(colour: tuple[int, int, int], other: tuple[int, int, int], share: int) -> tuple[int, int, int]:
    """`share` percent of the other colour. It gives a world's colours something in common."""
    return tuple((a * (100 - share) + b * share) // 100 for a, b in zip(colour, other, strict=True))


def _name(rng: Rng) -> str:
    starts = ("Ka", "Ul", "Ve", "Oro", "Shi", "Mu", "Ta", "Ese", "Qua", "Nim", "Bel", "Ix", "Yo", "Zha", "Hel", "Pri")
    middles = ("ra", "lo", "th", "nne", "shi", "mo", "ri", "du", "xa", "ve", "ssa", "bo")
    ends = ("n", "s", "th", "l", "ra", "mir", "x", "one", "ia", "um", "esh", "or")
    return _pick(rng, starts) + "".join(_pick(rng, middles) for _ in range(rng.between(1, 2))) + _pick(rng, ends)


def _imagine(seed: int, number: int) -> Nature:
    key = derive(seed, "world", number)
    rng = Rng(derive(key, "nature"))
    mood = _colour(rng, 20, 220)
    materials = list(_BASE)

    def add(material: Material) -> int:
        materials.append(replace(material, colour=_tint(material.colour, mood, 25)))
        return len(materials) - 1

    shallow = deep = 0
    if rng.below(100) < 70:
        name, element = _pick(rng, _LIQUIDS)
        colour = _colour(rng, 30, 200)
        harm = rng.between(1, 3) if rng.below(4) == 0 else 0
        shallow = add(Material(f"shallow {name}", "-", colour, liquid=True, slow=rng.below(3) > 0,
                               harm=harm, element=element))
        deep = add(Material(f"deep {name}", "~", _tint(colour, (0, 0, 0), 45), walk=False, liquid=True,
                            harm=harm, element=element))

    glyphs = _some(rng, ":;^=+", 3)
    patches = []
    for name in _some(rng, _PATCHES, rng.between(1, 3)):
        # What it does cannot be told from its name or its glyph.
        roll, look = rng.below(100), Material(name, glyphs.pop(), _colour(rng, 60, 230))
        if roll < 35:
            look = replace(look, harm=rng.between(1, 3), element=_pick(rng, _ELEMENTS))
        elif roll < 50:
            look = replace(look, slow=True)
        elif roll < 62:
            look = replace(look, mend=1)
        patches.append(add(look))
    if rng.below(100) < 45:  # something to hide in
        patches.append(add(Material(_pick(rng, _GROWTHS), '"', _colour(rng, 50, 190), see=False)))

    species = _bestiary(rng, bool(deep))
    natives = [s for s in species.values() if s.movement != "swims"]
    swimmers = [s for s in species.values() if s.movement == "swims"]

    biomes = []
    words = _some(rng, _BIOME_WORDS, 4)
    patterns = [p for p in _PATTERNS if deep or p[0] != "islands"]
    chosen = _some(rng, patterns, rng.between(2, 4))
    natives = _some(rng, natives, len(natives))
    for i, (pattern, (low, high), nouns, trees) in enumerate(chosen):
        colour = _colour(rng, 90, 210)
        if trees:
            solid = Material(_pick(rng, _TREES), "&", colour, walk=False, see=False)
        elif rng.below(6) == 0:
            solid = Material(_pick(rng, _CLEAR_SOLIDS), "*", colour, walk=False)
        else:
            solid = Material(_pick(rng, _SOLIDS), "#", colour, walk=False, see=False)
        ground = Material(_pick(rng, _GROUNDS), ".", _colour(rng, 40, 100))
        # Dealt out in turn, so that every species lives somewhere, and then some live here too.
        homes = natives[i :: len(chosen)] or natives[:1]
        homes += _some(rng, [s for s in natives if s not in homes], rng.between(0, 1))
        dwellers = [(s.name, rng.between(1, 4)) for s in homes]
        wet = 0
        if deep:
            wet = rng.between(120, 160) if pattern == "islands" else _pick(rng, (0, 0, 60, 90, 110))
            wet = wet or (90 if i == 0 else 0)  # a world with a liquid has it somewhere
            if wet:
                dwellers += [(s.name, 2) for s in swimmers]
        biomes.append(Biome(
            f"{words.pop()} {_pick(rng, nouns)}", pattern, rng.between(low, high), add(solid), add(ground),
            bias=rng.between(0, 40), wet=wet,
            patch=_pick(rng, patches), cover=_pick(rng, (40, 70, 90, 120)), dwellers=tuple(dwellers),
        ))

    return _finish(Nature(
        number=number, name=_name(rng), key=key,
        sight=_pick(rng, (3, 4, 5, 6, 7, 8, 8, 8)),
        regen=_pick(rng, (3, 8, 8, 8, 12, 20, 0)),
        materials=tuple(materials), biomes=tuple(biomes), species={"goblin": GOBLIN, **species},
        crowding=rng.between(1, 4), shallow=shallow, deep=deep,
    ))


def _bestiary(rng: Rng, water: bool) -> dict[str, Species]:
    # The whole world leans one way, and each species strays from that. Percent of a form's usual strength.
    wild = _pick(rng, (40, 70, 100, 100, 150, 250))
    forms = [f for f in _FORMS if water or f.movement != "swims"]
    skins = _some(rng, _SKINS, 6)
    found: list[Species] = []
    for form in _some(rng, forms, rng.between(3, 6)):
        strength = wild * rng.between(70, 140) // 100
        hardest = max(1, rng.between(*form.damage) * strength // 100)
        temper, skin = _pick(rng, form.tempers), skins.pop()
        scent = rng.below(4) == 0
        reach = rng.between(*form.reach)
        notices = {"ambusher": 2, "guard": 4}.get(temper) or rng.between(4, CHASE_RANGE - 2 if scent else SIGHT)
        speed = _pick(rng, form.speeds)
        size = max(1, rng.between(*form.hp) * strength // 100)
        found.append(Species(
            name=f"{skin} {form.noun}", glyph=form.noun[0], colour=_colour(rng, 110, 240),
            look=f"{_with_article(_size_word(size), skin)} {skin} {form.noun} with {_pick(rng, _FEATURES)}. "
                 f"It {_MOVES[form.movement]}{_pace_word(speed) if form.movement != 'stays' else ''}",
            hp=size, damage=(max(1, hardest // 3), hardest),
            regen=rng.between(8, 40), memory=rng.between(2, 12), speed=speed, temper=temper,
            notices=max(notices, reach), scent=scent, movement=form.movement, reach=reach,
            drains=rng.below(10) == 0,
            immune=frozenset(e for e in _ELEMENTS if rng.below(100) < 45), group=form.group,
        ))
    # Some eat others, which a clever traveller can use.
    result = {}
    for s in found:
        others = [o.name for o in found if o is not s and o.movement != "swims"]
        prey = _some(rng, others, 1) if s.temper in ("hunter", "ambusher") and rng.below(2) else []
        result[s.name] = replace(s, prey=frozenset(prey))
    return result


def _size_word(hp: int) -> str:
    for limit, word in ((3, "tiny"), (10, "small"), (25, ""), (60, "large")):
        if hp <= limit:
            return word
    return "enormous"


def _with_article(size: str, skin: str) -> str:
    article = "an" if (size or skin)[0] in "aeiou" else "a"
    return f"{article} {size}".rstrip()


def _pace_word(speed: int) -> str:
    return {1: " slowly", 2: "", 3: " quickly", 4: " with alarming speed"}[speed]
