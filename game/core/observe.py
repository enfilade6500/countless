"""What the player knows, and nothing more.

Bots, LLMs and anything else that plays should decide from this. The full state
on `Game` is for tests and tools.
"""

from functools import lru_cache

import numpy as np

from . import doing
from .character import SKILLS, TELLS_ALL, TELLS_EFFECT, TELLS_MAKE, familiarity
from .fauna import TEMPERS
from .game import Game
from .generate import place_name
from .kinds import EDIBLE, craft_of, field_of, key, toughness
from .rules import CHUNK
from .state import PLAYER_ID

WIDEST = 61, 41  # the map, unless the caller asks for more


def observe(game: Game, width: int | None = None, height: int | None = None,
            at: tuple[int, int] | None = None) -> dict:
    """The player's view as plain data. The map is `width` x `height`, centred on the player.

    With `at` it is centred there instead, however far away that is; it still
    shows only what the player sees or remembers.

    Its `rows` are glyphs to read. Its `tiles` say more: a letter for each
    material, a capital if the cell is in sight and a small one if remembered.
    `materials` explains the letters that occur. What a material does is told
    once the player has felt it or understands such things well enough.
    """
    p = game.player
    nature = game.nature
    reach = 2 * game.sight - 1
    width = width or min(WIDEST[0], max(33, reach))
    height = height or min(WIDEST[1], max(17, reach))
    x, y = at or (p.x, p.y)
    left, top = x - width // 2, y - height // 2
    rows, tiles, codes = _map(game, left, top, width, height)
    creatures = [describe_creature(game, c) for c in game.creatures_within(game.sight)]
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
        "sight": game.sight,
        "character": describe_character(game),
        "pack": [describe_item(game, item, count) for item, count in sorted(game.character.pack.items())],
        "piles": _piles(game),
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
        "facts": _creature_facts(game, species),
        "known": _familiar(game, key(species, game.world.number), "beast lore"),
    }


def _creature_facts(game: Game, species) -> list[str]:
    knows = game.character.understanding(key(species, game.world.number), "beast lore")
    facts = []
    if knows >= TELLS_MAKE:
        facts.append(TEMPERS[species.temper])
    if knows >= TELLS_EFFECT:
        facts.append(f"hits for up to {species.damage[1]}" + (" from a distance" if species.reach > 1 else ""))
        if species.scent:
            facts.append("hunts by scent")
        if species.drains:
            facts.append("heals by what it takes")
    if knows >= TELLS_ALL:
        if species.immune:
            facts.append("not hurt by " + ", ".join(sorted(species.immune)))
        facts += [f"preys on the {name}" for name in sorted(species.prey)]
    return facts


def _familiar(game: Game, thing: str, field: str) -> str:
    return familiarity(game.character.understanding(thing, field))


def describe_character(game: Game) -> dict:
    c = game.character
    return {
        "background": c.background,
        "stats": dict(c.stats),
        "skills": {name: c.level(name) for name in SKILLS if c.practice.get(name)},
        "load": doing.load(game), "capacity": c.capacity(),
        "study_reach": doing.reach_of_study(game),
        "work": _work(game),
    }


def _work(game: Game) -> dict | None:
    """The job begun and not finished, if it is in this world."""
    if not game.character.work or game.character.work[0] != game.world.number:
        return None
    _, x, y, done = game.character.work
    return {"x": x, "y": y, "done": done, "needed": toughness(game.nature.materials[game.tile(x, y)])}


def describe_item(game: Game, item: str, count: int) -> dict:
    material, number = doing.material_of(game, item)
    return {
        "item": item, "count": count, "weight": material.heavy * count, "world": number,
        "edible": material.form in EDIBLE, **_material(game, material, key(material, number)),
    }


def _piles(game: Game) -> list[dict]:
    """What lies about in sight."""
    found = []
    for chunk in game._active.values():
        for i, pile in chunk.piles.items():
            x, y = chunk.cx * CHUNK + i % CHUNK, chunk.cy * CHUNK + i // CHUNK
            if game.sees(x, y):
                found.append({"x": x, "y": y, "items": [
                    {"item": item, "name": m.name, "count": count, "form": m.form, "colour": m.colour,
                     "accent": m.accent}
                    for item, count in sorted(pile.items()) for m in [doing.material_of(game, item)[0]]
                ]})
    return sorted(found, key=lambda pile: (pile["y"], pile["x"]))


def describe_material(game: Game, code: int) -> dict:
    """Its looks, and whatever else the player can tell about it."""
    return _material(game, game.nature.materials[code], game.nature.keys[code])


def _material(game: Game, m, thing: str) -> dict:
    field = field_of(m.form)
    knows = game.character.understanding(thing, field) if field else 0
    found = _told(m, knows, doing.knows_effect(game, m, thing))
    return {**found, "facts": [*found["facts"]]}


@lru_cache(maxsize=4096)
def _told(m, knows: int, effect: bool) -> dict:
    """The description at that understanding. The same few are asked for again and again."""
    field = field_of(m.form)
    return {
        "name": m.name, "glyph": m.glyph, "colour": m.colour, "accent": m.accent, "form": m.form,
        "walk": m.walk, "see": m.see, "look": m.look,
        "effect": _effect(m) if effect else None,
        "facts": _facts(m) if knows >= TELLS_MAKE else [],
        "known": familiarity(knows) if field else "",
        "field": field, "craft": craft_of(m.form),
    }


def _effect(m) -> str:
    """What it does to whoever stands on it or eats it. Empty if nothing."""
    effect = f"harms ({m.element})" if m.harm else "mends" if m.mend else "slows" if m.slow else ""
    return effect + ", slows" if m.harm and m.slow else effect


def _facts(m) -> list[str]:
    """What it is good for. Only for what can be gathered."""
    if craft_of(m.form) is None:
        return []
    facts = []
    if craft_of(m.form) != "foraging":
        facts.append(("very soft", "soft", "firm", "hard", "very hard")[min(4, max(0, m.hard - 1) // 2)])
    facts.append(f"{m.heavy / 10:g} kg a piece")
    if m.keen >= 4:
        facts.append("takes an edge" if m.keen < 7 else "takes a very fine edge")
    if m.burns >= 4:
        facts.append("burns" if m.burns < 7 else "burns well")
    if m.food and m.form in EDIBLE:
        facts.append("good to eat" if m.food > 1 else "can be eaten")
    return facts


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
        "pile": next((p["items"] for p in view["piles"] if (p["x"], p["y"]) == (x, y)), []),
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
    x, y, right, bottom = max(dx, 0), max(dy, 0), min(dx + side, width), min(dy + side, height)
    if x < right and y < bottom:  # a window centred elsewhere may show nothing that is in sight
        cells[y:bottom, x:right] += visible[y - dy : bottom - dy, x - dx : right - dx] * _LIT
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
