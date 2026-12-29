"""What materials and species are, and the small tools that make them up."""

from dataclasses import dataclass

from .rng import Rng

Colour = tuple[int, int, int]

# Kinds of harm. Whoever is immune to one is not hurt by it.
ELEMENTS = ("heat", "cold", "acid", "spores", "shock", "thorns")


@dataclass(frozen=True)
class Material:
    """What a cell is made of. A tile code is a place in the world's list of materials."""

    name: str
    glyph: str
    colour: Colour
    walk: bool = True  # on foot
    see: bool = True  # light passes
    liquid: bool = False
    harm: int = 0  # damage per turn to those who are not immune
    element: str = ""  # what kind of harm
    slow: bool = False  # a step into it takes two turns
    mend: int = 0  # health per turn
    form: str = "ground"  # what sort of thing it is, for whoever draws it; see FORMS
    accent: Colour | None = None  # a second colour, such as bark or petals
    look: str = ""  # what a closer look tells
    common: bool = False  # the same thing in every world, such as granite
    # What it is like once gathered, from 0 to 10, and the weight of a piece in tenths of a kilogram.
    hard: int = 1
    heavy: int = 10
    keen: int = 0  # how fine an edge it takes
    burns: int = 0
    food: int = 0  # health it gives when eaten


# Every form and its glyph.
FORMS = {
    "ground": ".", "rough": "_", "rock": "#", "masonry": "#", "crystal": "*", "portal": ">",
    "shallow": "-", "deep": "~",
    "broadleaf": "&", "conifer": "&", "palm": "&", "dead tree": "&", "cactus": "&", "giant fungus": "&",
    "shrub": ":", "thorns": "^", "fern": ";", "tall grass": '"', "flower": "+", "fungus": "=",
}


_TREES = ("broadleaf", "conifer", "palm", "dead tree", "cactus", "giant fungus")
_HERBS = ("shrub", "thorns", "fern", "tall grass", "flower", "fungus")
EDIBLE = ("shrub", "fern", "tall grass", "flower", "fungus", "cactus", "giant fungus")


def grows(form: str) -> bool:
    """Whether it is a plant."""
    return form in _TREES or form in _HERBS


def field_of(form: str) -> str | None:
    """The field of knowledge a material belongs to; None if there is nothing to know."""
    if form in ("rock", "masonry", "crystal"):
        return "mineralogy"
    if form in ("ground", "rough"):
        return "soil lore"
    if form in ("fungus", "giant fungus"):
        return "mycology"
    if form in ("broadleaf", "conifer", "palm", "dead tree"):
        return "forestry"
    return "botany" if form in _HERBS or form == "cactus" else None


def craft_of(form: str) -> str | None:
    """The skill that gathers it; None if it cannot be gathered."""
    if form in _TREES:
        return "woodcutting"
    if form in ("rock", "masonry", "crystal", "ground", "rough"):
        return "quarrying"
    return "foraging" if form in _HERBS else None


def toughness(material: "Material") -> int:
    """The effort it takes to gather it. What grows or lies loose is done in one go."""
    if material.form in ("rock", "masonry", "crystal"):
        return 12 * material.hard
    return 8 * material.hard if material.form in _TREES else 1


def key(thing: "Material | Species", number: int) -> str:
    """The name under which experience with it is kept. A plant of one world is not that of another."""
    return thing.name if thing.common else f"{number}:{thing.name}"


@dataclass(frozen=True)
class Species:
    name: str
    glyph: str
    colour: Colour
    look: str  # what can be seen of it, in words
    hp: int
    damage: tuple[int, int]
    regen: int  # turns per health point
    memory: int  # turns it keeps chasing, or fleeing, after losing the player
    speed: int = 2  # actions in two turns
    temper: str = "hunter"  # see TEMPERS in fauna.py
    notices: int = 8  # how near the player must be
    scent: bool = False  # notices without seeing
    movement: str = "walks"  # walks, swims, flies, burrows or stays (rooted to its place)
    reach: int = 1  # above 1 it attacks from a distance, if it can see
    drains: bool = False  # heals by what it deals
    immune: frozenset[str] = frozenset()  # elements
    prey: frozenset[str] = frozenset()  # species it attacks when beside them
    group: tuple[int, int] = (1, 1)
    common: bool = False
    enters: bytes = b""  # for each tile code, whether it goes there


def pick(rng: Rng, options):
    return options[rng.below(len(options))]


def some(rng: Rng, options, count: int) -> list:
    """Different ones, in random order."""
    left = list(options)
    return [left.pop(rng.below(len(left))) for _ in range(min(count, len(left)))]


def vary(rng: Rng, colour: Colour, by: int = 10) -> Colour:
    """Nearly the same colour: a little lighter or darker, and of almost the same hue."""
    light = rng.between(-by, by)
    return tuple(min(255, max(0, c + light + rng.between(-3, 3))) for c in colour)


def article(words: str) -> str:
    return ("an " if words[0] in "aeiou" else "a ") + words
