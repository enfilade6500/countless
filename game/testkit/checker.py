"""The consistency checker: is this a state the rules could have produced?

`check` looks at one state. `Checker` follows a game turn by turn, so it also
notices a creature that vanished and a chunk that changed without being marked
in `_dirty`, and it checks each new chunk's terrain once.
Every message says what is wrong and where, so it can be read without the code.
"""

from game.core import BadSave, Game, copy
from game.core.game import _chunk_hash
from game.core.rules import ACTIVE_RADIUS, CHUNK, KINDS
from game.core.state import PLAYER_ID, WALL, Chunk, cell_index

Key = tuple[int, int]
_STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def check(game: Game, thorough: bool = False) -> list[str]:
    """What is wrong with the game. An empty list means nothing is.

    Normally only the chunks around the player are read, so that checking every
    turn costs the same however much is explored. `thorough` reads the whole
    world, and compares every cached value with one computed from scratch.
    """
    near = _square(game, ACTIVE_RADIUS)
    problems = _check_player(game) + _check_active(game, near)
    ids: dict[int, str] = {}
    for key in sorted(game.chunks) if thorough else near:
        if key in game.chunks:
            problems += _check_creatures(game, key, game.chunks[key], ids)
    # The ring just outside shows a chunk that should have frozen a moment ago.
    for key in sorted(game.chunks) if thorough else _square(game, ACTIVE_RADIUS + 1):
        if key not in near and key in game.chunks:
            frozen_at = game.chunks[key].frozen_at
            if frozen_at is None:
                problems.append(f"chunk {key} is far from the player but not frozen")
            elif not 0 < frozen_at <= game.turn + 1:
                problems.append(f"chunk {key} says it froze at turn {frozen_at}, but it is turn {game.turn}")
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
    if game.tile(p.x, p.y) == WALL:
        problems.append(f"the player is inside a wall at ({p.x}, {p.y})")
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


