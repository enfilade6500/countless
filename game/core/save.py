"""Save, load and copy a run. A save is one JSON file."""

import json
import os
from base64 import b64decode, b64encode
from pathlib import Path

from .character import Character
from .game import Game
from .rng import Rng
from .state import Chunk, Creature, Player, World, cell_index

FORMAT = 4  # raise this when the layout below, or the fingerprint, changes


class BadSave(ValueError):
    """The file is not a save this version can read."""


class OldSave(BadSave):
    """A sound save, but from before the format changed."""


def to_dict(game: Game) -> dict:
    p = game.player
    return {
        "format": FORMAT,
        "fingerprint": game.fingerprint(),
        "seed": game.seed,
        "turn": game.turn,
        "rng": game.rng.state,
        "next_id": game.next_id,
        "player": [p.x, p.y, p.hp, p.max_hp],
        "character": game.character.as_list(),
        "last_events": [dict(event) for event in game.last_events],
        "world": game.world.number,
        "worlds": [_world_to_dict(world) for _, world in sorted(game.worlds.items())],
        "log": list(game.log),
    }


def _world_to_dict(world: World) -> dict:
    return {
        "number": world.number,
        "came_from": world.came_from,
        "left_at": world.left_at,
        "chunks": [
            {
                "at": list(key),
                "tiles": b64encode(chunk.tiles).decode(),
                "seen": b64encode(chunk.seen).decode(),
                "frozen_at": chunk.frozen_at,
                "creatures": [c.as_list() for c in chunk.creatures_by_id()],
                "piles": chunk.piles_in_order(),
            }
            for key, chunk in sorted(world.chunks.items())
        ],
    }


def from_dict(data: dict) -> Game:
    found = data.get("format") if isinstance(data, dict) else None
    if found != FORMAT:
        if type(found) is int and found < FORMAT:
            raise OldSave("this run was saved by an older version of the game, which this one cannot continue")
        raise BadSave(f"this version reads save format {FORMAT}, not {found!r}")
    try:
        game = _build(data)
        same = game.fingerprint() == data["fingerprint"]
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise BadSave(f"the save is damaged: {error!r}") from error
    if not same:
        raise BadSave("the save is damaged: its contents do not match its fingerprint")
    return game


def _build(data: dict) -> Game:
    game = Game.__new__(Game)
    game.seed = data["seed"]
    game.turn = data["turn"]
    game.rng = Rng(data["rng"])
    game.next_id = data["next_id"]
    game.player = Player(*data["player"])
    game.character = Character.from_list(data["character"])
    # JSON turns tuples into lists, so turn them back.
    game.last_events = [
        {k: tuple(v) if isinstance(v, list) else v for k, v in event.items()}
        for event in data["last_events"]
    ]
    game.log = [None if a is None else tuple(a) for a in data["log"]]
    game.worlds = {item["number"]: _build_world(item) for item in data["worlds"]}
    game._stand_in(game.worlds[data["world"]])
    game._reset_caches()
    game._update_active(game.turn + 1)
    game._look()
    return game


def _build_world(data: dict) -> World:
    world = World(data["number"])
    world.came_from = data["came_from"] and tuple(data["came_from"])
    world.left_at = data["left_at"] and tuple(data["left_at"])
    for item in data["chunks"]:
        key = tuple(item["at"])
        chunk = Chunk(*key, b64decode(item["tiles"]), b64decode(item["seen"]), world.number)
        chunk.frozen_at = item["frozen_at"]
        chunk.piles = {i: dict(pile) for i, pile in item["piles"]}
        for values in item["creatures"]:
            creature = Creature(*values)
            chunk.creatures[cell_index(creature.x, creature.y)] = creature
        world.chunks[key] = chunk
    return world


def copy(game: Game) -> Game:
    """An independent copy, for branching a run."""
    return from_dict(to_dict(game))


def save(game: Game, path: str | Path) -> None:
    """Write the whole file beside the old one, then swap, so a crash never leaves half a save."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(to_dict(game), separators=(",", ":")), encoding="utf-8")
    os.replace(temporary, path)


def load(path: str | Path) -> Game:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError as error:  # not JSON, or not even text
        raise BadSave(f"{path} is not a save file") from error
    return from_dict(data)
