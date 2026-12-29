"""The consistency checker: is this a state the rules could have produced?

`check` looks at one state. `Checker` follows a game turn by turn, so it also
notices a creature that vanished and a chunk that changed without being marked
in `_dirty`, and it checks each new chunk's terrain once. What is possible in a
world is read from its `nature`: where each species can go, and how healthy it can be.
Every message says what is wrong and where, so it can be read without the code.
"""

from functools import lru_cache

import numpy as np

from game.core import BACKGROUNDS, BadSave, Game, copy, doing, observe
from game.core.character import MOST, SKILLS, STATS, next_point
from game.core.game import _WORLD, _chunk_hash, _world_hash
from game.core.generate import _gates
from game.core.kinds import craft_of, toughness
from game.core.lands import CRYSTALS, GROUNDS, ROCKS, ROUGH, STRANGE_ROCKS
from game.core.rules import ACTIVE_RADIUS, CHUNK
from game.core.state import PLAYER_ID, Chunk, World, cell_index
from game.core.worlds import _BASE, GOBLIN, Nature, nature

Key = tuple[int, int]
_STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def check(game: Game, thorough: bool = False) -> list[str]:
    """What is wrong with the game. An empty list means nothing is.

    Normally only the chunks around the player are read, so that checking every
    turn costs the same however much is explored. `thorough` reads every chunk
    of every world visited, and compares every cached value with one computed from scratch.
    """
    near = _square(game, ACTIVE_RADIUS)
    problems = _check_player(game) + _check_character(game) + _check_active(game, near)
    problems += _check_record(game, game.world)
    ids: dict[int, str] = {}
    for key in sorted(game.chunks) if thorough else near:
        if key in game.chunks:
            problems += _check_creatures(game, game.nature, key, game.chunks[key], ids)
            problems += _check_piles(game, key, game.chunks[key])
    # The ring just outside shows a chunk that should have frozen a moment ago.
    for key in sorted(game.chunks) if thorough else _square(game, ACTIVE_RADIUS + 1):
        if key not in near and key in game.chunks:
            frozen_at = game.chunks[key].frozen_at
            if frozen_at is None:
                problems.append(f"chunk {key} is far from the player but not frozen")
            elif not 0 < frozen_at <= game.turn + 1:
                problems.append(f"chunk {key} says it froze at turn {frozen_at}, but it is turn {game.turn}")
    if thorough:
        for key in sorted(game.chunks):
            problems += _check_tiles(game.nature, key, game.chunks[key])
        for number in sorted(game.worlds):
            if number != game.world.number:
                problems += _check_other_world(game, number, ids)
    if thorough and not problems:  # a broken state would only be reported twice
        problems += _check_caches(game)
    return problems


def _square(game: Game, radius: int) -> list[Key]:
    cx, cy = game.player.x // CHUNK, game.player.y // CHUNK
    span = range(-radius, radius + 1)
    return [(cx + i, cy + j) for j in span for i in span]


def _check_player(game: Game) -> list[str]:
    p, problems = game.player, []
    if not 0 <= p.hp <= p.max_hp:
        problems.append(f"the player has {p.hp} of {p.max_hp} hp")
    tile = game.tile(p.x, p.y)
    if tile is not None and not game.nature.walk[tile]:
        problems.append(f"the player is inside {_material(game.nature, tile)} at ({p.x}, {p.y})")
    if p.alive and game.creature_at(p.x, p.y):
        problems.append(f"the player shares ({p.x}, {p.y}) with {_name(game.creature_at(p.x, p.y))}")
    return problems


