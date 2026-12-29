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

from game.core import Game, doing, observe
from game.core.character import BACKGROUNDS, SKILLS
from game.core.kinds import craft_of
from game.core.rng import derive
from game.core.rules import CHUNK
from game.core.state import PLAYER_ID

from . import failures
from .bots import BOTS
from .checker import Checker
from .scenario import build

FAILURE_FOLDER = Path("saves/failures")
GROUND, FOOD = " (ground)", " (food)"


RANDOM = "random"


def random_world(seed: int) -> int:
    return 1 + derive(seed, "batch world") % 999_999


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
    world: int | str | None = None  # start in that one, or with "random" in one that depends on the seed
    waking: bool = False  # play on after a death; normally the first one ends the game
    bot_seed: int | None = None  # the game's own seed if left out
    background: str | None = None  # who the player was, or with "random" somebody who depends on the seed
    marks: tuple[int, ...] = ()  # turns at which to note how far the character has come

    def start(self) -> Game:
        background = self.background
        if background == RANDOM:
            background = list(BACKGROUNDS)[derive(self.seed, "batch background") % len(BACKGROUNDS)]
        if self.setup is None:
            game = Game(self.seed)
            if background:
                game.begin(background)
        else:
            game = build(seed=self.seed, background=background, **self.setup)
        world = random_world(self.seed) if self.world == RANDOM else self.world
        if world is not None and world != game.world.number:
            game.debug("world", world)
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
    first_death: int | None = None  # the turn
    killers: dict[str, int] = field(default_factory=dict)  # what killed the player, and how often
    kills: dict[str, int] = field(default_factory=dict)  # by the player
    eaten: int = 0  # creatures killed by other creatures
    worlds: list[int] = field(default_factory=list)  # those the player was in, in order
    creatures: int = 0  # still alive near the player at the end
    chunks: int = 0  # chunks the player set foot in
    distance: int = 0  # furthest from where it first stood in a world, in steps
    events: dict[str, int] = field(default_factory=dict)  # how many of each type
    stats: dict[str, int] = field(default_factory=dict)  # base stats at the end
    skills: dict[str, int] = field(default_factory=dict)  # levels at the end, those above 0
    gathered: dict[str, int] = field(default_factory=dict)  # pieces, by what they are: see `_sort_of`
    growth: dict[int, dict] = field(default_factory=dict)  # by the turn asked for in `marks`: stats and skills then
    failure: dict | None = None  # turn, problems, file
    seconds: float = field(default=0.0, compare=False)

    @property
    def deaths(self) -> int:
        return sum(self.killers.values())

    @property
    def lifespan(self) -> int:
        """Turns up to the first death, or all of them."""
        return self.turns if self.first_death is None else self.first_death

    def as_dict(self) -> dict:
        return asdict(self)


def _sort_of(material) -> str:
    if material.form in ("ground", "rough"):
        return "soil"
    return {"woodcutting": "wood", "quarrying": "stone", "foraging": "plants"}[craft_of(material.form)]


def _so_far(game: Game) -> dict:
    character = game.character
    levels = {name: character.level(name) for name in SKILLS}
    return {"stats": dict(character.stats), "skills": {name: level for name, level in levels.items() if level}}


