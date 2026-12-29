"""Short reports. They are read by LLMs as often as by people, so every line has to earn its place."""

from collections import Counter

from game.core.character import SKILLS, STATS, USUAL

from .batch import FOOD, GROUND, Result

SHOWN_FAILURES = 5
SHOWN_KINDS = 6


def summary(results: list[Result], limit: int | None = None, elapsed: float | None = None) -> str:
    """The batch in a few lines. `limit` is the turn limit, `elapsed` the time the whole batch took."""
    games = len(results)
    if not games:
        return "No games played."
    failed = [r for r in results if r.failure]
    done = [r for r in results if not r.failure]  # a game cut short says nothing about balance
    lines = []
    if done:
        dead = sum(r.first_death is not None for r in done)
        killers = by_noun(r.killers for r in done)
        causes = f" (killed by: {counts(killers)})" if killers else ""
        lines.append(f"Survived: {len(done) - dead} of {len(done)}{causes}")
        if killers.total() > dead:  # they were played on after a death
            turns = sum(r.turns for r in done)
            lines.append(f"Deaths: {killers.total()}, one in {turns // killers.total():,} turns")
        low, middle, high = quartiles([r.lifespan for r in done])
        at_limit = "; survivors count as the limit" if limit and dead < len(done) else ""
        lines.append(f"Lifespan: median {middle:,} turns, middle half {low:,} to {high:,}{at_limit}")
        kills = by_noun(r.kills for r in done)
        eaten = sum(r.eaten for r in done)
        lines.append(f"Kills: {counts(kills) or 'none'}, {kills.total() / len(done):.1f} per game"
                     + (f"; {eaten:,} creatures were killed by others" if eaten else ""))
        worlds = [len(r.worlds) for r in done]
        if max(worlds) > 1:
            lines.append(f"Worlds: median {quartiles(worlds)[1]} visited, at most {max(worlds)}")
        lines.append(
            f"Explored: median {quartiles([r.chunks for r in done])[1]} chunks entered, "
            f"furthest {quartiles([r.distance for r in done])[1]} steps from the start"
        )
        lines += _character(done)
    lines.append(_speed(results, elapsed))
    lines += _failures(failed, games)
    return "\n".join(lines)


def _character(results: list[Result]) -> list[str]:
    """What became of the player: medians of the levels reached, and what was gathered."""
    lines = []
    levels = {name: _median([r.skills.get(name, 0) for r in results]) for name in SKILLS}
    best = sorted((name for name in levels if levels[name]), key=lambda name: -levels[name])
    points = _median([sum(r.stats.values()) - USUAL * len(r.stats) for r in results])
    if best or points:
        skills = ", ".join(f"{name} {levels[name]}" for name in best) or "none"
        lines.append(f"Skills: median {skills}; base stats {points:+} points in all")
    gathered = sum((Counter(r.gathered) for r in results), Counter())
    if gathered:
        lines.append(f"Gathered: {counts(gathered)}, {gathered.total() / len(results):.1f} pieces per game")
    return lines


def growth(groups: dict[str, list[Result]]) -> str:
    """How characters come along: a block for each background, a column for each turn noted, medians of its games."""
    marks = sorted({mark for results in groups.values() for r in results for mark in r.growth})
    blocks = []
    for background, results in groups.items():
        done = [r for r in results if not r.failure]
        if not done:
            continue
        lines = [f"{background:<14}" + "".join(f"{mark:>7,}" for mark in marks)]
        for part, names in (("stats", STATS), ("skills", SKILLS)):
            for name in names:
                values = [_median([r.growth[mark][part].get(name, 0) for r in done if mark in r.growth])
                          for mark in marks]
                if any(value != (USUAL if part == "stats" else 0) for value in values):
                    lines.append(f"  {name:<12}" + "".join(f"{value:>7}" for value in values))
        for label, part in (("stat points", "stats"), ("skill levels", "skills")):
            sums = [_median([sum(r.growth[mark][part].values()) for r in done if mark in r.growth]) for mark in marks]
            lines.append(f"  {label:<12}" + "".join(f"{value:>7}" for value in sums))
        blocks.append("\n".join(lines))
    failed = [r for results in groups.values() for r in results if r.failure]
    return "\n\n".join(["Medians. Stats that stay at 5 and skills that stay at 0 are left out.", *blocks,
                         "\n".join(_failures(failed, sum(map(len, groups.values()))))])


