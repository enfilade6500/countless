"""What the player knows, and nothing more.

Bots, LLMs and anything else that plays should decide from this. The full state
on `Game` is for tests and tools.
"""

import numpy as np

from .game import Game
from .generate import place_name
from .state import PLAYER_ID


def observe(game: Game, width: int | None = None, height: int | None = None) -> dict:
    """The player's view as plain data. The map is `width` x `height`, centred on the player.

    Unless told otherwise it is large enough for all that is in sight.

    Its `rows` are glyphs to read. Its `tiles` say more: a letter for each
    material, a capital if the cell is in sight and a small one if remembered.
    `materials` explains the letters that occur. What a material does is told
    only once the player has stood on it.
    """
    p = game.player
    nature = game.nature
    reach = 2 * nature.sight - 1
    width, height = width or max(33, reach), height or max(17, reach)
    left, top = p.x - width // 2, p.y - height // 2
    rows, tiles, codes = _map(game, left, top, width, height)
    creatures = [
        describe_creature(game, c) for c in game._active_creatures() if game.sees(c.x, c.y)
    ]
    creatures.sort(key=lambda c: (max(abs(c["x"] - p.x), abs(c["y"] - p.y)), c["id"]))
    return {
        "turn": game.turn,
        "alive": p.alive,
        "x": p.x, "y": p.y, "hp": p.hp, "max_hp": p.max_hp,
        "world": {"number": game.world.number, "name": nature.name},
        "place": place_name(game.seed, nature.number, p.x, p.y),
        "map": {"left": left, "top": top, "rows": rows, "tiles": tiles},
        "materials": {chr(65 + code): describe_material(game, code) for code in codes},
        "creatures": creatures,
        "events": [_witnessed(game, e) for e in game.last_events if e["seen"]],
        "legal_actions": game.legal_actions(),
    }


def describe_creature(game: Game, c) -> dict:
    species = game.nature.species[c.kind]
    mood = "unaware" if not c.alert else "fleeing" if species.temper == "timid" else "hunting"
    return {
        "id": c.id, "kind": c.kind, "x": c.x, "y": c.y, "hp": c.hp, "max_hp": species.hp,
        "alert": c.alert > 0, "mood": mood,
        "glyph": species.glyph, "colour": species.colour, "look": species.look,
    }


def describe_material(game: Game, code: int) -> dict:
    """Its looks, whether one can walk on it, and what it does if the player has found out."""
    m = game.nature.materials[code]
    effect = None
    if game.world.learned >> code & 1:
        effect = (f"harms ({m.element})" if m.harm else "mends" if m.mend else "slows" if m.slow else "")
        if m.harm and m.slow:
            effect += ", slows"
    return {
        "name": m.name, "glyph": m.glyph, "colour": m.colour, "accent": m.accent, "form": m.form,
        "walk": m.walk, "see": m.see, "look": m.look, "effect": effect,
    }


def examine(view: dict, x: int, y: int) -> dict:
    """What the player can tell about one cell from where they stand. It takes no turn.

    `view` comes from `observe`, so this can tell nothing that the player does not know.
    """
    column, row = x - view["map"]["left"], y - view["map"]["top"]
    tiles = view["map"]["tiles"]
    letter = tiles[row][column] if 0 <= row < len(tiles) and 0 <= column < len(tiles[0]) else " "
    return {
        "x": x, "y": y,
        "known": "unknown" if letter == " " else "in sight" if letter.isupper() else "remembered",
        "material": None if letter == " " else view["materials"][letter.upper()],
        "creature": next((c for c in view["creatures"] if (c["x"], c["y"]) == (x, y)), None),
        "you": (x, y) == (view["x"], view["y"]),
    }


def _map(game: Game, left: int, top: int, width: int, height: int) -> tuple[list[str], list[str], list[int]]:
    """Glyphs, material letters, and the codes that occur. On whole arrays, because bots ask every turn."""
    cells = game.window("tiles", left, top, width, height)
    # What is in sight is a square around the player; mark the part inside the window.
    visible = game.in_sight()
    side = len(visible)
    dx, dy = game.player.x - side // 2 - left, game.player.y - side // 2 - top
    x, y = max(dx, 0), max(dy, 0)
    cells[y : dy + side, x : dx + side] += visible[y - dy : height - dy, x - dx : width - dx] * _LIT
    cells[game.window("seen", left, top, width, height) == 0] = _DARK
    found = np.flatnonzero(np.bincount(cells.ravel())).tolist()
    raw = cells.tobytes()

    def rows(table: bytes) -> list[str]:
        text = raw.translate(table).decode("ascii")
        return [text[i : i + width] for i in range(0, width * height, width)]

    codes = sorted({cell % _LIT for cell in found if cell != _DARK})
    glyphs = game.nature.glyphs
    # Ground is drawn as a dot in sight, and as a comma from memory.
    return rows((glyphs.replace(b".", b",") + glyphs + b" ").ljust(256)), rows(_LETTERS), codes


# A cell is drawn from its tile code, plus this if it is in sight, or as this if it is not known.
_LIT, _DARK = 32, 64
_LETTERS = (bytes(range(97, 129)) + bytes(range(65, 97)) + b" ").ljust(256)


def _witnessed(game: Game, event: dict) -> dict:
    """The event without details the player could not see."""
    event = {k: v for k, v in event.items() if k != "seen"}
    if event["type"] == "move" and event["id"] != PLAYER_ID:
        for end in ("start", "end"):
            if not game.sees(*event[end]):
                event[end] = None
    return event