def _check_character(game: Game) -> list[str]:
    c, problems = game.character, []
    if game.player.max_hp != c.max_hp():
        problems.append(f"the player's health goes to {game.player.max_hp}, but that endurance gives {c.max_hp()}")
    if c.background and c.background not in BACKGROUNDS:
        problems.append(f"the player was {c.background!r}, which is no background")
    if tuple(c.stats) != STATS or tuple(c.effort) != STATS:
        problems.append("the player has other base stats than there are")
        return problems
    for stat, value in c.stats.items():
        if not _whole(value) or not 1 <= value <= MOST:
            problems.append(f"{stat} is {value!r}, outside 1 to {MOST}")
        elif not _whole(c.effort[stat]) or not 0 <= c.effort[stat] < next_point(value):
            problems.append(f"the effort towards {stat} is {c.effort[stat]!r}, outside 0 to {next_point(value) - 1}")
    for name, amount in c.practice.items():
        if name not in SKILLS:
            problems.append(f"there is no skill {name!r} to practise")
        elif not _whole(amount) or amount < 0:
            problems.append(f"the practice in {name} is {amount!r}")
    for thing, amount in c.met.items():
        if not _whole(amount) or amount <= 0:
            problems.append(f"the experience with {thing} is {amount!r}")
    problems += [f"the player knows {thing!r}, which does not exist"
                 for thing in (*c.met, *c.felt) if not _exists(game.seed, thing)]
    if any(value != 1 for value in c.felt.values()):
        problems.append("something was felt more than once")
    held = _check_store(game, c.pack, "the pack")
    problems += held
    if not held and doing.load(game) > 2 * c.capacity() and not _was_given(game):
        problems.append(f"the pack weighs {doing.load(game)}, and nobody can carry more than {2 * c.capacity()}")
    if not _whole(c.mending) or not 0 <= c.mending <= 50:
        problems.append(f"the health still to come from food is {c.mending!r}")
    return problems + _check_work(game)


