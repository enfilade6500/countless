"""What the player knows, and nothing more.

Bots, LLMs and anything else that plays should decide from this. The full state
on `Game` is for tests and tools.
"""

import numpy as np

from .game import Game
from .rules import KINDS, SIGHT
from .state import PLAYER_ID, WALL

UNKNOWN, KNOWN_WALL, REMEMBERED_FLOOR, VISIBLE_FLOOR = " ", "#", ",", "."


def observe(game: Game, width: int = 33, height: int = 17) -> dict:
    """The player's view as plain data. The map is `width` x `height`, centred on the player."""
    p = game.player
    left, top = p.x - width // 2, p.y - height // 2
    rows = _map_rows(game, left, top, width, height)
    creatures = [
        {
            "id": c.id, "kind": c.kind, "x": c.x, "y": c.y,
            "hp": c.hp, "max_hp": KINDS[c.kind]["hp"], "alert": c.alert > 0,
        }
        for c in game._active_creatures()
        if game.sees(c.x, c.y)
    ]
    creatures.sort(key=lambda c: (max(abs(c["x"] - p.x), abs(c["y"] - p.y)), c["id"]))
    return {
        "turn": game.turn,
        "alive": p.alive,
        "x": p.x, "y": p.y, "hp": p.hp, "max_hp": p.max_hp,
        "map": {"left": left, "top": top, "rows": rows},
        "creatures": creatures,
        "events": [_witnessed(game, e) for e in game.last_events if e["seen"]],
        "legal_actions": game.legal_actions(),
    }


def _map_rows(game: Game, left: int, top: int, width: int, height: int) -> list[str]:
    """The known map as text. Done on whole arrays, because every bot asks for it every turn."""
    glyphs = np.full((height, width), ord(REMEMBERED_FLOOR), np.uint8)
    # What is in sight is a square around the player; copy the part inside the window.
    side = 2 * SIGHT + 1
    visible = np.frombuffer(game._visible, np.uint8).reshape(side, side)
    dx, dy = game.player.x - SIGHT - left, game.player.y - SIGHT - top
    x, y = max(dx, 0), max(dy, 0)
    in_sight = visible[y - dy : height - dy, x - dx : width - dx] != 0
    glyphs[y : dy + side, x : dx + side][in_sight] = ord(VISIBLE_FLOOR)
    glyphs[game.window("tiles", left, top, width, height) == WALL] = ord(KNOWN_WALL)
    glyphs[game.window("seen", left, top, width, height) == 0] = ord(UNKNOWN)
    text = glyphs.tobytes().decode("ascii")
    return [text[i : i + width] for i in range(0, width * height, width)]


def _witnessed(game: Game, event: dict) -> dict:
    """The event without details the player could not see."""
    event = {k: v for k, v in event.items() if k != "seen"}
    if event["type"] == "move" and event["id"] != PLAYER_ID:
        for end in ("start", "end"):
            if not game.sees(*event[end]):
                event[end] = None
    return event
