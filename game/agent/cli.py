"""The command line.

python -m game new --seed 7             start a run
python -m game act "move n" "move e 5"  play turns; stops early if something happens
python -m game view                     look again without playing
python -m game debug teleport 40 12     change the state directly
python -m game play                     play in a loop, one action per line

The run is kept in a file (--save, default saves/run.json) between commands.
"""

import argparse
import sys
from pathlib import Path

from game.core import BadSave, Game, IllegalAction, load, observe, save
from game.core.state import PLAYER_ID

from .view import describe_all, parse_action, render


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
    act.add_argument("actions", nargs="+", metavar="ACTION",
                     help='such as "move ne", "attack w", wait or "move e 5"')
    act.set_defaults(run=_act)

    debug = commands.add_parser(
        "debug", parents=[shared],
        help="teleport X Y | spawn KIND X Y [HP ALERT] | remove X Y | "
             'tiles X Y "##..#" | reveal | forget | hp N | die',
    )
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
    # Read them all first, so a typo at the end does not leave half a plan played.
    plan = [action for text in args.actions for action, count in [parse_action(text)] for _ in range(count)]
    told, stop = play_plan(game, plan)
    save(game, args.save)
    print(render(observe(game), told))
    if stop:
        print(stop)
    return 0


def play_plan(game: Game, plan: list[tuple]) -> tuple[list[str], str | None]:
    """Play actions in order, stopping early if one is impossible or something unexpected happens.

    Returns what happened, one line per event, and why it stopped. If not even
    the first action was possible, that is an error.
    """
    told: list[str] = []
    met = {c["id"] for c in observe(game)["creatures"]}
    for played, action in enumerate(plan):
        try:
            game.step(action)
        except IllegalAction as error:
            if played == 0:
                raise
            return told, f"Stopped after {played} of {len(plan)}: {error}."
        view = observe(game)
        told += [f"Turn {view['turn']}: {line}" for line in describe_all(view["events"])]
        surprise = _surprise(action, view, met)
        if surprise and played + 1 < len(plan):
            return told, f"Stopped after {played + 1} of {len(plan)}: {surprise}."
        met |= {c["id"] for c in view["creatures"]}
    return told, None


def _surprise(action: tuple, view: dict, met: set[int]) -> str | None:
    """A reason to think again before playing on."""
    if not view["alive"]:
        return "you died"
    for event in view["events"]:
        if event["type"] == "death":
            return f"the {event['kind']} #{event['id']} died"
    for creature in view["creatures"]:
        if creature["id"] not in met:
            return f"a {creature['kind']} #{creature['id']} came into view"
    for event in view["events"]:
        if event["type"] == "notice":
            return f"the {event['kind']} #{event['id']} noticed you"
        # While fighting, being hit back is expected.
        if event["type"] == "attack" and event["target"] == PLAYER_ID and action[0] != "attack":
            return f"the {event['kind']} #{event['id']} attacked you"
    return None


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
            action, count = parse_action(line)
            told, stop = play_plan(game, [action] * count)
        except IllegalAction as error:
            print(f"Not possible: {error}")
            continue
        save(game, args.save)
        print(render(observe(game), told))
        if stop:
            print(stop)
    return 0
