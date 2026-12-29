"""What the player can do with things: gather, carry, eat and study them.

`check` refuses what is not possible, before anything changes. `perform` does
it. Both are called by `Game.step` alone.
"""

from functools import lru_cache

from .character import STUDIED_OUT, TELLS_EFFECT, familiarity
from .generate import bare_ground
from .kinds import EDIBLE, Material, craft_of, field_of, key, toughness
from .rules import CHUNK
from .state import DIRECTIONS, cell_index
from .worlds import nature

VERBS = ("gather", "take", "drop", "eat", "study")
HERE = "here"


class CannotDo(ValueError):
    """Said in words, for `Game.step` to pass on."""


# ---- items -------------------------------------------------------------------


def item_of(number: int, code: int) -> str:
    """An item is a piece of a material of some world."""
    return f"{number}:{code}"


def material_of(game, item: str) -> tuple[Material, int]:
    """What an item is made of, and the world it comes from."""
    return _material_of(game.seed, item)


@lru_cache(maxsize=1024)
def _material_of(seed: int, item: str) -> tuple[Material, int]:
    number, code = item.split(":")
    return nature(seed, int(number)).materials[int(code)], int(number)


def is_item(game, item) -> bool:
    if not isinstance(item, str):
        return False
    number, colon, code = item.partition(":")
    if not colon or not number.removeprefix("-").isdecimal() or not code.isdecimal():
        return False
    materials = nature(game.seed, int(number)).materials
    # Written in one way only, so that equal things always stack.
    return item == item_of(int(number), int(code)) and int(code) < len(materials) and \
        craft_of(materials[int(code)].form) is not None


def load(game) -> int:
    return sum(material_of(game, item)[0].heavy * count for item, count in game.character.pack.items())