def _check_work(game: Game) -> list[str]:
    if game.character.work is None:
        return []
    number, x, y, done = game.character.work
    where = f"the work begun at ({x}, {y}) in world {number}"
    chunk = game.worlds[number].chunks.get((x // CHUNK, y // CHUNK)) if number in game.worlds else None
    if chunk is None:
        return [f"{where} is where the player never was"]
    material = nature(game.seed, number).materials[chunk.tiles[cell_index(x, y)]]
    if craft_of(material.form) is None:
        return [f"{where} is on {material.name}, which cannot be gathered"]
    if not _whole(done) or not 0 < done < toughness(material):
        return [f"{where} is {done!r} of {toughness(material)} done"]
    return []


def _check_store(game: Game, store: dict, name: str) -> list[str]:
    """A pack, or a pile on the ground."""
    problems = [f"{name} holds {item!r}, which is no item" for item in store if not _is_item(game.seed, item)]
    return problems + [f"{name} holds {count!r} of {item!r}" for item, count in store.items()
                       if not _whole(count) or count <= 0]


def _check_piles(game: Game, key: Key, chunk: Chunk) -> list[str]:
    problems = []
    for index, pile in chunk.piles.items():
        if not _whole(index) or not 0 <= index < CHUNK * CHUNK:
            problems.append(f"chunk {key} has a pile at cell {index!r}")
            continue
        name = f"the pile at ({key[0] * CHUNK + index % CHUNK}, {key[1] * CHUNK + index // CHUNK})"
        problems += _check_store(game, pile, name) if pile else [f"{name} is empty"]
    return problems


def _whole(value) -> bool:
    return type(value) is int


def _was_given(game: Game) -> bool:
    """Whether a debug command put something in the pack, or made the player weaker. Asked only of too full a pack."""
    return any(entry and entry[0] == "debug" and entry[1] in ("give", "stat") for entry in game.log)


@lru_cache(maxsize=65536)
def _is_item(seed: int, item) -> bool:
    game = Game.__new__(Game)  # the question depends on the seed alone
    game.seed = seed
    return doing.is_item(game, item)


_COMMON = {m.name for m in _BASE if m.common} | {GOBLIN.name} | {
    name for table in (ROCKS, STRANGE_ROCKS, CRYSTALS, GROUNDS, ROUGH) for name in table
} | {f"{rock} masonry" for rock in (*ROCKS, *STRANGE_ROCKS)}


@lru_cache(maxsize=65536)
def _exists(seed: int, thing) -> bool:
    """Whether experience can be had of it: a name, with the number of its world unless it is the same in all."""
    if not isinstance(thing, str):
        return False
    number, colon, name = thing.partition(":")
    if not colon:
        return thing in _COMMON
    if not number.removeprefix("-").isdecimal():
        return False
    there = nature(seed, int(number))
    return any(m.name == name and not m.common for m in (*there.materials, *there.species.values()))


def _check_active(game: Game, near: list[Key]) -> list[str]:
    problems = []
    for key in near:
        chunk = game.chunks.get(key)
        if chunk is None:
            problems.append(f"chunk {key} is near the player but was never generated")
            continue
        if chunk.frozen_at is not None:
            problems.append(f"chunk {key} is near the player but frozen")
        if game._active.get(key) is not chunk:
            problems.append(f"chunk {key} is near the player but not active")
    if extra := sorted(game._active.keys() - set(near)):
        problems.append(f"chunks {extra} are active but far from the player")
    return problems


def _check_record(game: Game, world: World) -> list[str]:
    """What the game keeps about a world besides its chunks."""
    problems, name = [], f"world {world.number}"
    if game.worlds.get(world.number) is not world:
        problems.append(f"{name} is stored under another number")
    if world is game.world and (game.chunks is not world.chunks or game.nature.number != world.number):
        problems.append(f"the chunks or the nature in use are not those of {name}")
    if world.came_from:
        number, x, y = world.came_from
        source = game.worlds.get(number)
        if source is None or source is world or (x // CHUNK, y // CHUNK) not in source.chunks:
            problems.append(f"{name} was entered from ({x}, {y}) in world {number}, where the player never was")
    return problems


def _check_other_world(game: Game, number: int, ids: dict[int, str]) -> list[str]:
    """A world the player has left must lie still, exactly as it was."""
    world, there = game.worlds[number], nature(game.seed, number)
    problems = _check_record(game, world)
    if not world.left_at:
        problems.append(f"world {number} was left, but not from anywhere")
    else:
        x, y = world.left_at
        chunk = world.chunks.get((x // CHUNK, y // CHUNK))
        if chunk is None or not there.walk[chunk.tiles[cell_index(x, y)]]:
            problems.append(f"world {number} was left from ({x}, {y}), where nobody can stand")
    for key, chunk in sorted(world.chunks.items()):
        if chunk.frozen_at is None:
            problems.append(f"chunk {key} is not frozen")
        elif not 0 < chunk.frozen_at <= game.turn + 1:
            problems.append(f"chunk {key} says it froze at turn {chunk.frozen_at}, but it is turn {game.turn}")
        problems += _check_tiles(there, key, chunk)
        problems += _check_creatures(game, there, key, chunk, ids)
        problems += _check_piles(game, key, chunk)
        if world.hashes.get(key) != _chunk_hash(chunk):
            problems.append(f"chunk {key} changed while the player was away")
    if world.hashes.get(_WORLD) != _world_hash(world):
        problems.append("its record changed while the player was away")
    return [p if p.startswith("world") else f"in world {number}: {p}" for p in problems]


def _check_tiles(there: Nature, key: Key, chunk: Chunk) -> list[str]:
    highest = int(chunk.tiles_grid.max())
    return [f"chunk {key} has tile {highest}, which means nothing here"] if highest >= len(there.materials) else []


def _check_creatures(game: Game, there: Nature, key: Key, chunk: Chunk, ids: dict[int, str]) -> list[str]:
    """`ids` holds the creatures found so far, to notice a number used twice."""
    problems = []
    for index, c in chunk.creatures.items():
        name = _name(c)
        species = there.species.get(c.kind)
        if species is None:
            problems.append(f"{name} is of an unknown kind")
            continue
        # The two halves together also mean that no two creatures share a cell.
        if (c.x // CHUNK, c.y // CHUNK) != key:
            problems.append(f"{name} is stored in chunk {key}")
        elif index != cell_index(c.x, c.y):
            problems.append(f"{name} is stored under the wrong cell")
        if not species.enters[chunk.tiles[index]]:
            problems.append(f"{name} is in {_material(there, chunk.tiles[index])}, where it cannot go")
        if not 0 < c.hp <= species.hp:
            problems.append(f"{name} has {c.hp} of {species.hp} hp")
        if not 0 <= c.alert <= species.memory + 1:
            problems.append(f"{name} has alert {c.alert}, outside 0 to {species.memory + 1}")
        if not PLAYER_ID < c.id < game.next_id:
            problems.append(f"{name} has a number that was never given out; the next is {game.next_id}")
        if c.id in ids:
            problems.append(f"{name} has the same number as {ids[c.id]}")
        ids[c.id] = name
    return problems


def _check_caches(game: Game) -> list[str]:
    """Compare with a game rebuilt from the state alone, which has no stale caches."""
    game.fingerprint()
    try:
        fresh = copy(game)
    except BadSave:
        return ["the fingerprint is stale: a change did not mark its chunk in _dirty, or missed the save"]
    problems = []
    if fresh._visible != game._visible:
        problems.append("what the player sees is stale: something changed without a call to _look")
    if any(fresh._distances_to_player(enters) != found for enters, found in game._distances.items()):
        problems.append("the distance map is stale: something changed without clearing _distances")
    if not problems and observe(fresh) != observe(game):
        problems.append("the player's view is not that of the same game loaded again")
    return problems


def check_terrain(game: Game, key: Key, neighbours: set[Key]) -> list[str]:
    """Whether a freshly generated chunk is connected, inside and to those neighbours.

    This is what generation promises, and it is checked once per chunk, when it is new. Later on
    the player may dig in it, and debug commands may draw on it, so do not ask about those.
    """
    there, chunk = game.nature, game.chunks[key]
    if problems := _check_tiles(there, key, chunk):
        return problems
    left, top, last = key[0] * CHUNK, key[1] * CHUNK, CHUNK - 1
    open_ = np.frombuffer(there.walk, np.uint8)[chunk.tiles_grid] != 0
    if not open_.any():
        return [f"chunk {key} has no way through"]
    connected = _reached(open_)
    left_over = np.argwhere((open_ & ~connected).T)  # as x, y
    if len(left_over):
        x, y = left_over[0].tolist()
        problems.append(
            f"{len(left_over)} open cells of chunk {key} cannot be reached, such as ({left + x}, {top + y})"
        )
    harmless = open_ & (there.safe[chunk.tiles_grid] != 0)
    safely = connected if (harmless == open_).all() else _reached(harmless)
    for x, y in _gates(there.key, *key):
        if not safely[y, x]:
            problems.append(f"no harmless way leads from the gate at ({left + x}, {top + y}) into chunk {key}")
    for dx, dy in _STEPS:
        other = (key[0] + dx, key[1] + dy)
        if other not in neighbours:
            continue
        beyond = there.safe[game.chunks[other].tiles_grid] != 0
        # The cells along the shared edge, on this side and on the other.
        ours = harmless[:, last if dx > 0 else 0] if dx else harmless[last if dy > 0 else 0]
        theirs = beyond[:, 0 if dx > 0 else last] if dx else beyond[0 if dy > 0 else last]
        if not (ours & theirs).any():
            problems.append(f"no way leads from chunk {key} to chunk {other}")
    return problems


def _reached(cells: np.ndarray) -> np.ndarray:
    """Those of the cells that connect to the chunk's centre by orthogonal steps."""
    # All cells are the bits of one number, with an empty column between rows, so one shift moves them all.
    side = CHUNK + 1
    rows = np.zeros((CHUNK, side), np.uint8)
    rows[:, :CHUNK] = cells
    open_ = int.from_bytes(np.packbits(rows, bitorder="little").tobytes(), "little")
    found, more = 0, open_ & 1 << (CHUNK // 2 * side + CHUNK // 2)
    while more != found:
        found = more
        more = (found | found << 1 | found >> 1 | found << side | found >> side) & open_
    raw = np.frombuffer(found.to_bytes((CHUNK * side + 7) // 8, "little"), np.uint8)
    return np.unpackbits(raw, count=CHUNK * side, bitorder="little").reshape(CHUNK, side)[:, :CHUNK] != 0


def _material(there: Nature, tile: int) -> str:
    return there.materials[tile].name if tile < len(there.materials) else f"tile {tile}"


def _name(creature) -> str:
    return f"{creature.kind} #{creature.id} at ({creature.x}, {creature.y})"


class Checker:
    """Checks a game after every turn. Call it once after each step."""

    def __init__(self, game: Game, thorough_every: int = 100):
        """`thorough_every` turns every world is read whole; 0 for never, 1 for always."""
        self.game = game
        self.thorough_every = thorough_every
        self.thorough = False  # whether the last call read everything
        self._last_thorough = -1
        self._log_read = 0
        self._drawn: set[tuple[int, Key]] = set()  # chunks debug commands drew on; their terrain is not judged
        self._judged: dict[int, set[Key]] = {}  # by world
        self._number = game.world.number  # the world the player was in at the last call
        self._active: dict[Key, Chunk] = {}
        self._creatures: dict[int, object] = {}

    def __call__(self) -> list[str]:
        game = self.game
        # A step can take two turns, so the round number itself may never come.
        due = game.turn // self.thorough_every if self.thorough_every else self._last_thorough
        self.thorough = due != self._last_thorough or self.thorough_every == 1
        self._last_thorough = due
        problems = self._unmarked() + check(game, self.thorough)
        first = not self._active
        steps, debugged = self._read_log()
        problems += self._new_terrain()

        creatures = {c.id: c for chunk in game._active.values() for c in chunk.creatures.values()}
        # Only a single ordinary step can be compared with what was there before.
        if steps == 1 and not debugged and not first:
            problems += self._vanished(creatures)
        self._active, self._creatures = game._active, creatures
        return problems

    def _unmarked(self) -> list[str]:
        """Active chunks that changed since the last call although nothing marked them.

        This has to be looked for every turn: the next ordinary change in the
        chunk marks it, and hides the mistake.
        """
        game = self.game
        hashes = game.world.hashes
        problems = [
            f"chunk {key} changed without being marked in _dirty"
            for key, chunk in game._active.items()
            if key not in game._dirty and _chunk_hash(chunk) != hashes.get(key)
        ]
        if _WORLD not in game._dirty and _world_hash(game.world) != hashes.get(_WORLD):
            problems.append(f"the record of world {game.world.number} changed without being marked in _dirty")
        game.fingerprint()  # clears the marks for the next turn
        return problems

    def _read_log(self) -> tuple[int, bool]:
        """Read what was logged since the last call: the number of steps, and whether anything was debugged."""
        steps, debugged = 0, False
        worlds = {self._number, self.game.world.number}  # the log does not say in which of them it was drawn
        self._number = self.game.world.number
        while self._log_read < len(self.game.log):
            entry = self.game.log[self._log_read]
            self._log_read += 1
            if entry is None or entry[0] not in ("debug", "begin"):
                steps += 1
                continue
            debugged = True
            if entry[0] == "begin":
                continue
            if entry[1] == "world":
                worlds.add(entry[2])
            if entry[1] == "tiles":
                _, _, x, y, row = entry
                self._drawn |= {
                    (world, (at // CHUNK, y // CHUNK)) for at in range(x, x + len(row)) for world in worlds
                }
        return steps, debugged

    def _new_terrain(self) -> list[str]:
        problems = []
        if self.game._active is self._active:
            return problems  # the player is in the same chunk as before
        number = self.game.world.number
        judged = self._judged.setdefault(number, set())
        drawn = {key for world, key in self._drawn if world == number}
        for key in self.game._active:
            if key not in judged and key not in drawn and key in self.game.chunks:
                problems += check_terrain(self.game, key, judged - drawn)
                judged.add(key)
        return problems

    def _vanished(self, now: dict) -> list[str]:
        """Creatures may leave the active chunks by dying or freezing, and in no other way."""
        died = {e["id"] for e in self.game.last_events if e["type"] == "death"}
        problems = [f"{_name(now[i])} died but is still there" for i in sorted(died & now.keys())]
        gone = self._creatures.keys() - now.keys() - died
        if gone:
            # Those in chunks that froze this turn, or in a world just left, are still there.
            gone -= {c.id for chunk in self._active.values() for c in chunk.creatures.values()}
        return problems + [f"{_name(self._creatures[i])} vanished without dying" for i in sorted(gone)]
