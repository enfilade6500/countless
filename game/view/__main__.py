"""The viewer's command line.

python -m game.view                          carry on with the run in saves/run.json, or start one
python -m game.view play --seed 7            start a run with this seed
python -m game.view replay saves/run.json    play a save, or a file from tests/replays, back
"""

import argparse
import os
import sys
from pathlib import Path

from game.core import BACKGROUNDS


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = _parser().parse_args(argv or ["play"])
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    try:
        import pygame
    except ModuleNotFoundError:
        print('The viewer needs pygame-ce. Install it with: pip install -e ".[view]"', file=sys.stderr)
        return 1
    try:
        return args.run(args)
    except (OSError, ValueError, pygame.error) as error:  # BadSave and BadRecording are ValueErrors
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m game.view", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    play = commands.add_parser("play", help="play with the keyboard")
    play.add_argument("--save", type=Path, default=Path("saves/run.json"),
                      help="the run's file, shared with python -m game")
    play.add_argument("--seed", type=int, help="start a new run with this seed")
    play.add_argument("--force", action="store_true", help="with --seed: replace the run already in the file")
    play.add_argument("--background", choices=list(BACKGROUNDS),
                      help="who you were before the first turn of a new run; asked in the window if not given")
    play.set_defaults(run=_play)

    replay = commands.add_parser("replay", help="play a recorded run back")
    replay.add_argument("file", type=Path, help="a save, or a recording from tests/replays")
    replay.set_defaults(run=_replay)
    return parser


def _play(args) -> int:
    from .session import Session, is_old, new_seed, set_aside
    from .window import PlayScreen, run

    seed, note = args.seed, None
    if args.background and seed is None and args.save.exists() and not is_old(args.save):
        raise ValueError(f"{args.save} already holds a run, so it is too late for a background; add --seed and --force")
    kept = set_aside(args.save)
    if kept:
        note = f"The run in {args.save} is from an earlier version and cannot go on. It is kept as {kept.name}."
        print(note)
    if seed is not None and args.save.exists() and not args.force:
        raise FileExistsError(
            f"{args.save} already holds a run; add --force to replace it, or --save to use another file"
        )
    if seed is None and not args.save.exists():
        seed = new_seed()
        why = "" if kept else f"No run at {args.save}. "
        print(f"{why}A new one starts there with seed {seed}.")
    session = Session(args.save) if seed is None else Session.start(seed, args.save)
    if note:
        session.note(note)
    if args.background:
        session.begin(args.background)
    run(PlayScreen(session, ask=not session.game.log))
    print(f"Turn {session.game.turn} is saved in {session.path}")
    return 0


def _replay(args) -> int:
    from .playback import Playback, read
    from .window import ReplayScreen, run

    run(ReplayScreen(Playback(*read(args.file)), args.file.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
