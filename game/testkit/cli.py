"""Test the game with nobody playing.

python -m game.testkit run --bot random --games 200   play whole games, checking every turn
python -m game.testkit scenario FILE                  play a situation drawn in a file
python -m game.testkit survey --seed 7 --worlds 30    what worlds are like, and how hard
python -m game.testkit growth --bot forager           how skills and base stats come along, by background
python -m game.testkit world --seed 7                 let the world run by itself
python -m game.testkit check --save FILE              check a save, or show a failure again
python -m game.testkit bench                          turns per second

The exit code is 1 if anything failed. A failed game is saved under
saves/failures/, one turn before it goes wrong.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from time import perf_counter

from game.core import BACKGROUNDS, BadSave, IllegalAction, load, replay, save

from . import bench, failures, survey
from .batch import FAILURE_FOLDER, RANDOM, Job, play, run_batch, write_json
from .bots import BOTS
from .checker import check
from .report import growth, summary, table, world_summary
from .scenario import BadScenario, build, read_file


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except FileNotFoundError as error:
        print(f"Error: no such file: {error.filename}", file=sys.stderr)
    except (BadSave, BadScenario, IllegalAction) as error:
        print(f"Error: {error}", file=sys.stderr)
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m game.testkit", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    # The defaults are None, so that a scenario file can give its own.
    batch = argparse.ArgumentParser(add_help=False)
    batch.add_argument("--bot", choices=BOTS)
    batch.add_argument("--games", type=_count, help="how many (default 100; scenario 1)")
    batch.add_argument("--turns", type=_count, help="longest game (default 2000; scenario 200)")
    batch.add_argument("--seed", type=int, help="the first seed (default 1)")
    batch.add_argument("--workers", type=_count, default=os.cpu_count() or 1,
                       help="processes (default all cores)")
    batch.add_argument("--no-check", action="store_true", help="skip the consistency checker, for speed")
    batch.add_argument("--verbose", action="store_true", help="one line per game, and full failures")
    batch.add_argument("--json", type=Path, metavar="FILE", help="write every game's result")
    batch.add_argument("--failures", type=Path, default=FAILURE_FOLDER, metavar="FOLDER",
                       help=f"where failed games are saved (default {FAILURE_FOLDER})")

    run = commands.add_parser("run", parents=[batch], help="play whole games")
    run.add_argument("--world", type=_world_number, metavar="N",
                     help='start in this world; "random" gives each game one of its own (default: home)')
    run.add_argument("--waking", action="store_true",
                     help="play on after a death; normally the first death ends a game")
    run.add_argument("--background", choices=[*BACKGROUNDS, RANDOM], help="who the player was (default: nobody)")
    run.set_defaults(run=_run)

    growing = commands.add_parser("growth", help="skills and base stats after so many turns, by background")
    growing.add_argument("--bot", choices=BOTS, default="forager")
    growing.add_argument("--games", type=_count, default=10, help="for each background (default 10)")
    growing.add_argument("--marks", type=_count, nargs="+", default=[500, 1000, 2000, 5000], metavar="TURN")
    growing.add_argument("--background", choices=BACKGROUNDS, help="only this one")
    growing.add_argument("--seed", type=int, default=1)
    growing.add_argument("--world", type=_world_number, default=RANDOM, metavar="N", help="(default random)")
    growing.add_argument("--workers", type=_count, default=os.cpu_count() or 1)
    growing.set_defaults(run=_growth)

    surveying = commands.add_parser("survey", help="two lines for each of many worlds; reveals everything")
    surveying.add_argument("--seed", type=int, default=1, help="the run whose worlds they are (default 1)")
    surveying.add_argument("--first", type=int, default=1, help="number of the first world (default 1)")
    surveying.add_argument("--worlds", type=_count, default=30, help="how many (default 30)")
    surveying.add_argument("--games", type=int, default=10,
                           help="games of the explorer in each (default 10, 0 for none)")
    surveying.add_argument("--turns", type=_count, default=500, help="longest game (default 500)")
    surveying.add_argument("--workers", type=_count, default=os.cpu_count() or 1)
    surveying.add_argument("--json", type=Path, metavar="FILE", help="write everything found")
    surveying.set_defaults(run=_survey)

    scenario = commands.add_parser("scenario", parents=[batch], help="play a situation drawn in a file")
    scenario.add_argument("file", type=Path)
    scenario.add_argument("--setup", type=Path, metavar="SAVE",
                          help="only set it up, and save it for `python -m game`")
    scenario.set_defaults(run=_scenario)

    world = commands.add_parser("world", help="let the world run with nobody acting")
    world.add_argument("--seed", type=int, default=1)
    world.add_argument("--world", type=_world_number, metavar="N", help="another world than home")
    world.add_argument("--turns", type=_count, default=5000)
    world.add_argument("--player", action="store_true",
                       help="leave the player standing there to be found; normally it is killed first, "
                            "because creatures ignore the dead")
    world.add_argument("--failures", type=Path, default=FAILURE_FOLDER, metavar="FOLDER")
    world.set_defaults(run=_world)

    checking = commands.add_parser("check", help="check a save and replay its log")
    checking.add_argument("--save", type=Path, required=True)
    checking.set_defaults(run=_check)

    commands.add_parser("bench", help="turns per second").set_defaults(run=_bench)
    return parser


def _count(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def _world_number(text: str) -> int | str:
    return text if text == RANDOM else int(text)


def _run(args) -> int:
    return _play_batch(args, "", {"bot": "random", "games": 100, "turns": 2000, "seed": 1})


def _scenario(args) -> int:
    setup, wanted = read_file(args.file)
    wanted = {"bot": "explorer", "games": 1, "turns": 200, "seed": 1, **wanted}
    if wanted["bot"] not in BOTS:
        raise BadScenario(f"no such bot: {wanted['bot']!r}; there are {', '.join(BOTS)}")
    seed = wanted["seed"] if args.seed is None else args.seed
    try:
        game = build(seed=seed, **setup)  # so that a mistake in the file is an error, not a failed game
    except TypeError as error:
        raise BadScenario(f"{args.file}: {error}") from error
    if args.setup:
        save(game, args.setup)
        print(f"Set up and saved. Look at it: python -m game view --save {args.setup}")
        return 0
    return _play_batch(args, f"{args.file.stem}: ", wanted, setup)


def _play_batch(args, title: str, defaults: dict, setup: dict | None = None) -> int:
    bot, games, turns, seed = (
        defaults[name] if getattr(args, name) is None else getattr(args, name)
        for name in ("bot", "games", "turns", "seed")
    )
    start = perf_counter()
    results = run_batch(bot, games, turns, seed, args.workers, setup, not args.no_check, folder=args.failures,
                        world=getattr(args, "world", None), waking=getattr(args, "waking", False),
                        background=getattr(args, "background", None))
    elapsed = perf_counter() - start
    checked = "not checked" if args.no_check else "checked every turn"
    seeds = f"seeds {seed} to {seed + games - 1}" if games > 1 else f"seed {seed}"
    print(f"{title}{games} x {bot} bot, {seeds}, up to {turns:,} turns, {checked}")
    if args.verbose:
        print(table(results))
    print(summary(results, turns, elapsed))
    if args.verbose:
        for result in results:
            if result.failure:
                print(f"\nSeed {result.seed}:", *result.failure["problems"], sep="\n  ")
                print(result.failure["traceback"] or "")
    if args.json:
        write_json(args.json, results)
    return 1 if any(r.failure for r in results) else 0


def _world(args) -> int:
    job = Job(args.seed, "idle", args.turns, away=not args.player, folder=args.failures, world=args.world)
    result = play(job)
    print(f"The world of seed {args.seed}, nobody acting, checked every turn")
    print(world_summary(result))
    return 1 if result.failure else 0


def _growth(args) -> int:
    marks = tuple(sorted(set(args.marks)))
    start = perf_counter()
    groups = {
        name: run_batch(args.bot, args.games, marks[-1], args.seed, args.workers, checking=False,
                        world=args.world, waking=True, background=name, marks=marks)
        for name in ([args.background] if args.background else BACKGROUNDS)
    }
    print(f"{args.games} x {args.bot} bot for each background, playing on after a death")
    print(growth(groups))
    print(f"Took {perf_counter() - start:.1f} s")
    return 1 if any(r.failure for results in groups.values() for r in results) else 0


def _survey(args) -> int:
    start = perf_counter()
    entries = survey.survey(args.seed, range(args.first, args.first + args.worlds),
                            args.games, args.turns, args.workers)
    print(f"Worlds {args.first} to {args.first + args.worlds - 1} of seed {args.seed}"
          + (f", {args.games} explorers in each for up to {args.turns:,} turns" if args.games else ""))
    print(survey.report(entries, args.turns))
    print(f"Took {perf_counter() - start:.1f} s")
    if args.json:
        survey.write_json(args.json, entries)
    return 1 if any(entry.failures for entry in entries) else 0


def _check(args) -> int:
    try:
        data = json.loads(args.save.read_text(encoding="utf-8"))
        seed, log, failure = data["seed"], data["log"], data.get("failure")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise BadSave(f"{args.save} is not a save file") from error

    if failure:
        print(f"Recorded failure, {failure['bot']} bot, turn {failure['turn']}: {failure['problems'][0]}")
        if failure["in_bot"]:
            print(f"The bot crashed, not the game. Run it again: python -m game.testkit run "
                  f"--bot {failure['bot']} --seed {seed} --games 1 --turns {failure['turn']}")
    entries = log + (failure["next"] if failure else [])
    # The recorded problem may only show in a thorough check, so use those near the end.
    found = failures.first_problem(seed, entries, thorough_from=len(log) if failure else None)
    if found:
        count, _, problems = found
        print(f"FAILED at log entry {count} of {len(entries)}: {_entry(entries, count)}")
        print(*(f"  {p}" for p in problems[:10]), sep="\n")
        return 1
    print(f"Played {len(entries)} log entries from seed {seed}, checking each: no problems")
    if failure:
        if failure["in_bot"]:
            return 1  # the game is sound, but the crash has not been looked for
        print("The recorded failure no longer happens")
        return 0

    game = load(args.save)
    problems = check(game, thorough=True)
    if game.fingerprint() != replay(seed, log).fingerprint():
        problems.append("the saved state is not what its seed and log lead to")
    print(*(problems or ["The saved state is valid, and is what its seed and log lead to"]), sep="\n")
    return 1 if problems else 0


def _entry(entries: list, count: int) -> str:
    if not count:
        return "the new game itself"
    entry = entries[count - 1]
    return "nobody acting" if entry is None else " ".join(map(str, entry))


def _bench(args) -> int:
    bench.main()
    return 0
