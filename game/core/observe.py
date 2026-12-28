"""What the player knows, and nothing more.

Bots, LLMs and anything else that plays should decide from this. The full state
on `Game` is for tests and tools.
"""

from .game import Game
from .rules import KINDS
from .state import PLAYER_ID, WALL

UNKNOWN, KNOWN_WALL, REMEMBERED_FLOOR, VISIBLE_FLOOR = " ", "#", ",", "."


def observe(game: Game, width: int = 33, height: int = 17) -> dict:
    """The player's view as plain data. The map is `width` x `height`, centred on the player."""
    p = game.player
    left, top = p.x - width // 2, p.y - height // 2
    tiles = game.window("tiles", left, top, width, height)
    seen = game.window("seen", left, top, width, height)
    rows = []
    for row in range(height):
        line = []
        for column in range(width):
            if not seen[row, column]:
                line.append(UNKNOWN)
            elif tiles[row, column] == WALL:
                line.append(KNOWN_WALL)
            elif game.sees(left + column, top + row):
                line.append(VISIBLE_FLOOR)
            else:
                line.append(REMEMBERED_FLOOR)
        rows.append("".join(line))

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


def _witnessed(game: Game, event: dict) -> dict:
    """The event without details the player could not see."""
    event = {k: v for k, v in event.items() if k != "seen"}
    if event["type"] == "move" and event["id"] != PLAYER_ID:
        for end in ("start", "end"):
            if not game.sees(*event[end]):
                event[end] = None
    return event
