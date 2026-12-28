"""The command line.

python -m game new --seed 7             start a run
python -m game act "move n" "attack e"  play one or more turns
python -m game view                     look again without playing
python -m game debug teleport 40 12     change the state directly
python -m game play                     play in a loop, one action per line

The run is kept in a file (--save, default saves/run.json) between commands.
"""

import argparse
import sys
from pathlib import Path

from game.core import BadSave, Game, IllegalAction, load, observe, save

from .view import parse_action, render


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except FileNotFoundError:
        print(f"Error: no run at {args.save}; start one with: new --seed N", file=sys.stderr)
    except (IllegalAction, BadSave, FileExistsError) as error:
        print(f"Error: {error}", file=sys.stderr)
    return 1


def _parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--save", type=Path, default=Path("saves/run.json"), help="the run's file")
    parser = argparse.ArgumentParser(
        prog="python -m game", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    new = commands.add_parser("new", parents=[shared], help="start a run")
    new.add_argument("--seed", type=int, required=True)
    new.add_argument("--force", action="store_true", help="replace the run already in the file")
    new.set_defaults(run=_new)

    commands.add_parser("view", parents=[shared], help="show the run").set_defaults(run=_view)

    act = commands.add_parser("act", parents=[shared], help="play turns")
    act.add_argument("actions", nargs="+", metavar="ACTION", help='such as "move ne", "attack w" or wait')
    act.set_defaults(run=_act)

    debug = commands.add_parser("debug", parents=[shared], help="teleport X Y | spawn KIND X Y | hp N")
    # REMAINDER, so that a negative coordinate is not taken for an option.
    debug.add_argument("words", nargs=argparse.REMAINDER, metavar="...")
    debug.set_defaults(run=_debug)

    commands.add_parser("play", parents=[shared], help="play in a loop").set_defaults(run=_play)
    return parser


def _new(args) -> int:
    if args.save.exists() and not args.force:
        raise FileExistsError(f"{args.save} already holds a run; add --force to replace it")
    game = Game(args.seed)
    save(game, args.save)
    print(render(observe(game)))
    return 0


def _view(args) -> int:
    print(render(observe(load(args.save))))
    return 0


def _act(args) -> int:
    game = load(args.save)
    events, played, problem = [], 0, None
    for text in args.actions:
        try:
            game.step(parse_action(text))
        except IllegalAction as error:
            problem = f'Stopped at "{text}": {error}. Played {played} of {len(args.actions)}.'
            break
        played += 1
        events += observe(game)["events"]
    if played:
        save(game, args.save)
    print(render(observe(game), events))
    if problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


def _debug(args) -> int:
    game = load(args.save)
    game.debug(*(_number_or_word(word) for word in args.words))
    save(game, args.save)
    print(render(observe(game)))
    return 0


def _number_or_word(word: str) -> int | str:
    try:
        return int(word)
    except ValueError:
        return word


def _play(args) -> int:
    game = load(args.save)
    print(render(observe(game)))
    while game.player.alive:
        try:
            line = input('Action ("quit" to stop): ').strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line in ("quit", "q"):
            break
        try:
            game.step(parse_action(line))
        except IllegalAction as error:
            print(f"Not possible: {error}")
            continue
        save(game, args.save)
        print(render(observe(game)))
    return 0
