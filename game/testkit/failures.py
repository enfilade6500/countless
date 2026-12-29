"""Turns a failed game into one file that shows the failure again.

The file is an ordinary save of the last good moment, so the player, the viewer
and `load` can open it. An extra "failure" entry holds what went wrong and the
one log entry that, played next, brings it about.
"""

import json
import traceback
from pathlib import Path

from game.core import Game, replay
from game.core.replay import apply
from game.core.save import FORMAT, to_dict

from .checker import Checker


def first_problem(seed: int, log: list, thorough_from: int | None = None) -> tuple[int, int, list[str]] | None:
    """Play a log with the checker on, and return (entries played, turn, problems) where it first fails.

    From `thorough_from` entries on, the whole world is read after each one.
    A crash counts as a problem, and so does a log that cannot be played.
    """
    played = turn = 0
    try:
        game = Game(seed)
        checker = Checker(game)
        problems = checker()
        while not problems and played < len(log):
            played, turn = played + 1, turn_after(game, log[played])
            if thorough_from is not None and played >= thorough_from:
                checker.thorough_every = 1
            apply(game, log[played - 1])
            problems = checker()
    except Exception as error:
        problems = [describe_crash(error)]
    return (played, turn, problems) if problems else None


def turn_after(game: Game, entry) -> int:
    """The turn that playing this log entry next begins."""
    return game.turn + (entry is None or entry[0] not in ("debug", "begin"))


def describe_crash(error: Exception) -> str:
    where = traceback.extract_tb(error.__traceback__)[-1]
    return f"{type(error).__name__}: {error} ({Path(where.filename).name}:{where.lineno} in {where.name})"


def write(path: Path, seed: int, log: list, next_entry: list, failure: dict) -> bool:
    """Save the game after `log`. False if that is not possible, and only the seed and log were kept.

    `next_entry` is a list of one log entry, or empty when the failure needs none.
    """
    try:
        data = to_dict(replay(seed, log))
        opens = True
    except Exception:  # the recording itself is what fails, so there is no good moment to save
        data = {"format": FORMAT, "seed": seed, "log": log}
        opens = False
    data["failure"] = {**failure, "next": next_entry}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    return opens