def play(job: Job) -> Result:
    """Play one game. Whatever goes wrong ends up in the result, never as an exception."""
    result = Result(job.seed)
    kills, killers, events, gathered = Counter(), Counter(), Counter(), Counter()
    entered, began = set(), {}  # chunks, and where it first stood in each world
    game = checker = None
    played = turn = 0  # log entries before the turn being played, and its number
    deciding = False
    entry: list = []  # the log entry being played, if any
    problems, trace = [], None
    start = perf_counter()
    try:
        game = job.start()
        bot = BOTS[job.bot](job.seed if job.bot_seed is None else job.bot_seed)
        checker = Checker(game) if job.checking else None
        played = len(game.log)
        began[game.world.number] = game.player.x, game.player.y
        entered.add((game.world.number, game.player.x // CHUNK, game.player.y // CHUNK))
        problems = checker() if checker else []
        while not problems and game.turn < job.turns and (game.player.alive or job.away or job.waking):
            played, turn, entry = len(game.log), game.turn + 1, []
            deciding = True
            action = None if job.away else bot(observe(game))
            deciding = False
            entry = [action]
            happened = game.step(action)
            ate = any(event["type"] == "eat" and event["damage"] for event in happened)
            for event in happened:
                events[event["type"]] += 1
                if event["type"] == "gather":
                    gathered[_sort_of(doing.material_of(game, event["item"])[0])] += event["count"]
                if event["type"] == "death":
                    if event["id"] == PLAYER_ID:
                        # Ground and food kill too. Their names say so, because reports group by the last word.
                        by_creature = event["killer"] in game.nature.species
                        killers[event["killer"] + ("" if by_creature else FOOD if ate else GROUND)] += 1
                        if result.first_death is None:
                            result.first_death = game.turn
                    elif event["killer"] == "you":
                        kills[event["kind"]] += 1
                    else:
                        result.eaten += 1
            player, number = game.player, game.world.number
            entered.add((number, player.x // CHUNK, player.y // CHUNK))
            x, y = began.setdefault(number, (player.x, player.y))
            result.distance = max(result.distance, abs(player.x - x), abs(player.y - y))
            for mark in job.marks[len(result.growth) :]:
                if game.turn >= mark:
                    result.growth[mark] = _so_far(game)
            if checker:
                problems = checker()
    except Exception as error:
        problems, trace = [failures.describe_crash(error)], traceback.format_exc()
    result.seconds = perf_counter() - start
    result.kills, result.events = dict(sorted(kills.items())), dict(sorted(events.items()))
    result.killers, result.worlds = dict(sorted(killers.items())), list(began)
    result.chunks, result.gathered = len(entered), dict(sorted(gathered.items()))
    if game is not None:
        result.turns, result.alive, result.hp = game.turn, game.player.alive, game.player.hp
        vars(result).update(_so_far(game))
        result.creatures = sum(len(chunk.creatures) for chunk in game._active.values())
    if problems:
        thorough_from = None
        if checker and checker.thorough and not trace:
            # Found by a thorough check, so it may have begun on any turn since the last one.
            thorough_from = max(1, played + 1 - checker.thorough_every)
        result.failure = _record(job, game, played, turn, entry, problems, trace, deciding, thorough_from)
    return result


def _record(job: Job, game: Game | None, played: int, turn: int, entry: list, problems: list[str],
            trace: str | None, deciding: bool, thorough_from: int | None) -> dict:
    """Describe a failure and write its file."""
    log = [] if game is None else game.log[:played]
    # Play it again, to pin down the turn and to be sure that the file shows the failure.
    again = None if deciding or game is None else failures.first_problem(job.seed, log + entry, thorough_from)
    if again:
        count, turn, problems = again
        if count:
            whole = log + entry
            log, entry = whole[: count - 1], [whole[count - 1]]
    failure = {
        "seed": job.seed, "bot": job.bot, "turn": turn, "problems": problems[:10],
        "in_bot": deciding, "reproduced": bool(again), "traceback": trace,
    }
    started = "" if job.world is None else f"-world{job.world}"
    path = job.folder / f"{job.bot}-seed{job.seed}{started}-turn{turn}.json"
    try:
        failure["opens"] = failures.write(path, job.seed, log, entry, failure)
        failure["file"] = str(path)
    except (OSError, TypeError, ValueError) as error:  # a full disk, or a bot that returned nonsense
        failure["file"] = None
        failure["problems"] = [*failure["problems"], f"no file was written: {error}"]
    return failure


def run_batch(bot: str, games: int = 100, turns: int = 2000, first_seed: int = 1, workers: int = 1,
              setup: dict | None = None, checking: bool = True, away: bool = False,
              folder: Path = FAILURE_FOLDER, world: int | str | None = None, waking: bool = False,
              background: str | None = None, marks: tuple[int, ...] = ()) -> list[Result]:
    """Play `games` games, on seeds counting up from `first_seed`, and return the results in that order.

    The number of workers changes only the speed. A script that asks for more
    than one must keep its own code under `if __name__ == "__main__":`, because
    each worker process imports the script again.
    """
    if bot not in BOTS:
        raise ValueError(f"no such bot: {bot!r}; there are {', '.join(BOTS)}")
    jobs = [Job(seed, bot, turns, setup, checking, away, Path(folder), world, waking, None, background, marks)
            for seed in range(first_seed, first_seed + games)]
    return play_all(jobs, workers)


def play_all(jobs: list[Job], workers: int = 1) -> list[Result]:
    """The results in the order of the jobs."""
    if workers <= 1 or len(jobs) <= 1:
        return [play(job) for job in jobs]
    return _play_in_processes(jobs, min(workers, len(jobs)))


def _play_in_processes(jobs: list[Job], workers: int) -> list[Result]:
    # "spawn" behaves the same on every system, and starts each worker clean.
    def pool(size: int) -> ProcessPoolExecutor:
        return ProcessPoolExecutor(size, mp_context=multiprocessing.get_context("spawn"))

    results: dict[int, Result] = {}  # by the job's place in the list
    with pool(workers) as executor:
        try:
            futures = [executor.submit(play, job) for job in jobs]
        except BrokenProcessPool:
            futures = []
        for i, future in enumerate(futures):
            try:
                results[i] = future.result()
            except BrokenProcessPool:
                pass

    # A process that dies outright takes the whole pool with it, and does not say
    # which game it was playing. So play what is left one at a time.
    executor = None
    for i, job in enumerate(jobs):
        if i in results:
            continue
        executor = executor or pool(1)
        try:
            results[i] = executor.submit(play, job).result()
        except BrokenProcessPool:
            executor.shutdown()
            executor = None
            problem = "the process playing this game died"
            results[i] = Result(job.seed, failure={
                "seed": job.seed, "bot": job.bot, "turn": 0, "problems": [problem], "in_bot": False,
                "reproduced": True, "traceback": None, "opens": False, "file": None,
            })
    if executor:
        executor.shutdown()
    return [results[i] for i in range(len(jobs))]


def write_json(path: Path, results: list[Result]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([r.as_dict() for r in results], indent=1) + "\n", encoding="utf-8")