def _check_creatures(game: Game, key: Key, chunk: Chunk, ids: dict[int, str]) -> list[str]:
    """`ids` holds the creatures found so far, to notice a number used twice."""
    problems = []
    for index, c in chunk.creatures.items():
        name = _name(c)
        kind = KINDS.get(c.kind)
        if kind is None:
            problems.append(f"{name} is of an unknown kind")
            continue
        # The two halves together also mean that no two creatures share a cell.
        if (c.x // CHUNK, c.y // CHUNK) != key:
            problems.append(f"{name} is stored in chunk {key}")
        elif index != cell_index(c.x, c.y):
            problems.append(f"{name} is stored under the wrong cell")
        if chunk.tiles[index] == WALL:
            problems.append(f"{name} is inside a wall")
        if not 0 < c.hp <= kind["hp"]:
            problems.append(f"{name} has {c.hp} of {kind['hp']} hp")
        if not 0 <= c.alert <= kind["memory"] + 1:
            problems.append(f"{name} has alert {c.alert}, outside 0 to {kind['memory'] + 1}")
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
    if game._distances is not None and fresh._distances_to_player() != game._distances:
        problems.append("the distance map is stale: something changed without clearing _distances")
    return problems


def check_terrain(game: Game, key: Key, neighbours: set[Key]) -> list[str]:
    """Whether a freshly generated chunk is connected, inside and to those neighbours.

    This is what generation promises, and it is checked once per chunk: a turn
    never changes terrain. Debug commands do, so do not ask about a chunk they drew on.
    """
    chunk = game.chunks[key]
    left, top = key[0] * CHUNK, key[1] * CHUNK
    floor = {(i % CHUNK, i // CHUNK) for i, tile in enumerate(chunk.tiles) if tile != WALL}
    if not floor:
        return [f"chunk {key} has no floor"]
    centre = (CHUNK // 2, CHUNK // 2)
    left_over = set(floor)
    left_over.discard(centre)
    stack = [centre]
    while stack:
        x, y = stack.pop()
        for dx, dy in _STEPS:
            cell = (x + dx, y + dy)
            if cell in left_over:
                left_over.remove(cell)
                stack.append(cell)
    problems = []
    if left_over:
        x, y = min(left_over)
        problems.append(
            f"{len(left_over)} floor cells of chunk {key} cannot be reached, such as ({left + x}, {top + y})"
        )
    last = CHUNK - 1
    for dx, dy in _STEPS:
        other = (key[0] + dx, key[1] + dy)
        if other not in neighbours:
            continue
        # The cells along the shared edge, on this side.
        edge = [((last if dx > 0 else 0), i) if dx else (i, (last if dy > 0 else 0)) for i in range(CHUNK)]
        if not any(cell in floor and game.tile(left + cell[0] + dx, top + cell[1] + dy) != WALL
                   for cell in edge):
            problems.append(f"no way leads from chunk {key} to chunk {other}")
    return problems


def _name(creature) -> str:
    return f"{creature.kind} #{creature.id} at ({creature.x}, {creature.y})"


class Checker:
    """Checks a game after every turn. Call it once after each step."""

    def __init__(self, game: Game, thorough_every: int = 100):
        """`thorough_every` turns the whole world is read; 0 for never, 1 for always."""
        self.game = game
        self.thorough_every = thorough_every
        self.thorough = False  # whether the last call read the whole world
        self._log_read = 0
        self._drawn: set[Key] = set()  # chunks debug commands drew on; their terrain is not judged
        self._judged: set[Key] = set()
        self._turn = -1
        self._active: dict[Key, Chunk] = {}
        self._creatures: dict[int, object] = {}

    def __call__(self) -> list[str]:
        game = self.game
        self.thorough = bool(self.thorough_every) and game.turn % self.thorough_every == 0
        problems = self._unmarked() + check(game, self.thorough)
        debugged = self._read_log()
        problems += self._new_terrain()

        creatures = {c.id: c for chunk in game._active.values() for c in chunk.creatures.values()}
        # Only a single ordinary turn can be compared with the one before.
        if game.turn == self._turn + 1 and not debugged:
            problems += self._vanished(creatures)
        self._turn, self._active, self._creatures = game.turn, game._active, creatures
        return problems

    def _unmarked(self) -> list[str]:
        """Active chunks that changed since the last call although nothing marked them.

        This has to be looked for every turn: the next ordinary change in the
        chunk marks it, and hides the mistake.
        """
        game = self.game
        problems = [
            f"chunk {key} changed without being marked in _dirty"
            for key, chunk in game._active.items()
            if key not in game._dirty and _chunk_hash(chunk) != game._hashes[key]
        ]
        game.fingerprint()  # clears the marks for the next turn
        return problems

    def _read_log(self) -> bool:
        """Read what was logged since the last call. True if that includes a debug command."""
        debugged = False
        while self._log_read < len(self.game.log):
            entry = self.game.log[self._log_read]
            self._log_read += 1
            if entry is not None and entry[0] == "debug":
                debugged = True
                if entry[1] == "tiles":
                    _, _, x, y, row = entry
                    self._drawn |= {(at // CHUNK, y // CHUNK) for at in range(x, x + len(row))}
        return debugged

    def _new_terrain(self) -> list[str]:
        problems = []
        if self.game._active is self._active:
            return problems  # the player is in the same chunk as before
        for key in self.game._active:
            if key not in self._judged and key not in self._drawn and key in self.game.chunks:
                problems += check_terrain(self.game, key, self._judged - self._drawn)
                self._judged.add(key)
        return problems

    def _vanished(self, now: dict) -> list[str]:
        """Creatures may leave the active chunks by dying or freezing, and in no other way."""
        died = {e["id"] for e in self.game.last_events if e["type"] == "death"}
        problems = [f"{_name(now[i])} died but is still there" for i in sorted(died & now.keys())]
        gone = self._creatures.keys() - now.keys() - died
        if gone:
            # Those in chunks that froze this turn are still there.
            gone -= {c.id for chunk in self._active.values() for c in chunk.creatures.values()}
        return problems + [f"{_name(self._creatures[i])} vanished without dying" for i in sorted(gone)]
