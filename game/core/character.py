"""Who the player is: base stats, skills, and what they know about the things they have met.

Skills grow by doing. Base stats grow too, from everything that draws on them,
but slowly. Knowledge has two sources: the field a thing belongs to, such as
mineralogy, and experience with that very thing.

To add a skill, add a line to SKILLS and call `practise` where it is used.
"""

from dataclasses import dataclass, field
from math import isqrt

STATS = ("strength", "agility", "endurance", "perception", "wits")
USUAL = 5  # what a base stat starts at
MOST = 20  # and as far as one can get

# Each skill, the base stat it draws on and exercises, and what it is good for.
SKILLS = {
    "woodcutting": ("strength", "felling trees"),
    "quarrying": ("strength", "breaking rock"),
    "foraging": ("perception", "gathering plants whole"),
    "athletics": ("endurance", "keeping pace over rough ground"),
    "fighting": ("agility", "hitting"),
    "evasion": ("agility", "not being hit"),
    # Fields of knowledge
    "mineralogy": ("wits", "knowing rocks and crystals"),
    "soil lore": ("wits", "knowing what lies underfoot"),
    "forestry": ("wits", "knowing trees"),
    "botany": ("wits", "knowing shrubs, herbs and grasses"),
    "mycology": ("wits", "knowing fungi"),
    "beast lore": ("wits", "knowing creatures"),
}

# Modest: what one did before. Changes to base stats, and levels in skills.
BACKGROUNDS = {
    "wanderer": ("spent years on the road", {}, {"athletics": 1, "foraging": 1}),
    "woodcutter": ("felled timber for a living", {"strength": 1, "wits": -1}, {"woodcutting": 3, "forestry": 2}),
    "quarrier": ("cut stone from a hillside", {"strength": 1, "agility": -1}, {"quarrying": 3, "mineralogy": 2}),
    "herbalist": ("gathered and sold remedies", {"perception": 1, "strength": -1},
                  {"foraging": 2, "botany": 3, "mycology": 1}),
    "hunter": ("lived off the woods", {"agility": 1, "wits": -1}, {"fighting": 2, "evasion": 1, "beast lore": 2}),
    "scholar": ("read about the world before seeing it", {"wits": 2, "strength": -1, "endurance": -1},
                {"mineralogy": 1, "botany": 1, "soil lore": 1, "beast lore": 1}),
}

# How much understanding it takes to tell something about a thing by itself.
TELLS_MAKE = 3  # how hard, how heavy, whether it burns or can be eaten; the temper of a creature
TELLS_EFFECT = 9  # whether it harms or mends; how hard a creature hits
TELLS_ALL = 11  # what a creature fears nothing of, and what it eats
STUDIED_OUT = 25  # with this much experience of a thing, it teaches nothing more about its field


@dataclass(slots=True)
class Character:
    background: str = ""
    stats: dict[str, int] = field(default_factory=lambda: dict.fromkeys(STATS, USUAL))
    effort: dict[str, int] = field(default_factory=lambda: dict.fromkeys(STATS, 0))  # towards the next point
    practice: dict[str, int] = field(default_factory=dict)  # by skill
    met: dict[str, int] = field(default_factory=dict)  # experience by thing; see `key` in kinds.py
    felt: dict[str, int] = field(default_factory=dict)  # things whose effect the player has had; a set, in order
    pack: dict[str, int] = field(default_factory=dict)  # how many of each item
    work: tuple[int, int, int, int] | None = None  # world, x, y and what is done of a job not finished
    mending: int = 0  # health still to come from what was eaten

    def level(self, skill: str) -> int:
        return isqrt(self.practice.get(skill, 0) // 10)

    def practise(self, skill: str, amount: int) -> list[tuple[str, str, int]]:
        """Get better at it. Returns what improved: ("skill" or "stat", name, new value)."""
        better = []
        before = self.level(skill)
        self.practice[skill] = self.practice.get(skill, 0) + amount
        if self.level(skill) > before:
            better.append(("skill", skill, self.level(skill)))
        stat = SKILLS[skill][0]
        if self.stats[stat] >= MOST:
            return better
        self.effort[stat] += amount
        needed = next_point(self.stats[stat])
        if self.effort[stat] >= needed:
            self.effort[stat] -= needed
            self.stats[stat] += 1
            better.append(("stat", stat, self.stats[stat]))
        return better

    def understanding(self, thing: str, skill: str) -> int:
        """How well the player can judge this thing, from the field it belongs to and from having met it."""
        return 2 * self.level(skill) + isqrt(self.met.get(thing, 0)) + (self.stats["wits"] - USUAL) // 2

    def capacity(self) -> int:
        """What can be carried without slowing down, in tenths of a kilogram. At twice that, nothing more fits."""
        return 150 + 50 * self.stats["strength"]

    def max_hp(self) -> int:
        return 10 + 2 * self.stats["endurance"]

    def as_list(self) -> list:
        """Everything, in an order that does not depend on how it came about."""
        return [
            self.background, [self.stats[s] for s in STATS], [self.effort[s] for s in STATS],
            sorted(self.practice.items()), sorted(self.met.items()), sorted(self.felt), sorted(self.pack.items()),
            self.work, self.mending,
        ]

    @classmethod
    def from_list(cls, data: list) -> "Character":
        background, stats, effort, practice, met, felt, pack, work, mending = data
        return cls(
            background, dict(zip(STATS, stats, strict=True)), dict(zip(STATS, effort, strict=True)),
            dict(practice), dict(met), dict.fromkeys(felt, 1), dict(pack), work and tuple(work), mending,
        )


def next_point(value: int) -> int:
    """The effort it takes to raise a base stat from this value."""
    return 60 * value * value


def begin(background: str) -> Character:
    _, stats, skills = BACKGROUNDS[background]
    character = Character(background)
    for stat, change in stats.items():
        character.stats[stat] += change
    for skill, level in skills.items():
        character.practice[skill] = 10 * level * level
    return character


def familiarity(understanding: int) -> str:
    for limit, word in (
        (1, "strange to you"), (TELLS_MAKE, "new to you"), (TELLS_EFFECT, "familiar"), (TELLS_ALL, "well known to you"),
    ):
        if understanding < limit:
            return word
    return "something you know inside out"
