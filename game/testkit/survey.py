"""What many worlds are like, one line each, for judging the generator.

This reads the full truth about a world, which no player is told. How hard a
world is, is measured: explorers that stay in it are sent there, and the share
that lives is reported.
"""

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from game.core.generate import generate
from game.core.state import PORTAL
from game.core.worlds import nature

from .batch import Job, play_all
from .report import by_noun, counts, quartiles

RADIUS = 3  # chunks around the gate that are looked at, so 7 x 7

KEY = """\
Law: one sees what is nearer than "sight"; turns per health point (never: no healing)
Species: hp, damage, speed if not that of the player (x2 is twice), temper, and
  ~ swims, ^ flies, % burrows, > shoots, * drains, ! hunts by scent
portals and creatures are per chunk; harm is the share of open ground that hurts
alive: explorers alive at the end; the number after it is their median lifespan"""


@dataclass
class Entry:
    """One world."""

    number: int
    name: str
    sight: int
    regen: int
    biomes: list[str]
    species: list[str]  # those that live somewhere, in short
    absent: list[str]  # those that live in no biome
    portals: float  # per chunk, without the gate
    creatures: float  # per chunk
    harm: float  # share of the ground one can walk on
    nearest: int | None  # steps from the gate to the closest creature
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
    span = range(-RADIUS, RADIUS + 1)
    portals = creatures = open_ground = harmful = 0
    nearest = None
    harms = np.array([m.walk and m.harm > 0 for m in world.materials])
    walks = np.array([m.walk for m in world.materials])
    for cx in span:
        for cy in span:
            tiles, spawns = generate(seed, cx, cy, number)
            codes = np.frombuffer(tiles, np.uint8)
            portals += int((codes == PORTAL).sum()) - ((cx, cy) == (0, 0))
            open_ground += int(walks[codes].sum())
            harmful += int(harms[codes].sum())
            creatures += len(spawns)
            for _, x, y in spawns:
                away = max(abs(x - 16), abs(y - 16))
                nearest = away if nearest is None else min(nearest, away)
    chunks = len(span) ** 2
    dwelling = {kind for biome in world.biomes for kind, _ in biome.dwellers}
    return Entry(
        number=number, name=world.name, sight=world.sight, regen=world.regen,
        biomes=[b.name for b in world.biomes],
        species=[in_short(s) for name, s in world.species.items() if name in dwelling],
        absent=[name for name in world.species if name not in dwelling and name != "goblin"],
        portals=round(portals / chunks, 2), creatures=round(creatures / chunks, 2),
        harm=round(harmful / open_ground, 3), nearest=nearest,
    )


def in_short(s) -> str:
    marks = {"swims": "~", "flies": "^", "burrows": "%", "stays": "_"}.get(s.movement, "")
    marks += ">" * (s.reach > 1) + "*" * s.drains + "!" * s.scent
    pace = "" if s.speed == 2 else f" x{s.speed / 2:g}"
    return f"{s.name}{marks} {s.hp}hp {s.damage[0]}-{s.damage[1]}{pace} {s.temper}"


def line(entry: Entry) -> str:
    healing = f"heals {entry.regen}" if entry.regen else "never heals"
    parts = [
        f"{entry.number:>4} {entry.name}: sight {entry.sight}, {healing}",
        " + ".join(entry.biomes),
        "; ".join(entry.species) or "NOTHING LIVES HERE",
        f"portals {entry.portals:.2f}, creatures {entry.creatures:.1f}, harm {entry.harm:.0%}",
    ]
    if entry.games:
        killers = counts(by_noun([entry.killers]))
        parts.append(f"alive {entry.survived}/{entry.games} {entry.lifespan}" + (f" ({killers})" if killers else ""))
    return " | ".join(parts) + "".join(f"\n     FAILED: {f}" for f in entry.failures)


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
        f"  harmful ground, %   {spread([round(e.harm * 100) for e in entries])}",
        f"  sight               {spread([e.sight for e in entries])}",
    ]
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
    empty = [str(e.number) for e in entries if not e.creatures]
    if empty:
        lines.append(f"Nothing to meet in: {', '.join(empty)}")
    failed = [str(e.number) for e in entries if e.failures]
    lines.append(f"Failures: in worlds {', '.join(failed)}" if failed else "Failures: none")
    return "\n".join(lines)


def write_json(path: Path, entries: list[Entry]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(e) for e in entries], indent=1) + "\n", encoding="utf-8")
