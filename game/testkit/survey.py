"""What many worlds are like, two lines each, for judging the generator.

This reads the full truth about a world, which no player is told. How hard a
world is, is measured: explorers that stay in it are sent there, and the share
that lives is reported.
"""

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from game.core.flora import FORMS_OF_PLANTS as PLANTS
from game.core.generate import generate
from game.core.rules import CHUNK, START
from game.core.state import PORTAL
from game.core.worlds import nature

from .batch import Job, play_all
from .report import by_noun, counts, quartiles

RADIUS = 3  # chunks around the gate that are looked at, so 7 x 7

KEY = """\
Law: one sees what is nearer than "sight"; turns per health point (never: no healing)
Species: hp, damage, speed if not that of the player (x2 is twice), temper, and
  ~ swims, ^ flies, % burrows, > shoots, * drains, ! hunts by scent
Land: water, rock and trees are shares of all cells; slow and harm of those one can walk on
Plants: & tree, : shrub, ^ thorns, ; fern, + flower, = fungus, " tall grass; what a herb does is in brackets
portals and creatures are per chunk; ODD marks what may be a mistake of the generator
alive: explorers alive at the end; the number after it is their median lifespan"""


@dataclass
class Entry:
    """One world."""

    number: int
    name: str
    climate: str
    sight: int
    regen: int
    biomes: list[str]
    species: list[str]  # those that live somewhere, in short
    absent: list[str]  # those that live nowhere
    plants: list[str]  # in short
    water: float  # shares of all cells
    rock: float
    trees: float
    slow: float  # shares of the ground one can walk on
    portals: float  # per chunk, without the gate
    creatures: float  # per chunk
    harm: float
    nearest: int | None  # steps from the gate to the closest creature
    room: int  # cells around the gate that connect without wading or harm
    odd: list[str]  # what may be a mistake of the generator
    games: int = 0
    survived: int = 0
    lifespan: int = 0  # median
    killers: dict[str, int] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)


def survey(seed: int, numbers, games: int = 10, turns: int = 500, workers: int = 1,
           bot: str = "resident") -> list[Entry]:
    """Look at each world, and let `games` explorers try to live there."""
    numbers = list(numbers)
    entries = [describe(seed, number) for number in numbers]
    # The run's seed decides what its worlds are, so the games differ by the bot's seed.
    jobs = [Job(seed, bot, turns, world=number, bot_seed=i, checking=i == 0)
            for number in numbers for i in range(games)]
    results = play_all(jobs, workers)
    for at, entry in enumerate(entries):
        mine = results[at * games : (at + 1) * games]
        if not mine:
            continue
        entry.games = len(mine)
        entry.survived = sum(r.first_death is None for r in mine)
        entry.lifespan = quartiles([r.lifespan for r in mine])[1]
        entry.killers = dict(sum((Counter(r.killers) for r in mine), Counter()).most_common())
        entry.failures = [f"{r.failure['problems'][0]} ({r.failure['file']})" for r in mine if r.failure]
    return entries


def describe(seed: int, number: int) -> Entry:
    """What there is, read from the generator without playing."""
    world = nature(seed, number)
    span, side = range(-RADIUS, RADIUS + 1), CHUNK * (2 * RADIUS + 1)
    tiles, spawns = np.empty((side, side), np.uint8), []
    for i, cx in enumerate(span):
        for j, cy in enumerate(span):
            made, starts = generate(seed, cx, cy, number)
            tiles[j * CHUNK : (j + 1) * CHUNK, i * CHUNK : (i + 1) * CHUNK] = np.frombuffer(
                made, np.uint8).reshape(CHUNK, CHUNK)
            spawns += starts
    chunks = len(span) ** 2
    share = np.bincount(tiles.ravel(), minlength=len(world.materials)) / tiles.size
    portals = int((tiles == PORTAL).sum()) - 1

    def covers(asked) -> float:
        return float(sum(part for part, m in zip(share, world.materials, strict=True) if asked(m)))

    walkable = covers(lambda m: m.walk)
    wading = [i for i, m in enumerate(world.materials) if not m.walk or m.harm or m.liquid]
    gate = RADIUS * CHUNK + START[1], RADIUS * CHUNK + START[0]
    dwelling = {kind for biome in world.biomes for kind, _ in biome.dwellers} | set(world.swimmers)
    entry = Entry(
        number=number, name=world.name, climate=world.climate, sight=world.sight, regen=world.regen,
        biomes=[b.name for b in world.biomes],
        species=[in_short(s) for name, s in world.species.items() if name in dwelling],
        absent=[name for name in world.species if name not in dwelling and name != "goblin"],
        plants=[_plant(m) for m in world.materials if m.form in PLANTS],
        water=round(covers(lambda m: m.liquid), 3),
        rock=round(covers(lambda m: not m.walk and not m.liquid and m.form not in PLANTS), 3),
        trees=round(covers(lambda m: not m.walk and m.form in PLANTS), 3),
        slow=round(covers(lambda m: m.walk and m.slow) / walkable, 3),
        harm=round(covers(lambda m: m.walk and m.harm) / walkable, 3),
        portals=round(portals / chunks, 2), creatures=round(len(spawns) / chunks, 2),
        nearest=min((max(abs(x - START[0]), abs(y - START[1])) for _, x, y in spawns), default=None),
        room=_room(~np.isin(tiles, wading), gate), odd=[],
    )
    entry.odd = _oddities(entry, float(share.max()), {kind for kind, _, _ in spawns}, world.swimmers)
    return entry


