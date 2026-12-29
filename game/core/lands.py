"""Climates, rocks, soils and the kinds of country they make. Mostly as on Earth."""

from dataclasses import dataclass

# name: (colour, look)
ROCKS = {
    "granite": ((150, 141, 138), "grey granite, coarse and speckled with mica"),
    "basalt": ((78, 78, 84), "dark basalt, cracked into rough columns"),
    "limestone": ((188, 180, 158), "pale limestone, pitted by rain"),
    "sandstone": ((184, 146, 102), "layered sandstone, worn smooth by wind"),
    "slate": ((92, 100, 112), "blue-grey slate, splitting in thin sheets"),
    "marble": ((206, 202, 196), "white marble with grey veins"),
    "gneiss": ((140, 131, 126), "banded gneiss, light and dark"),
    "schist": ((122, 124, 112), "glittering, flaky schist"),
    "chalk": ((218, 214, 200), "soft white chalk with bands of flint"),
    "shale": ((102, 96, 90), "crumbling dark shale"),
    "rhyolite": ((174, 142, 132), "pinkish rhyolite, fine-grained and hard"),
    "quartzite": ((192, 181, 174), "hard, glassy quartzite"),
    "tuff": ((166, 154, 130), "light tuff, full of holes"),
    "conglomerate": ((150, 132, 110), "conglomerate, round pebbles set in stone"),
    "serpentine": ((88, 114, 94), "smooth green serpentine, soapy to the touch"),
    "obsidian": ((52, 48, 62), "black obsidian with edges like glass"),
}
# Rare, and not of Earth.
STRANGE_ROCKS = {
    "moonstone": ((168, 182, 206), "milky moonstone; a pale light moves inside it"),
    "bloodstone": ((116, 60, 56), "dark bloodstone, streaked with red"),
    "star iron": ((112, 118, 132), "a mass of star iron, cold and faintly humming"),
}
CRYSTALS = {
    "quartz crystals": ((196, 204, 212), "a stand of clear quartz crystals, taller than a man"),
    "amethyst": ((146, 112, 178), "a cluster of purple amethyst; one can see through it"),
    "salt crystals": ((212, 204, 194), "great cubes of salt, half transparent"),
}
# What pieces of them are like: how hard, how heavy, and how fine an edge they take.
STONE = {
    "granite": (7, 27, 2), "basalt": (6, 30, 3), "limestone": (3, 25, 1), "sandstone": (4, 23, 1),
    "slate": (4, 27, 4), "marble": (3, 27, 1), "gneiss": (6, 27, 2), "schist": (4, 27, 2), "chalk": (1, 22, 5),
    "shale": (2, 24, 2), "rhyolite": (6, 25, 5), "quartzite": (7, 26, 6), "tuff": (2, 16, 1),
    "conglomerate": (5, 25, 1), "serpentine": (3, 26, 3), "obsidian": (5, 24, 10),
    "moonstone": (6, 25, 4), "bloodstone": (6, 26, 6), "star iron": (8, 78, 7),
    "quartz crystals": (7, 13, 6), "amethyst": (7, 13, 5), "salt crystals": (2, 11, 0),
}
# Soils that burn, once dry.
FUEL = {"peat": 6, "wet peat": 2, "leaf litter": 5, "needle litter": 7, "dry grass": 8, "moss": 3, "lichen": 3}

VOLCANIC = ("basalt", "rhyolite", "tuff", "obsidian")

# name: (colour, look). Those in ROUGH slow whoever walks there.
GROUNDS = {
    "loam": ((86, 66, 48), "dark, crumbly loam"),
    "clay": ((132, 92, 70), "smooth red-brown clay"),
    "cracked clay": ((146, 112, 84), "dry clay, cracked into plates"),
    "sand": ((190, 164, 116), "fine sand, rippled by wind"),
    "grey sand": ((142, 136, 124), "coarse grey sand"),
    "gravel": ((122, 116, 108), "loose gravel"),
    "dry soil": ((134, 108, 78), "dusty, stony soil"),
    "peat": ((58, 46, 38), "dark, springy peat"),
    "moss": ((84, 108, 62), "a deep carpet of moss"),
    "turf": ((90, 116, 60), "short turf"),
    "stony turf": ((106, 116, 82), "thin turf over stones"),
    "grass": ((96, 126, 60), "ankle-high grass"),
    "dry grass": ((160, 144, 86), "yellow, brittle grass"),
    "leaf litter": ((112, 82, 50), "a layer of fallen leaves"),
    "needle litter": ((104, 76, 54), "a soft bed of fallen needles"),
    "frozen soil": ((116, 114, 112), "hard frozen soil with frost in its cracks"),
    "lichen": ((136, 142, 112), "stones grown over with grey lichen"),
    "snow": ((206, 214, 222), "firm, wind-packed snow"),
    "ice": ((166, 192, 208), "bare blue ice"),
    "volcanic ash": ((86, 82, 82), "grey volcanic ash"),
    "cinders": ((74, 62, 60), "crunching black cinders"),
    "cave floor": ((92, 86, 80), "damp, uneven stone"),
    "cave silt": ((108, 96, 80), "fine silt left by old floods"),
    "flagstones": ((132, 128, 118), "worn flagstones with weeds in the joints"),
}
ROUGH = {
    "mud": ((78, 62, 46), "deep, sucking mud"),
    "scree": ((128, 122, 116), "a slope of loose, sliding stones"),
    "deep snow": ((222, 228, 236), "soft snow, knee deep"),
    "dune sand": ((204, 178, 126), "soft, sliding dune sand"),
    "wet peat": ((52, 50, 38), "black peat that quakes underfoot"),
    "ash drifts": ((104, 100, 100), "drifts of ash, soft as flour"),
    "rubble": ((126, 120, 110), "heaps of broken stone"),
}


