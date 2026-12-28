"""Plays many games unattended, checking each one, on several processors."""

import json
import multiprocessing
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import perf_counter

from game.core import Game, observe
from game.core.rules import CHUNK
from game.core.state import PLAYER_ID

from . import failures
from .bots import BOTS
from .checker import Checker
from .scenario import build

FAILURE_FOLDER = Path("saves/failures")


@dataclass
class Job:
    """One game to play. It holds plain data only, so it can be sent to another process."""

    seed: int
    bot: str
    turns: int
    setup: dict | None = None  # arguments for `build`; None plays in the open world
    checking: bool = True
    away: bool = False  # kill the player first, so that the world runs undisturbed
    folder: Path = FAILURE_FOLDER

    def start(self) -> Game:
        game = Game(self.seed) if self.setup is None else build(seed=self.seed, **self.setup)
        if self.away:
            game.debug("die")
        return game


@dataclass
class Result:
    """What happened in one game."""

    seed: int
    turns: int = 0
    alive: bool = True
    hp: int = 0
    killer: str | None = None
    kills: dict[str, int] = field(default_factory=dict)
    creatures: int = 0  # still alive near the player at the end
    chunks: int = 0  # chunks the player set foot in
    distance: int = 0  # furthest from where it began, in steps
    events: dict[str, int] = field(default_factory=dict)  # how many of each type
    failure: dict | None = None  # turn, problems, file
    seconds: float = field(default=0.0, compare=False)

    def as_dict(self) -> dict:
        return asdict(self)


def play(job: Job) -> Result:
    """Play one game. Whatever goes wrong ends up in the result, never as an exception."""
    result = Result(job.seed)
    kills, events, entered = Counter(), Counter(), set()
    game = checker = None
    played = 0  # log entries before the turn being played
    deciding = False
    entry: list = []  # the log entry being played, if any
    problems, trace = [], None
    start = perf_counter()
    try:
        game = job.start()
        bot = BOTS[job.bot](job.seed)
        checker = Checker(game) if job.checking else None
        played = len(game.log)
        x, y = game.player.x, game.player.y
        entered.add((x // CHUNK, y // CHUNK))
        problems = checker() if checker else []
        while not problems and game.turn < job.turns and (game.player.alive or job.away):
            played, entry = len(game.log), []
            deciding = True
            action = None if job.away else bot(observe(game))
            deciding = False
            entry = [action]
            for event in game.step(action):
                events[event["type"]] += 1
                if event["type"] == "death":
                    if event["id"] == PLAYER_ID:
                        result.killer = event["killer"]
                    else:
                        kills[event["kind"]] += 1
            player = game.player
            entered.add((player.x // CHUNK, player.y // CHUNK))
            result.distance = max(result.distance, abs(player.x - x), abs(player.y - y))
            if checker:
                problems = checker()
    except Exception as error:
        problems, trace = [failures.describe_crash(error)], traceback.format_exc()
    result.seconds = perf_counter() - start
    result.kills, result.events = dict(sorted(kills.items())), dict(sorted(events.items()))
    result.chunks = len(entered)
    if game is not None:
        result.turns, result.alive, result.hp = game.turn, game.player.alive, game.player.hp
        result.creatures = sum(len(chunk.creatures) for chunk in game._active.values())
    if problems:
        thorough_from = None
        if checker and checker.thorough and not trace:
            # Found by a thorough check, so it may have begun on any turn since the last one.
            thorough_from = max(1, played + 1 - checker.thorough_every)
        result.failure = _record(job, game, played, entry, problems, trace, deciding, thorough_from)
    return result


def _record(job: Job, game: Game | None, played: int, entry: list, problems: list[str],
            trace: str | None, deciding: bool, thorough_from: int | None) -> dict:
    """Describe a failure and write its file."""
    log = [] if game is None else game.log[:played]
    turn = 0 if game is None else sum(e is None or e[0] != "debug" for e in log) + (len(entry) or deciding)
    # Play it again, to pin down the turn and to be sure that the file shows the failure.
    again = None if deciding or game is None else failures.first_problem(job.seed, log + entry, thorough_from)
    if again:
        count, problems = again
        if count:
            whole = log + entry
            log, entry = whole[: count - 1], [whole[count - 1]]
            turn = sum(e is None or e[0] != "debug" for e in whole[:count])
    failure = {
        "seed": job.seed, "bot": job.bot, "turn": turn, "problems": problems[:10],
        "in_bot": deciding, "reproduced": bool(again), "traceback": trace,
    }
    path = job.folder / f"{job.bot}-seed{job.seed}-turn{turn}.json"
    try:
        failure["opens"] = failures.write(path, job.seed, log, entry, failure)
        failure["file"] = str(path)
    except (OSError, TypeError, ValueError) as error:  # a full disk, or a bot that returned nonsense
        failure["file"] = None
        failure["problems"] = [*failure["problems"], f"no file was written: {error}"]
    return failure


def run_batch(bot: str, games: int = 100, turns: int = 2000, first_seed: int = 1, workers: int = 1,
              setup: dict | None = None, checking: bool = True, away: bool = False,
              folder: Path = FAILURE_FOLDER) -> list[Result]:
    """Play `games` games, on seeds counting up from `first_seed`, and return the results in that order.

    The number of workers changes only the speed. A script that asks for more
    than one must keep its own code under `if __name__ == "__main__":`, because
    each worker process imports the script again.
    """
    if bot not in BOTS:
        raise ValueError(f"no such bot: {bot!r}; there are {', '.join(BOTS)}")
    jobs = [Job(seed, bot, turns, setup, checking, away, Path(folder))
            for seed in range(first_seed, first_seed + games)]
    if workers <= 1 or games <= 1:
        return [play(job) for job in jobs]
    return _play_in_processes(jobs, min(workers, games))


def _play_in_processes(jobs: list[Job], workers: int) -> list[Result]:
    # "spawn" behaves the same on every system, and starts each worker clean.
    def pool(size: int) -> ProcessPoolExecutor:
        return ProcessPoolExecutor(size, mp_context=multiprocessing.get_context("spawn"))

    results: dict[int, Result] = {}
    with pool(workers) as executor:
        try:
            futures = [(job, executor.submit(play, job)) for job in jobs]
        except BrokenProcessPool:
            futures = []
        for job, future in futures:
            try:
                results[job.seed] = future.result()
            except BrokenProcessPool:
                pass

    # A process that dies outright takes the whole pool with it, and does not say
    # which game it was playing. So play what is left one at a time.
    executor = None
    for job in jobs:
        if job.seed in results:
            continue
        executor = executor or pool(1)
        try:
            results[job.seed] = executor.submit(play, job).result()
        except BrokenProcessPool:
            executor.shutdown()
            executor = None
            problem = "the process playing this game died"
            results[job.seed] = Result(job.seed, failure={
                "seed": job.seed, "bot": job.bot, "turn": 0, "problems": [problem], "in_bot": False,
                "reproduced": True, "traceback": None, "opens": False, "file": None,
            })
    if executor:
        executor.shutdown()
    return [results[job.seed] for job in jobs]


def write_json(path: Path, results: list[Result]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([r.as_dict() for r in results], indent=1) + "\n", encoding="utf-8")
