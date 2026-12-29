"""What each world is like: its climate, land, plants and creatures.

A `Nature` is a pure function of the run's seed and the world's number. World 0
is home, the plain caves. Every other world is put together from real rocks,
soils and climates (lands.py), with plants (flora.py) and creatures (fauna.py)
of its own, and now and then something strange.

Nothing here is scaled to the player or to the world's number. A world may be
gentle or murderous, and nothing says which.

Things act through a few shared properties: what can be walked on or seen
through, what harms, slows or mends, and who is immune to what. New systems
should use the same properties, so that they combine with the ones already here.
"""

from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from .fauna import populate
from .flora import grow
from .kinds import FORMS, Material, Species, grows, key, pick, some, vary
from .lands import CLIMATES, CRYSTALS, FUEL, GROUNDS, LANDS, MOODS, ROCKS, ROUGH, STONE, STRANGE_ROCKS, VOLCANIC, Land
from .rng import Rng, derive
from .rules import HOME_SIGHT, KINDS, MAX_SPAWNS_PER_CHUNK, PLAYER_REGEN, SIGHT
from .state import FLOOR, PORTAL, WALL

HOME = 0
THIN, SOLID = 1, 2  # what hides things: a plant does so only where there are more around it
MOST_MATERIALS = 26  # the player's view names them by letter


@dataclass(frozen=True)
class Biome:
    name: str
    ground: int  # tile codes
    solid: int
    rough: int = 0  # another ground that lies in patches, 0 for none
    mix: int = 0  # how much of that, out of 256
    pattern: str = "scatter"  # how the solid lies: scatter, ridges, caves or ruins
    density: int = 0  # how much of it, out of 256
    plants: tuple[tuple[int, int], ...] = ()  # tile code and how common, out of 256
    fill: int = 0  # what closes a place that cannot be reached
    bias: int = 0  # a larger one covers more of the world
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
    climate: str = "underground"
    crowding: int = MAX_SPAWNS_PER_CHUNK  # most groups of creatures in a chunk
    # Water, or whatever lies low. Codes are 0 in a world without it.
    shallow: int = 0
    deep: int = 0
    shore: int = 0
    sea: int = 0  # land lower than this is under it, out of 256
    river: int = 0  # half the width of rivers, 0 for none
    swimmers: tuple[str, ...] = ()
    cliff: int = 0  # the rock of high places
    peaks: int = 256  # land higher than this is rock
    # Lookup tables by tile code, made from the materials.
    walk: bytes = field(default=b"", repr=False)
    glyphs: bytes = field(default=b"", repr=False)
    slow: bytes = field(default=b"", repr=False)  # empty if nothing slows
    keys: tuple[str, ...] = ()  # for each material, the name its knowledge is kept under
    cover: bytes = field(default=b"", repr=False)  # 0 where light passes, THIN for plants, SOLID for the rest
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
    assert len(materials) <= MOST_MATERIALS
    walk = bytes(m.walk for m in materials).ljust(256, b"\0")
    species = {}
    for s in world.species.values():
        species[s.name] = replace(s, enters=bytes(_enters(s, m) for m in materials).ljust(256, b"\0"))
    return replace(
        world, species=species, walk=walk, keys=tuple(key(m, world.number) for m in materials),
        glyphs="".join(m.glyph for m in materials).encode("ascii").ljust(32),
        slow=bytes(m.slow for m in materials).ljust(256, b"\0") if any(m.slow for m in materials) else b"",
        cover=bytes(0 if m.see else THIN if grows(m.form) else SOLID for m in materials).ljust(256, b"\0"),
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
    Material("cave rock", "#", (154, 136, 112), walk=False, see=False, form="rock", look="rough brown cave rock",
             common=True, hard=3, heavy=25, keen=1),
    Material("cave floor", ".", (74, 68, 62), look="a trodden cave floor", common=True, heavy=15),
    Material("portal", ">",
             (150, 110, 230), form="portal", look="a ring of standing stones with a pale light between them"),
)
assert (WALL, FLOOR, PORTAL) == (0, 1, 2)

GOBLIN = Species(
    "goblin", "g", (120, 180, 90), "a wiry goblin with a chipped knife",
    hp=KINDS["goblin"]["hp"], damage=KINDS["goblin"]["damage"],
    regen=KINDS["goblin"]["regen"], memory=KINDS["goblin"]["memory"], common=True,
)


