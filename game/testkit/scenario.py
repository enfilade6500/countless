"""Scenarios: a small, sealed situation drawn as text.

    game = build(\"\"\"
        #########
        #@..#..G#
        #......g#
        #########
    \"\"\", hp=8, legend={"G": {"kind": "goblin", "hp": 2, "alert": 6}})

`@` is the player, `#` or a blank is wall, `.` is floor, and the first letter of
a kind is a creature of that kind. Column and row of the drawing are x and y in
the world, so the first character is at (0, 0).

Everything is done with logged debug commands. So a scenario saves, loads and
replays like any other run, and can be opened in the viewer.
"""

import tomllib
from pathlib import Path
from textwrap import dedent

from game.core import Game
from game.core.rules import CHUNK, KINDS

LARGEST = CHUNK * 2 - 1  # with its border, this still lies in the chunks active at the start
GLYPHS = {kind[0]: {"kind": kind} for kind in sorted(KINDS)}

SETUP_KEYS = {"map", "hp", "legend", "reveal", "background"}
RUN_KEYS = {"bot", "seed", "games", "turns"}


class BadScenario(ValueError):
    """The scenario cannot be set up as described."""


def build(map: str, seed: int = 1, hp: int | None = None, legend: dict | None = None,
          reveal: bool = False, background: str | None = None) -> Game:
    """A game that holds what the map shows and nothing else.

    A wall is drawn around the map, and the creatures generated nearby are
    removed, so nothing wanders in. A map of up to 32 x 32 also stays inside one
    chunk: no other chunk is ever generated, frozen or thawed while it runs.

    `legend` gives further letters a creature: its kind, and if wanted its hp and
    alert. `reveal` lets the player know the whole map from the start. `background` is who the player was.
    """
    rows, (px, py), creatures = _read_map(map, {**GLYPHS, **(legend or {})})
    game = Game(seed)
    if background:
        game.begin(background)
    for creature in game._active_creatures():
        game.debug("remove", creature.x, creature.y)
    # The player moves first, because a wall cannot be drawn where it stands.
    game.debug("tiles", px, py, ".")
    if (px, py) != (game.player.x, game.player.y):
        game.debug("teleport", px, py)
    for y, row in enumerate(rows, -1):
        game.debug("tiles", -1, y, row)
    for spec, x, y in creatures:
        kind = spec["kind"]
        game.debug("spawn", kind, x, y, spec.get("hp", KINDS[kind]["hp"]), spec.get("alert", 0))
    if hp is not None:
        game.debug("hp", hp)
    # Otherwise the ground seen before the map was drawn would count as known.
    game.debug("reveal" if reveal else "forget")
    return game


def _read_map(map: str, legend: dict) -> tuple[list[str], tuple[int, int], list[tuple[dict, int, int]]]:
    """The rows of tiles with a border around them, the player's cell, and the creatures."""
    lines = [line.rstrip() for line in dedent(map).strip("\n").splitlines()]
    width = max((len(line) for line in lines), default=0)
    if not width or max(width, len(lines)) > LARGEST:
        raise BadScenario(f"a map must be from 1 x 1 to {LARGEST} x {LARGEST} cells")
    for glyph, spec in legend.items():
        if len(glyph) != 1 or glyph in "@#. ":
            raise BadScenario(f"{glyph!r} cannot stand for a creature")
        known = isinstance(spec, dict) and not spec.keys() - {"kind", "hp", "alert"}
        if not known or spec.get("kind") not in KINDS:
            raise BadScenario(f"legend {glyph!r} needs a kind ({', '.join(KINDS)}), and may add hp, alert")

    players, creatures = [], []
    rows = ["#" * (width + 2)]
    for y, line in enumerate(lines):
        row = ""
        for x, glyph in enumerate(line.ljust(width)):
            if glyph == "@":
                players.append((x, y))
            elif glyph in legend:
                creatures.append((legend[glyph], x, y))
            elif glyph not in "#. ":
                raise BadScenario(f"unknown character {glyph!r} at column {x}, row {y} of the map")
            row += "#" if glyph in "# " else "."
        rows.append(f"#{row}#")
    rows.append(rows[0])
    if len(players) != 1:
        raise BadScenario(f"a map needs exactly one @, not {len(players)}")
    return rows, players[0], creatures


def read_file(path: str | Path) -> tuple[dict, dict]:
    """A scenario file: the arguments for `build`, and how to run it (bot, seed, games, turns)."""
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError as error:  # not TOML, or not text
        raise BadScenario(f"{path} is not a TOML file: {error}") from error
    if unknown := sorted(data.keys() - SETUP_KEYS - RUN_KEYS):
        raise BadScenario(f"{path} has unknown settings: {', '.join(unknown)}")
    if not isinstance(data.get("map"), str):
        raise BadScenario(f"{path} has no map")
    for name in ("hp", "seed", "games", "turns"):
        if name in data and type(data[name]) is not int:
            raise BadScenario(f"{path}: {name} must be a whole number")
    return ({k: v for k, v in data.items() if k in SETUP_KEYS},
            {k: v for k, v in data.items() if k in RUN_KEYS})
