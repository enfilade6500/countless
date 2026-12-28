"""Short reports. They are read by LLMs as often as by people, so every line has to earn its place."""

from collections import Counter

from .batch import Result

SHOWN_FAILURES = 5


def summary(results: list[Result], limit: int | None = None, elapsed: float | None = None) -> str:
    """The batch in a few lines. `limit` is the turn limit, `elapsed` the time the whole batch took."""
    games = len(results)
    if not games:
        return "No games played."
    failed = [r for r in results if r.failure]
    done = [r for r in results if not r.failure]  # a game cut short says nothing about balance
    lines = []
    if done:
        dead = Counter(r.killer or "unknown" for r in done if not r.alive)
        causes = f" (killed by: {_counts(dead)})" if dead else ""
        lines.append(f"Survived: {len(done) - dead.total()} of {len(done)}{causes}")
        low, middle, high = quartiles([r.turns for r in done])
        at_limit = "; survivors count as the limit" if limit and dead.total() < len(done) else ""
        lines.append(f"Lifespan: median {middle:,} turns, middle half {low:,} to {high:,}{at_limit}")
        kills = sum((Counter(r.kills) for r in done), Counter())
        lines.append(f"Kills: {_counts(kills) or 'none'}, {kills.total() / len(done):.1f} per game")
        lines.append(
            f"Explored: median {quartiles([r.chunks for r in done])[1]} chunks entered, "
            f"furthest {quartiles([r.distance for r in done])[1]} steps from the start"
        )
    lines.append(_speed(results, elapsed))
    lines += _failures(failed, games)
    return "\n".join(lines)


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
    elif result.killer:
        lines.append(f"The player stood still and was killed by a {result.killer}")
    lines.append(_speed([result], None))
    return "\n".join(lines + _failures([result] if result.failure else [], 1))


def table(results: list[Result]) -> str:
    """One line per game."""
    lines = [f"{'seed':>6}{'turns':>8}{'hp':>4}{'kills':>7}{'chunks':>8}{'distance':>10}  end"]
    for r in results:
        end = "FAILED" if r.failure else "alive" if r.alive else f"killed by {r.killer}"
        kills = sum(r.kills.values())
        lines.append(f"{r.seed:>6}{r.turns:>8}{r.hp:>4}{kills:>7}{r.chunks:>8}{r.distance:>10}  {end}")
    return "\n".join(lines)


def quartiles(values: list[int]) -> tuple[int, int, int]:
    """Lower quartile, median and upper quartile, each one of the values itself."""
    ordered = sorted(values)
    return tuple(ordered[(len(ordered) - 1) * quarter // 4] for quarter in (1, 2, 3))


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


def _counts(counter: Counter) -> str:
    return ", ".join(f"{name} {n:,}" for name, n in counter.most_common())
