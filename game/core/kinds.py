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


# Every form and its glyph.
FORMS = {
    "ground": ".", "rough": "_", "rock": "#", "masonry": "#", "crystal": "*", "portal": ">",
    "shallow": "-", "deep": "~",
    "broadleaf": "&", "conifer": "&", "palm": "&", "dead tree": "&", "cactus": "&", "giant fungus": "&",
    "shrub": ":", "thorns": "^", "fern": ";", "tall grass": '"', "flower": "+", "fungus": "=",
}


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
