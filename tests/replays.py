"""Regression replays: recorded runs whose fingerprints must not change by accident.

python -m tests.replays check
python -m tests.replays accept --reason "goblins now hit harder"

`accept` plays every recording again from scratch with the current rules and
stores the result. Use it only when a rule change was meant to alter play, and
say which one. The reason is kept in the file, so it shows up in review.
"""

import argparse
import json
import sys
from pathlib import Path

from game.core import Game, observe
from game.core.replay import checkpoints
from game.testkit.bots import BOTS

FOLDER = Path(__file__).parent / "replays"

# What each recording covers. `debug` commands are issued before the given turn.
RECIPES = {
    "walker": {"seed": 11, "bot": "walker", "turns": 1000, "debug": {}},
    "random": {"seed": 23, "bot": "random", "turns": 1000, "debug": {}},
    "debug_commands": {
        "seed": 42, "bot": "walker", "turns": 300,
        "debug": {
            50: [["hp", 20], ["teleport", -200, 340]],
            100: [["teleport", 16, 16], ["spawn", "goblin", 17, 17]],
            200: [["hp", 5]],
        },
    },
    # Seven worlds by portal, with deaths and wakings, water to wade, thorns, and herbs that mend.
    "portals": {"seed": 7, "bot": "explorer", "turns": 1500, "debug": {}},
    # Out and back between worlds of every climate, fighting on the way.
    "many_worlds": {
        "seed": 7, "bot": "walker", "turns": 900,
        "debug": {
            **{turn: [["world", n]] for turn, n in ((100, 1), (200, 10), (300, 13), (400, 15), (500, 1), (600, 0),
                                                     (700, 19), (800, 13))},
            50: [["world", 12]],
        },
    },
    # A character that begins as somebody, and gathers, carries, eats, studies and grows. Weak eyes and arms
    # grow soonest, so that gathering changes what it sees and carries on the way.
    "living": {
        "seed": 5, "bot": "forager", "turns": 900, "background": "herbalist",
        "debug": {
            2: [["world", 5], ["stat", "strength", 1], ["stat", "perception", 2], ["skill", "athletics", 3]],
            400: [["give", "0:0", 14], ["give", "5:3", 2]],
            600: [["world", 8], ["hp", 6]],
        },
    },
    # Every verb there is, in no sensible order.
    "every_verb": {"seed": 31, "bot": "random", "turns": 800, "background": "quarrier", "debug": {
        1: [["world", 2]], 400: [["world", 21], ["give", "2:4", 30]],
    }},
}


def record(recipe: dict) -> dict:
    """Play a recipe with the current rules."""
    game = Game(recipe["seed"])
    if "background" in recipe:
        game.begin(recipe["background"])
    bot = BOTS[recipe["bot"]](recipe["seed"])
    for turn in range(recipe["turns"]):
        if game.player.alive:
            for command in recipe["debug"].get(turn, []):
                game.debug(*command)
        game.step(bot(observe(game)))
    return {
        "seed": recipe["seed"],
        "checkpoints": [list(c) for c in checkpoints(recipe["seed"], game.log)],
        "log": game.log,
    }


def first_difference(stored: dict) -> str | None:
    """Play a stored log and say where it first departs from the recording, or None."""
    expected = [tuple(c) for c in stored["checkpoints"]]
    last_good = 0
    try:
        for want, got in zip(expected, checkpoints(stored["seed"], stored["log"]), strict=True):
            if want != got:
                return f"differs between log entries {last_good} and {want[0]}"
            last_good = want[0]
    except ValueError as error:  # includes IllegalAction
        return f"cannot be played past log entry {last_good}: {error}"
    return None


def read(name: str) -> dict:
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.replays", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("accept").add_argument("--reason", required=True)
    args = parser.parse_args()

    if args.command == "accept" and not args.reason.strip():
        parser.error("say which rule change this accepts")
    return _check() if args.command == "check" else _accept(args.reason.strip())


def _check() -> int:
    problems = {name: first_difference(read(name)) for name in RECIPES}
    for name, problem in problems.items():
        print(f"{name}: {problem or 'ok'}")
    return 1 if any(problems.values()) else 0


def _accept(reason: str) -> int:
    # Record everything before writing anything, so a failure leaves the files alone.
    recordings = {name: record(recipe) for name, recipe in RECIPES.items()}
    for name, fresh in recordings.items():
        path = FOLDER / f"{name}.json"
        stored = read(name) if path.exists() else {}
        if {k: stored.get(k) for k in fresh} == json.loads(json.dumps(fresh)):
            print(f"{name}: unchanged")
            continue
        data = {"accepted": [*stored.get("accepted", []), reason], **fresh}
        lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in data.items())
        path.write_text("{\n" + lines + "\n}\n", encoding="utf-8")
        print(f"{name}: recorded again")
    return 0


if __name__ == "__main__":
    sys.exit(main())