def _home(seed: int) -> Nature:
    return _finish(Nature(
        number=HOME, name="Home", key=derive(seed, "world", HOME), sight=HOME_SIGHT, regen=PLAYER_REGEN,
        materials=_BASE,
        biomes=(Biome("Old Caves", FLOOR, WALL, pattern="caves", density=108, dwellers=(("goblin", 1),)),),
        species={"goblin": GOBLIN},
    ))


# ---- other worlds --------------------------------------------------------------


def _name(rng: Rng) -> str:
    starts = ("Ka", "Ul", "Ve", "Oro", "Shi", "Mu", "Ta", "Ese", "Qua", "Nim", "Bel", "Ix", "Yo", "Zha", "Hel", "Pri")
    middles = ("ra", "lo", "th", "nne", "shi", "mo", "ri", "du", "xa", "ve", "ssa", "bo")
    ends = ("n", "s", "th", "l", "ra", "mir", "x", "one", "ia", "um", "esh", "or")
    return pick(rng, starts) + "".join(pick(rng, middles) for _ in range(rng.between(1, 2))) + pick(rng, ends)


class _Palette:
    """The materials of a world as they are gathered. The same thing is never added twice."""

    def __init__(self, rng: Rng):
        self.rng = rng
        self.materials = list(_BASE)

    def add(self, material: Material) -> int:
        for code, known in enumerate(self.materials):
            if known.name == material.name:
                return code
        self.materials.append(material)
        return len(self.materials) - 1

    def of(self, table: dict, name: str, form: str, **traits) -> int:
        colour, look = table[name]
        hard, heavy, keen = STONE.get(name, (1, 15, 0))
        return self.add(Material(
            name, FORMS[form], vary(self.rng, colour, 8), form=form, look=look, common=True,
            hard=hard, heavy=heavy, keen=keen, burns=FUEL.get(name, 0), **traits,
        ))


def _imagine(seed: int, number: int) -> Nature:
    world_key = derive(seed, "world", number)
    rng = Rng(derive(world_key, "nature"))
    name, climate = _name(rng), pick(rng, CLIMATES)
    palette = _Palette(rng)

    rocks = some(rng, VOLCANIC if climate == "volcanic" else ROCKS, 2)
    bedrock = [palette.of(ROCKS, rock, "rock", walk=False, see=False) for rock in rocks]
    if rng.below(8) == 0:
        rocks[1] = pick(rng, sorted(STRANGE_ROCKS))
        bedrock[1] = palette.of(STRANGE_ROCKS, rocks[1], "rock", walk=False, see=False)
        palette.materials.pop(-2)  # it takes the place of the second rock
        bedrock[1] -= 1

    water = _water(rng, palette, climate)
    flora = grow(rng, climate)
    plants = {part: [palette.add(plant) for plant in kinds] for part, kinds in flora.items()}
    crystal = 0
    if rng.below(5) == 0 or climate == "underground":
        crystal = palette.of(CRYSTALS, pick(rng, sorted(CRYSTALS)), "crystal", walk=False)

    species = populate(rng, "deep" in water)
    natives = [s.name for s in species.values() if s.movement != "swims"]
    natives = some(rng, natives, len(natives))
    lands = some(rng, [land for land in LANDS if climate in land.climates], rng.between(2, 4))
    moods = some(rng, MOODS, len(lands))
    biomes = []
    for i, land in enumerate(lands):
        # Dealt out in turn, so that every species lives somewhere, and then some live here too.
        homes = natives[i :: len(lands)] or natives[:1]
        homes += some(rng, [n for n in natives if n not in homes], rng.between(0, 1))
        biome = _biome(rng, palette, land, bedrock[i % 2], plants, crystal)
        biomes.append(replace(
            biome, name=_place_name(land, moods.pop(), rocks[i % 2], palette.materials[biome.fill].name),
            dwellers=tuple((n, rng.between(1, 4)) for n in homes),
        ))

    if climate == "underground":
        sight = rng.between(20, 40)  # the dark, more than the rock
    else:
        sight = rng.between(9, 16) if rng.below(12) == 0 else rng.between(45, SIGHT)  # now and then, fog
    return _finish(Nature(
        number=number, name=name, key=world_key, climate=climate, sight=sight,
        regen=pick(rng, (5, 8, 8, 8, 8, 12, 16)),
        materials=tuple(palette.materials), biomes=tuple(biomes), species={"goblin": GOBLIN, **species},
        crowding=rng.between(1, 4), cliff=bedrock[0],
        peaks=rng.between(168, 200) if climate != "underground" and rng.below(3) else 256,
        swimmers=tuple(s.name for s in species.values() if s.movement == "swims"), **water,
    ))


