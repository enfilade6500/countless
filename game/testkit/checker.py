"""The consistency checker: is this a state the rules could have produced?

`check` looks at one state. `Checker` follows a game turn by turn, so it also
notices a creature that vanished and a chunk that changed without being marked
in `_dirty`, and it checks each new chunk's terrain once. What is possible in a
world is read from its `nature`: where each species can go, and how healthy it can be.
Every message says what is wrong and where, so it can be read without the code.
"""

from game.core import BadSave, Game, copy
from game.core.game import _WORLD, _chunk_hash, _world_hash
from game.core.generate import _gates
from game.core.rules import ACTIVE_RADIUS, CHUNK
from game.core.state import PLAYER_ID, Chunk, World, cell_index
from game.core.worlds import Nature, nature

Key = tuple[int, int]
_STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def check(game: Game, thorough: bool = False) -> list[str]:
    """What is wrong with the game. An empty list means nothing is.

    Normally only the chunks around the player are read, so that checking every
    turn costs the same however much is explored. `thorough` reads every chunk
    of every world visited, and compares every cached value with one computed from scratch.
    """
    near = _square(game, ACTIVE_RADIUS)
    problems = _check_player(game) + _check_active(game, near) + _check_record(game, game.world)
    ids: dict[int, str] = {}
    for key in sorted(game.chunks) if thorough else near:
        if key in game.chunks:
            problems += _check_creatures(game, game.nature, key, game.chunks[key], ids)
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
    if world.learned >> len(nature(game.seed, world.number).materials):
        problems.append(f"{name} says the player knows a material that it does not have")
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
    return problems


def check_terrain(game: Game, key: Key, neighbours: set[Key]) -> list[str]:
    """Whether a freshly generated chunk is connected, inside and to those neighbours.

    This is what generation promises, and it is checked once per chunk: a turn
    never changes terrain. Debug commands do, so do not ask about a chunk they drew on.
    """
    there, chunk = game.nature, game.chunks[key]
    if problems := _check_tiles(there, key, chunk):
        return problems
    left, top = key[0] * CHUNK, key[1] * CHUNK
    open_ = {(i % CHUNK, i // CHUNK) for i, tile in enumerate(chunk.tiles) if there.walk[tile]}
    if not open_:
        return [f"chunk {key} has no way through"]
    connected = _reached(open_)
    left_over = open_ - connected
    if left_over:
        x, y = min(left_over)
        problems.append(
            f"{len(left_over)} open cells of chunk {key} cannot be reached, such as ({left + x}, {top + y})"
        )
    harmless = {(x, y) for x, y in open_ if there.safe[chunk.tiles[y * CHUNK + x]]}
    safely = connected if harmless == open_ else _reached(harmless)
    for x, y in _gates(there.key, *key):
        if (x, y) not in safely:
            problems.append(f"no harmless way leads from the gate at ({left + x}, {top + y}) into chunk {key}")
    last = CHUNK - 1
    for dx, dy in _STEPS:
        other = (key[0] + dx, key[1] + dy)
        if other not in neighbours:
            continue
        # The cells along the shared edge, on this side.
        edge = [((last if dx > 0 else 0), i) if dx else (i, (last if dy > 0 else 0)) for i in range(CHUNK)]
        if not any(cell in harmless and there.safe[game.tile(left + cell[0] + dx, top + cell[1] + dy)]
                   for cell in edge):
            problems.append(f"no way leads from chunk {key} to chunk {other}")
    return problems


def _reached(cells: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Those of the cells that connect to the chunk's centre by orthogonal steps."""
    centre = (CHUNK // 2, CHUNK // 2)
    if centre not in cells:
        return set()
    reached, stack = {centre}, [centre]
    while stack:
        x, y = stack.pop()
        for dx, dy in _STEPS:
            cell = (x + dx, y + dy)
            if cell in cells and cell not in reached:
                reached.add(cell)
                stack.append(cell)
    return reached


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
            if entry is None or entry[0] != "debug":
                steps += 1
                continue
            debugged = True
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
