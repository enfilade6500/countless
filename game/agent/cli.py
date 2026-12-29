"""The command line.

python -m game new --seed 7             start a run
python -m game act "move n" "move e 5"  play turns; stops early if something happens
python -m game view                     look again without playing
python -m game next                     for playtesting: jump to the next world
python -m game prev                     and to the previous one
python -m game look 20 14               describe a place from afar, or look ne 5; takes no turn
python -m game character                your stats and skills; pack shows what you carry
python -m game debug teleport 40 12     change the state directly
python -m game play                     play in a loop, one action per line

The run is kept in a file (--save, default saves/run.json) between commands.
"""

import argparse
import sys
from pathlib import Path

from game.core import BACKGROUNDS, BadSave, Game, IllegalAction, OldSave, examine, load, observe, save
from game.core.state import PLAYER_ID

from .view import character_sheet, describe_all, look, pack_list, parse_action, place, render, resolve


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if "words" in args:
        _take_out_save(args)
    try:
        return args.run(args)
    except FileNotFoundError:
        print(f"Error: no run at {args.save}; start one with: new --seed N", file=sys.stderr)
    except OldSave as error:
        print(f"Error: {args.save}: {error}. Start afresh with: new --seed N --force", file=sys.stderr)
    except (IllegalAction, BadSave, FileExistsError) as error:
        print(f"Error: {error}", file=sys.stderr)
    return 1


def _take_out_save(args) -> None:
    """REMAINDER also swallows a --save after the words. Ignoring it would read, or change, another run."""
    parser = argparse.ArgumentParser(prog="python -m game", add_help=False, allow_abbrev=False)
    parser.add_argument("--save", type=Path, default=args.save)
    found, words = parser.parse_known_args([word for word in args.words if word != "--"])
    args.save, args.words = found.save, words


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
    new.add_argument("--background", choices=list(BACKGROUNDS), help="who you were before the first turn")
    new.set_defaults(run=_new)

    commands.add_parser("view", parents=[shared], help="show the run").set_defaults(run=_view)

    act = commands.add_parser("act", parents=[shared], help="play turns")
    act.add_argument("actions", nargs="+", metavar="ACTION",
                     help='such as "move ne", "attack w", wait, "move e 5", "gather n 20", "study e 3" or "eat ITEM"')
    act.set_defaults(run=_act)

    for word, show, help_ in (
        ("character", character_sheet, "your stats and skills"), ("pack", pack_list, "what you carry"),
    ):
        sheet = commands.add_parser(word, parents=[shared], help=help_)
        sheet.set_defaults(run=_sheet, show=show)

    look_at = commands.add_parser("look", parents=[shared], help="X Y | DIRECTION STEPS: describe a place from afar")
    look_at.add_argument("words", nargs=argparse.REMAINDER, metavar="...")
    look_at.set_defaults(run=_look)

    for word, by in (("next", 1), ("prev", -1)):
        jump = commands.add_parser(word, parents=[shared], help=f"jump to the {_WORDS[by]} world (playtesting)")
        jump.set_defaults(run=_jump, by=by)

    debug = commands.add_parser(
        "debug", parents=[shared],
        help="world N | teleport X Y | spawn KIND X Y [HP ALERT] | remove X Y | "
             'tiles X Y "##..#" | reveal | forget | hp N | give ITEM N | stat NAME N | skill NAME N | die',
    )
    # REMAINDER, so that a negative coordinate is not taken for an option.
    debug.add_argument("words", nargs=argparse.REMAINDER, metavar="...")
    debug.set_defaults(run=_debug)

    commands.add_parser("play", parents=[shared], help="play in a loop").set_defaults(run=_play)
    return parser


_WORDS = {1: "next", -1: "previous"}


def _new(args) -> int:
    if args.save.exists() and not args.force:
        raise FileExistsError(f"{args.save} already holds a run; add --force to replace it")
    game = Game(args.seed)
    if args.background:
        game.begin(args.background)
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
    view = observe(game)
    met = {c["id"] for c in _near(view)}
    for played, action in enumerate(plan):
        try:
            game.step(resolve(action, view))
        except IllegalAction as error:
            if played == 0:
                raise
            return told, f"Stopped after {played} of {len(plan)}: {error}."
        view = observe(game)
        told += [f"Turn {view['turn']}: {line}" for line in describe_all(view["events"])]
        surprise = _surprise(action, view, met)
        if surprise and played + 1 < len(plan):
            return told, f"Stopped after {played + 1} of {len(plan)}: {surprise}."
        met |= {c["id"] for c in _near(view)}
    return told, None


def _near(view: dict) -> list[dict]:
    """The creatures that matter for the next few steps. One sees much further than that."""
    return [c for c in view["creatures"] if max(abs(c["x"] - view["x"]), abs(c["y"] - view["y"])) <= 14]


def _surprise(action: tuple, view: dict, met: set[int]) -> str | None:
    """A reason to think again before playing on."""
    if not view["alive"]:
        return "you died"
    for event in view["events"]:
        if event["type"] == "death" and event.get("killer", "you") == "you":
            return f"the {event['kind']} #{event['id']} died"
        if event["type"] == "travel":
            return f"you are in another world, {event['name']}"
        if event["type"] == "harm":
            return f"the {event['material']} hurt you"
        if event["type"] == "gather" and event["at"] not in _still_there(view, event):
            return f"you have gathered the {event['name']}"
        if event["type"] == "gather" and event["left"]:
            return "your pack is full"
        if event["type"] == "eat" and event["damage"]:
            return f"the {event['name']} made you ill"
    for creature in _near(view):
        if creature["id"] not in met:
            return f"a {creature['kind']} #{creature['id']} came near"
    for event in view["events"]:
        if event["type"] == "notice":
            return f"the {event['kind']} #{event['id']} noticed you"
        # While fighting, being hit back is expected.
        if event["type"] == "attack" and event["target"] == PLAYER_ID and action[0] != "attack":
            return f"the {event['kind']} #{event['id']} attacked you"
    return None


def _still_there(view: dict, event: dict) -> list[tuple]:
    """The place gathered from, if there is more of the same: soil does not run out."""
    found = examine(view, *event["at"])["material"]
    return [event["at"]] if found and found["name"] == event["name"] else []


def _debug(args) -> int:
    game = load(args.save)
    game.debug(*(_number_or_word(word) for word in args.words))
    save(game, args.save)
    print(render(observe(game)))
    return 0


def _look(args) -> int:
    print(_look_from(load(args.save), args.words))
    return 0


def _look_from(game: Game, words: list[str]) -> str:
    """However far away the place is: the view is centred on it."""
    x, y = place(observe(game, 1, 1), words)
    return look(observe(game, 1, 1, (x, y)), x, y)


def _sheet(args) -> int:
    print(args.show(observe(load(args.save), 1, 1)))
    return 0


def _jump(args) -> int:
    game = load(args.save)
    game.debug("world", game.world.number + args.by)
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
    while True:
        try:
            line = input('Action (or "next", "prev" world, "look 20 14", "pack", "character", "quit"): ').strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line in ("quit", "q"):
            break
        try:
            if line.split()[:1] == ["look"]:
                print(_look_from(game, line.split()[1:]))
                continue
            if line in ("character", "pack"):
                print({"character": character_sheet, "pack": pack_list}[line](observe(game, 1, 1)))
                continue
            if line in ("next", "prev"):
                game.debug("world", game.world.number + (1 if line == "next" else -1))
                told, stop = None, None
            else:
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