def _oddities(entry: Entry, most: float, met: set[str], swimmers: tuple[str, ...]) -> list[str]:
    asked = [
        (entry.room < 200, f"only {entry.room} dry cells around the gate"),
        (entry.water > 0.6, "nearly all water"),
        (entry.rock > 0.6, "nearly all rock"),
        (entry.slow > 0.6, "nearly all slow"),
        (entry.harm > 0.25, "much harm"),
        (most > 0.6, "monotonous"),
        (bool(entry.absent), "homeless: " + ", ".join(entry.absent)),
        (bool(swimmers) and not met & set(swimmers), "no swimmer nearby"),
        (not met, "nothing lives here"),
    ]
    return [text for wrong, text in asked if wrong]


def _room(open_: np.ndarray, start: tuple[int, int]) -> int:
    """How many cells connect to that one."""
    left = set(np.flatnonzero(open_).tolist())
    side, stack = open_.shape[1], [start[0] * open_.shape[1] + start[1]]
    found = 0
    while stack:
        here = stack.pop()
        if here in left:
            left.remove(here)
            found += 1
            column = here % side
            stack += [here - side, here + side]
            stack += [here - 1] * (column > 0) + [here + 1] * (column < side - 1)
    return found


def _plant(m) -> str:
    does = f"({m.element})" if m.harm and m.form != "thorns" else "(mends)" if m.mend else ""
    return m.name + m.glyph + does


def in_short(s) -> str:
    marks = {"swims": "~", "flies": "^", "burrows": "%", "stays": "_"}.get(s.movement, "")
    marks += ">" * (s.reach > 1) + "*" * s.drains + "!" * s.scent
    pace = "" if s.speed == 2 else f" x{s.speed / 2:g}"
    return f"{s.name}{marks} {s.hp}hp {s.damage[0]}-{s.damage[1]}{pace} {s.temper}"


def line(entry: Entry) -> str:
    """The land, and below it what lives there and how the explorers fared."""
    healing = f"heals {entry.regen}" if entry.regen else "never heals"
    land = [
        f"{entry.number:>4} {entry.name}: {entry.climate}, sight {entry.sight}, {healing}",
        " + ".join(entry.biomes),
        f"water {entry.water:.0%}, rock {entry.rock:.0%}, trees {entry.trees:.0%}, "
        f"slow {entry.slow:.0%}, harm {entry.harm:.0%}",
        ", ".join(entry.plants) or "no plants",
    ]
    life = [
        "; ".join(entry.species) or "NOTHING LIVES HERE",
        f"portals {entry.portals:.2f}, creatures {entry.creatures:.1f}",
    ]
    if entry.games:
        killers = counts(by_noun([entry.killers]))
        life.append(f"alive {entry.survived}/{entry.games} {entry.lifespan}" + (f" ({killers})" if killers else ""))
    if entry.odd:
        life.append("ODD: " + ", ".join(entry.odd))
    return " | ".join(land) + "\n     " + " | ".join(life) + "".join(f"\n     FAILED: {f}" for f in entry.failures)


def report(entries: list[Entry], turns: int) -> str:
    entries = sorted(entries, key=lambda e: e.number)
    return "\n".join([KEY, "", *map(line, entries), "", summary(entries, turns)])


def summary(entries: list[Entry], turns: int) -> str:
    """How far apart the worlds are."""
    count = len(entries)

    def spread(values: list) -> str:
        low, middle, high = quartiles(values)
        return f"{min(values):g} / {low:g} / {middle:g} / {high:g} / {max(values):g}"

    lines = [
        f"{count} worlds. Least, lower quarter, middle, upper quarter, most:",
        f"  creatures per chunk {spread([e.creatures for e in entries])}",
        f"  portals per chunk   {spread([e.portals for e in entries])}",
        *(f"  {label:<20}{spread([round(getattr(e, name) * 100) for e in entries])}" for label, name in
          (("water, %", "water"), ("rock, %", "rock"), ("trees, %", "trees"),
           ("slow ground, %", "slow"), ("harmful ground, %", "harm"))),
        f"  sight               {spread([e.sight for e in entries])}",
    ]
    climates = Counter(e.climate for e in entries)
    lines.append("Climates: " + ", ".join(f"{name} {n}" for name, n in climates.most_common()))
    played = [e for e in entries if e.games]
    if played:
        share = [e.survived / e.games for e in played]
        lines.append(f"  explorers alive, %  {spread([round(s * 100) for s in share])}")
        lines.append(f"Difficulty, by the share of explorers alive after {turns:,} turns:")
        bands = (("gentle, all live", lambda s: s == 1), ("mild, over two thirds", lambda s: 2 / 3 < s < 1),
                 ("hard, over a third", lambda s: 1 / 3 < s <= 2 / 3),
                 ("deadly, some", lambda s: 0 < s <= 1 / 3), ("murderous, none", lambda s: s == 0))
        for label, inside in bands:
            n = sum(map(inside, share))
            lines.append(f"  {label:<22}{n:>4} {'#' * round(40 * n / len(played))}")
        lines.append(f"Killers: {counts(by_noun(e.killers for e in played)) or 'none'}")
    odd = [str(e.number) for e in entries if e.odd]
    lines.append(f"Oddities: {len(odd)}" + (f", in worlds {', '.join(odd)}" if odd else ""))
    failed = [str(e.number) for e in entries if e.failures]
    lines.append(f"Failures: in worlds {', '.join(failed)}" if failed else "Failures: none")
    return "\n".join(lines)


def write_json(path: Path, entries: list[Entry]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(e) for e in entries], indent=1) + "\n", encoding="utf-8")