def _biome(rng: Rng, palette: _Palette, land: Land, rock: int, plants: dict[str, list[int]], crystal: int) -> Biome:
    trees = [code for code in plants["trees"] if land.dry or palette.materials[code].form != "cactus"]
    trees = some(rng, trees, rng.between(1, 2))
    solid = rock
    if land.pattern == "ruins":
        colour = palette.materials[rock].colour
        solid = palette.add(Material(
            f"{palette.materials[rock].name} masonry", FORMS["masonry"], vary(rng, colour, 6), walk=False, see=False,
            form="masonry", look=f"an old wall of fitted {palette.materials[rock].name} blocks", common=True,
            hard=palette.materials[rock].hard, heavy=palette.materials[rock].heavy, keen=palette.materials[rock].keen,
        ))
    grows = []
    for codes, density in (
        (trees, land.trees), (plants["shrubs"], land.shrubs), (plants["grass"], land.grass),
        (plants["herbs"], land.herbs),
        ([crystal] if crystal and rng.below(2) else [], 2),
    ):
        for code in codes:
            share = density * rng.between(60, 140) // 100 // len(codes)
            if share:
                grows.append((code, share))
    return Biome(
        "", palette.of(GROUNDS, pick(rng, land.grounds), "ground"), solid,
        rough=palette.of(ROUGH, land.rough, "rough", slow=True), mix=land.mix * rng.between(50, 150) // 100,
        pattern=land.pattern, density=land.rock * rng.between(85, 110) // 100 if land.pattern != "caves" else land.rock,
        plants=tuple(grows), fill=trees[0] if land.trees >= 16 else solid, bias=rng.between(0, 30),
    )


def _place_name(land: Land, mood: str, rock: str, tree: str) -> str:
    if land.named == "tree":
        return f"{tree} {land.noun}".capitalize()
    return f"{rock if land.named == 'rock' else mood} {land.noun}".capitalize()


def _water(rng: Rng, palette: _Palette, climate: str) -> dict:
    """What lies in the low places: usually water. Empty for a dry world."""
    if rng.below(100) < {"hot": 45, "volcanic": 30, "underground": 40}.get(climate, 15):
        return {}
    traits = {"liquid": True, "form": "shallow"}
    under = {"liquid": True, "form": "deep", "walk": False}
    if climate == "volcanic" and rng.below(4):
        shallow = Material("cooling lava", "-", (150, 62, 34), harm=2, element="heat",
                           look="a black crust with red light in its cracks", **traits)
        deep = Material("lava", "~", (226, 104, 36), harm=6, element="heat", look="slow, glowing lava", **under)
        shore = palette.of(GROUNDS, "cinders", "ground")
    else:
        word, colour, look = pick(rng, (
            ("clear water", (76, 122, 142), "clear"), ("dark water", (52, 72, 82), "dark"),
            ("green water", (74, 112, 92), "cloudy green"), ("brown water", (104, 88, 64), "muddy brown"),
            ("milky water", (138, 166, 168), "milky blue"),
        ))
        element, harm = "", 0
        if rng.below(24) == 0:  # hot springs, or worse
            element, harm = pick(rng, (("heat", 1), ("acid", 1)))
            look = {"heat": "steaming", "acid": "sharp-smelling"}[element]
        colour = vary(rng, colour, 8)
        shallow = Material(f"shallow {word}", "-", colour, slow=True, harm=harm, element=element,
                           look=f"{look} water, knee deep", **traits)
        deep = Material(f"deep {word}", "~", tuple(c * 6 // 10 for c in colour), harm=harm, element=element,
                        look=f"{look} water, too deep to wade", **under)
        banks = {"hot": ("sand",), "volcanic": ("grey sand",), "frozen": ("ice", "gravel"),
                         "underground": ("cave silt",)}
        shore = palette.of(GROUNDS, pick(rng, banks.get(climate, ("gravel", "grey sand", "sand", "clay"))), "ground")
    river = rng.between(3, 9) if rng.below(5) < 2 else 0
    sea = 0 if river and rng.below(3) == 0 else pick(rng, (70, 80, 90, 100, 108, 118))
    return {"shallow": palette.add(shallow), "deep": palette.add(deep), "shore": shore, "sea": sea, "river": river}