def pile_here(game) -> dict[str, int]:
    chunk = game.chunks[game.player.x // CHUNK, game.player.y // CHUNK]
    return chunk.piles.get(cell_index(game.player.x, game.player.y), {})


def reach_of_study(game) -> int:
    return 2 * game.character.stats["perception"]


# ---- what is possible --------------------------------------------------------


def _target(game, name: str) -> tuple[int, int]:
    dx, dy = (0, 0) if name == HERE else DIRECTIONS[name]
    return game.player.x + dx, game.player.y + dy


def check(game, action: tuple) -> None:
    match action:
        case ("gather", str(name)) if name == HERE or name in DIRECTIONS:
            x, y = _target(game, name)
            material = game.nature.materials[game.tile(x, y)]
            if game.creature_at(x, y):
                raise CannotDo(f"a {game.creature_at(x, y).kind} is in the way")
            if craft_of(material.form) is None:
                raise CannotDo(f"{material.name} cannot be gathered")
        case ("take",):
            pile = pile_here(game)
            if not pile:
                raise CannotDo("nothing lies here to take")
            if not any(_fits(game, item) for item in pile):
                raise CannotDo("you cannot carry any more")
        case ("drop", str(item), int(count)):
            if not 0 < count <= game.character.pack.get(item, 0):
                raise CannotDo("you do not have that many")
        case ("eat", str(item)):
            if item not in game.character.pack:
                raise CannotDo("you do not have that")
            material, _ = material_of(game, item)
            if material.form not in EDIBLE:
                raise CannotDo(f"{material.name} cannot be eaten")
        case ("study", int(x), int(y)):
            refusal = _cannot_study(game, x, y)
            if refusal:
                raise CannotDo(refusal)
        case _:
            raise CannotDo(f"not an action: {action!r}")


def _fits(game, item: str) -> int:
    """How many more of it can be carried at all."""
    return max(0, 2 * game.character.capacity() - load(game)) // material_of(game, item)[0].heavy


def _subject(game, x: int, y: int) -> tuple[str, str, str]:
    """What there is to study at a cell: its name, the name its knowledge is kept under, and its field."""
    creature = game.creature_at(x, y)
    if creature:
        return creature.kind, key(game.nature.species[creature.kind], game.world.number), "beast lore"
    code = game.tile(x, y)
    material = game.nature.materials[code]
    return material.name, game.nature.keys[code], field_of(material.form)


def _cannot_study(game, x: int, y: int) -> str | None:
    """Why not, if so."""
    if not game.sees(x, y):
        return "you cannot see that place"
    if max(abs(x - game.player.x), abs(y - game.player.y)) > reach_of_study(game):
        return f"that is too far away to study; go within {reach_of_study(game)} steps"
    name, thing, field = _subject(game, x, y)
    if field is None:
        return f"there is nothing to learn from {name}"
    if game.character.met.get(thing, 0) >= STUDIED_OUT:
        return f"watching {name} teaches you nothing more"
    return None


def possible(game) -> list[tuple]:
    """What `check` would let through now. Of what could be studied, only creatures and what is beside the player."""
    found, character = [], game.character
    for name in (HERE, *DIRECTIONS):
        x, y = _target(game, name)
        if craft_of(game.nature.materials[game.tile(x, y)].form) and not game.creature_at(x, y):
            found.append(("gather", name))
        if not _cannot_study(game, x, y):
            found.append(("study", x, y))
    reach, px, py = reach_of_study(game), game.player.x, game.player.y
    for c in game.creatures_within(reach):
        if max(abs(c.x - px), abs(c.y - py)) > 1 and not _cannot_study(game, c.x, c.y):
            found.append(("study", c.x, c.y))
    if any(_fits(game, item) for item in pile_here(game)):
        found.append(("take",))
    for item, count in sorted(character.pack.items()):
        found.append(("drop", item, count))
        if material_of(game, item)[0].form in EDIBLE:
            found.append(("eat", item))
    return found


# ---- doing it ----------------------------------------------------------------


def perform(game, action: tuple) -> None:
    match action:
        case ("gather", name):
            _gather(game, *_target(game, name))
        case ("take",):
            pile = pile_here(game)
            for item in sorted(pile):
                count = min(pile[item], _fits(game, item))
                if count:
                    _change_pile(game, item, -count)
                    _add(game.character.pack, item, count)
                    game.tell("take", item=item, name=material_of(game, item)[0].name, count=count)
        case ("drop", item, count):
            _add(game.character.pack, item, -count)
            _change_pile(game, item, count)
            game.tell("drop", item=item, name=material_of(game, item)[0].name, count=count)
        case ("eat", item):
            _eat(game, item)
        case ("study", x, y):
            name, thing, field = _subject(game, x, y)
            meet(game, thing, field, 4, 4)
            game.tell("study", name=name, at=(x, y), now=familiarity(game.character.understanding(thing, field)))


def meet(game, thing: str, field: str, experience: int, practice: int = 0) -> None:
    """Gain experience with one thing, and in its field for as long as the thing has something new to teach."""
    met = game.character.met
    before = met.get(thing, 0)
    met[thing] = before + experience
    if practice and before < STUDIED_OUT:
        game.practise(field, practice)


def _gather(game, x: int, y: int) -> None:
    character, here = game.character, (game.world.number, x, y)
    code = game.tile(x, y)
    material = game.nature.materials[code]
    craft, needed = craft_of(material.form), toughness(material)
    done = character.work[3] if character.work and character.work[:3] == here else 0
    done += max(1, 3 + character.level(craft) + character.stats["strength"] - 5)
    if needed > 1:
        game.practise(craft, 1)
    if done < needed:
        character.work = (*here, done)
        game.tell("work", name=material.name, at=(x, y), done=done, needed=needed)
        return
    if needed > 1:  # what is picked in passing does not end a longer job
        character.work = None
    skill = character.level(craft)
    count = {"woodcutting": 3, "quarrying": 2, "foraging": 1}[craft] + skill // 3
    if material.form in ("ground", "rough"):
        count = 1  # a scoop; there is always more
    else:
        game.change_tile(x, y, bare_ground(game.seed, game.world.number, x, y))
        game.practise(craft, 2 + material.hard)
    field = field_of(material.form)
    meet(game, game.nature.keys[code], field, 1, 0 if material.form in ("ground", "rough") else 1)
    item = item_of(game.world.number, code)
    room = max(0, character.capacity() - load(game)) // material.heavy
    kept = min(count, room)
    if kept:
        _add(character.pack, item, kept)
    if count > kept:
        _change_pile(game, item, count - kept)
    game.tell("gather", item=item, name=material.name, at=(x, y), count=count, left=count - kept)


def _eat(game, item: str) -> None:
    material, number = material_of(game, item)
    player, thing = game.player, key(material, number)
    _add(game.character.pack, item, -1)
    game.character.felt[thing] = 1
    meet(game, thing, field_of(material.form), 6, 3)
    harm = 3 * material.harm if material.element != "thorns" else 0
    # It does its good slowly, and more of it at once is no better. So it is no help in the middle of a fight.
    healing = 0 if harm else material.food + 5 * material.mend
    game.character.mending = max(game.character.mending, healing)
    player.hp = max(0, player.hp - harm)
    game.tell("eat", item=item, name=material.name, healing=healing, damage=harm)
    if not player.alive:
        game.tell("death", id=0, at=(player.x, player.y), killer=material.name)


def _add(store: dict[str, int], item: str, count: int) -> None:
    store[item] = store.get(item, 0) + count
    if not store[item]:
        del store[item]


def _change_pile(game, item: str, count: int) -> None:
    key_, i = (game.player.x // CHUNK, game.player.y // CHUNK), cell_index(game.player.x, game.player.y)
    piles = game.chunks[key_].piles
    _add(piles.setdefault(i, {}), item, count)
    if not piles[i]:
        del piles[i]
    game.mark(key_)


# ---- what the player can tell --------------------------------------------------


def knows_effect(game, material: Material, thing: str) -> bool:
    if thing in game.character.felt:
        return True
    field = field_of(material.form)
    return field is not None and game.character.understanding(thing, field) >= TELLS_EFFECT