@dataclass(frozen=True)
class Land:
    """A kind of country. Densities are out of 256 cells, before plants gather in groves."""

    noun: str
    climates: tuple[str, ...]
    grounds: tuple[str, ...]
    rough: str
    mix: int  # how much of the rough, out of 256
    trees: int = 0
    shrubs: int = 0
    herbs: int = 0  # ferns, flowers and fungi
    grass: int = 0  # tall enough to hide in
    rock: int = 0
    pattern: str = "scatter"  # how the rock lies: scatter, ridges, caves or ruins
    named: str = "any"  # what it is called after: tree, rock or any
    dry: bool = False  # cacti grow there


LANDS = (
    Land("tundra", ("frozen", "cold"), ("frozen soil", "lichen"), "scree", 60, 2, 16, 26, 0, 5),
    Land("snowfield", ("frozen",), ("snow",), "deep snow", 110, 3, 2, 2, 0, 5),
    Land("glacier", ("frozen",), ("ice",), "deep snow", 90, 0, 0, 0, 0, 34, "ridges", "rock"),
    Land("forest", ("frozen", "cold"), ("needle litter", "moss"), "deep snow", 50, 150, 8, 22, 0, 3, named="tree"),
    Land("forest", ("cool", "warm"), ("leaf litter", "loam", "moss"), "mud", 34, 135, 14, 30, 4, 3, named="tree"),
    Land("open woodland", ("cool", "warm"), ("grass", "loam"), "mud", 24, 50, 14, 20, 12, 2, named="tree"),
    Land("bog", ("cold", "cool"), ("peat", "moss"), "wet peat", 120, 6, 10, 20, 26, 0),
    Land("heath", ("cold", "cool"), ("stony turf", "turf"), "scree", 34, 2, 46, 26, 6, 5),
    Land("meadow", ("cool", "warm"), ("grass", "turf"), "mud", 22, 3, 6, 40, 16, 1),
    Land("marsh", ("cool", "warm", "hot"), ("loam", "peat"), "mud", 126, 5, 8, 12, 80, 0),
    Land("steppe", ("cool", "warm"), ("dry grass", "stony turf"), "scree", 20, 1, 10, 14, 34, 3),
    Land("savanna", ("hot",), ("dry grass", "dry soil"), "dune sand", 14, 9, 12, 10, 44, 2, dry=True),
    Land("scrubland", ("warm", "hot"), ("dry soil", "clay"), "scree", 34, 6, 40, 14, 6, 6, dry=True),
    Land("desert", ("hot",), ("sand", "gravel"), "dune sand", 104, 5, 5, 3, 0, 5, dry=True),
    Land("badlands", ("warm", "hot"), ("cracked clay", "clay"), "scree", 60, 2, 10, 3, 0, 40, "ridges", "rock",
         dry=True),
    Land("jungle", ("hot",), ("loam", "clay"), "mud", 60, 160, 24, 44, 16, 1, named="tree"),
    Land("highlands", ("frozen", "cold", "cool", "warm"), ("stony turf", "gravel"), "scree", 84, 5, 14, 16, 0, 34,
         "ridges", "rock"),
    Land("canyons", ("warm", "hot", "volcanic"), ("gravel", "sand"), "scree", 50, 2, 8, 4, 0, 50, "ridges",
         "rock", dry=True),
    Land("ash plain", ("volcanic",), ("volcanic ash",), "ash drifts", 110, 7, 4, 5, 0, 5),
    Land("cinder field", ("volcanic",), ("cinders", "gravel"), "scree", 80, 3, 5, 4, 0, 30, "ridges", "rock"),
    Land("ruins", ("cold", "cool", "warm", "hot", "volcanic"), ("flagstones",), "rubble", 60, 4, 10, 18, 6, 176,
         "ruins"),
    Land("caverns", ("underground",), ("cave floor", "cave silt"), "rubble", 40, 3, 0, 14, 0, 108, "caves", "rock"),
    Land("grottoes", ("underground",), ("cave silt", "moss"), "mud", 60, 26, 0, 40, 0, 100, "caves"),
    Land("deep halls", ("underground",), ("cave floor", "gravel"), "rubble", 60, 0, 0, 8, 0, 40, "ridges", "rock"),
    Land("buried ruins", ("underground",), ("flagstones",), "rubble", 70, 2, 0, 16, 0, 200, "ruins"),
)

# How often each climate comes up.
CLIMATES = ("frozen",) + ("cold",) * 2 + ("cool",) * 4 + ("warm",) * 4 + ("hot",) * 3 + ("volcanic", "underground",
            "underground")

MOODS = ("quiet", "windswept", "old", "low", "wide", "lonely", "misty", "stony", "sheltered", "pale", "tangled",
         "empty",
         "northern", "nameless", "still", "wild")