def world_summary(result: Result) -> str:
    """A run in which nobody acted."""
    events = ", ".join(f"{name} {n:,}" for name, n in result.events.items()) or "nothing"
    lines = [
        f"Turns: {result.turns:,}",
        f"Events: {events}",
        f"Creatures nearby at the end: {result.creatures}",
    ]
    if result.alive:
        lines.append(f"The player stood still and has {result.hp} hp left")
    elif result.killers:
        lines.append(f"The player stood still and was killed by: {counts(Counter(result.killers))}")
    lines.append(_speed([result], None))
    return "\n".join(lines + _failures([result] if result.failure else [], 1))


def table(results: list[Result]) -> str:
    """One line per game."""
    lines = [f"{'seed':>6}{'turns':>8}{'hp':>4}{'kills':>7}{'worlds':>8}{'chunks':>8}{'distance':>10}  end"]
    for r in results:
        end = "FAILED" if r.failure else "alive"
        if r.killers and not r.failure:
            end = f"killed by {', '.join(name + (f' x{n}' if n > 1 else '') for name, n in r.killers.items())}"
        kills = sum(r.kills.values())
        lines.append(f"{r.seed:>6}{r.turns:>8}{r.hp:>4}{kills:>7}{len(r.worlds):>8}{r.chunks:>8}"
                     f"{r.distance:>10}  {end}")
    return "\n".join(lines)


def quartiles(values: list[int]) -> tuple[int, int, int]:
    """Lower quartile, median and upper quartile, each one of the values itself."""
    ordered = sorted(values)
    return tuple(ordered[(len(ordered) - 1) * quarter // 4] for quarter in (1, 2, 3))


def _median(values: list[int]) -> int:
    return quartiles(values)[1]


def _speed(results: list[Result], elapsed: float | None) -> str:
    turns, seconds = sum(r.turns for r in results), sum(r.seconds for r in results)
    line = f"Speed: {turns / max(seconds, 1e-9):,.0f} turns/s per process"
    if elapsed:
        line += f"; {turns:,} turns in {elapsed:.1f} s, {turns / elapsed:,.0f} turns/s overall"
    return line


def _failures(failed: list[Result], games: int) -> list[str]:
    if not failed:
        return ["Failures: none"]
    lines = [f"FAILURES: {len(failed)} of {games} games"]
    for r in failed[:SHOWN_FAILURES]:
        f = r.failure
        lines.append(f"  seed {f['seed']}, turn {f['turn']}: {f['problems'][0]}")
        if len(f["problems"]) > 1:
            lines.append(f"    and {len(f['problems']) - 1} more problems")
        if f["in_bot"]:
            lines.append(f"    the {f['bot']} bot itself crashed")
        elif not f["reproduced"]:
            lines.append("    it did NOT happen again when the log was replayed")
        if f["file"]:
            lines.append(f"    {f['file']}{'' if f['opens'] else ' (seed and log only, cannot be opened)'}")
    if len(failed) > SHOWN_FAILURES:
        lines.append(f"  and {len(failed) - SHOWN_FAILURES} more; see them all with --verbose or --json")
    if any(r.failure["file"] for r in failed):
        lines.append("Show one again: python -m game.testkit check --save FILE")
    return lines


def by_noun(tallies) -> Counter:
    """Added up by body plan: an "ashen hound" and a "wax hound" are both a hound."""
    total = Counter()
    for tally in tallies:
        for name, n in tally.items():
            what = "the ground" if name.endswith(GROUND) else "food" if name.endswith(FOOD) else name.split()[-1]
            total[what] += n
    return total


def counts(counter: Counter) -> str:
    """The most common ones in words, the rest as one number."""
    parts = [f"{name} {n:,}" for name, n in counter.most_common(SHOWN_KINDS)]
    if rest := counter.total() - sum(n for _, n in counter.most_common(SHOWN_KINDS)):
        parts.append(f"others {rest:,}")
    return ", ".join(parts)
