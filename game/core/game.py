"""The game: its whole state, and the only two ways to change it, step and debug."""

from hashlib import blake2b

import numpy as np
import tcod.constants
import tcod.map

from .generate import generate
from .rng import Rng, derive
from .rules import (
    ACTIVE_RADIUS,
    CATCH_UP_STEPS,
    CHASE_RANGE,
    CHUNK,
    HIT_PERCENT,
    KINDS,
    PLAYER_DAMAGE,
    PLAYER_HP,
    PLAYER_REGEN,
    SIGHT,
    START,
)
from .state import DIRECTIONS, FLOOR, PLAYER_ID, WALL, Chunk, Creature, Player, cell_index

_SHIFT = CHUNK.bit_length() - 1
_STEPS = tuple(DIRECTIONS.values())
_SIGHT_SIDE = 2 * SIGHT + 1
_CHASE_SIDE = 2 * CHASE_RANGE + 3  # one extra cell all round, always blocked
_SUM_MASK = (1 << 256) - 1


class IllegalAction(ValueError):
    """The action is not possible now. The game has not changed."""


class Game:
    """One run.

    State: seed, turn, rng, player, next_id, chunks, last_events, log.
    Names that start with an underscore are caches rebuilt from that state.
    Read anything you like; change it only through `step` and `debug`.
    """

    def __init__(self, seed: int):
        """A new run. To restore a saved one, see save.py."""
        if type(seed) is not int:
            raise TypeError("the seed must be a whole number")
        self.seed = seed
        self.turn = 0
        self.rng = Rng(derive(seed, "turns"))
        self.player = Player(*START, PLAYER_HP, PLAYER_HP)
        self.next_id = PLAYER_ID + 1
        self.chunks: dict[tuple[int, int], Chunk] = {}
        self.last_events: list[dict] = []
        self.log: list[tuple | None] = []  # every action and debug command so far
        self._reset_caches()
        self._update_active(self.turn + 1)
        self._look()

    # ---- the turn step -------------------------------------------------

    def step(self, action: tuple | None = None) -> list[dict]:
        """Play one turn and return what happened.

        Actions: ("wait",), ("move", direction), ("attack", direction).
        None advances the world with no player input. It is the only step
        allowed once the player is dead.
        """
        if action is not None:
            action = self._checked(action)

        self.turn += 1
        self.log.append(action)
        self.last_events = events = []
        player = self.player

        if action is not None and action[0] != "wait":
            dx, dy = DIRECTIONS[action[1]]
            x, y = player.x + dx, player.y + dy
            if action[0] == "move":
                events.append(_event("move", id=PLAYER_ID, start=(player.x, player.y), end=(x, y)))
                self._place_player(x, y, self.turn)
            else:
                self._player_attacks(self.creature_at(x, y))

        # The snapshot is safe: during this loop creatures move but none dies.
        for creature in self._active_creatures():
            self._creature_acts(creature)

        if player.alive and self.turn % PLAYER_REGEN == 0 and player.hp < player.max_hp:
            player.hp += 1
        # Copies, so that a caller who edits them cannot change the game.
        return [dict(event) for event in events]

    def legal_actions(self) -> list[tuple]:
        """Every action `step` would accept from the player now."""
        if not self.player.alive:
            return []
        actions = [("wait",)]
        for name, (dx, dy) in DIRECTIONS.items():
            x, y = self.player.x + dx, self.player.y + dy
            if self.is_free(x, y):
                actions.append(("move", name))
            elif self.creature_at(x, y):
                actions.append(("attack", name))
        return actions

    def _checked(self, action) -> tuple:
        if not self.player.alive:
            raise IllegalAction("the player is dead")
        if not isinstance(action, (tuple, list)) or not action:
            raise IllegalAction(f"not an action: {action!r}")
        action = tuple(action)
        if action == ("wait",):
            return action
        if len(action) != 2 or action[0] not in ("move", "attack"):
            raise IllegalAction(f"not an action: {action!r}")
        verb, name = action
        if not isinstance(name, str) or name not in DIRECTIONS:
            raise IllegalAction(f"not a direction: {name!r}")
        dx, dy = DIRECTIONS[name]
        x, y = self.player.x + dx, self.player.y + dy
        creature = self.creature_at(x, y)
        if verb == "attack" and creature is None:
            raise IllegalAction(f"nothing to attack to the {name}")
        if verb == "move" and creature is not None:
            raise IllegalAction(f"a {creature.kind} is in the way to the {name}; attack it instead")
        if verb == "move" and not self.is_free(x, y):
            raise IllegalAction(f"a wall blocks the way {name}")
        return action

    # ---- debug commands ------------------------------------------------

    def debug(self, *command) -> list[dict]:
        """Change the state directly, for tests. Takes no turn, but is logged like one.

        ("teleport", x, y)      the cell must be floor, with no creature on it
        ("spawn", kind, x, y)   the cell must be free and near the player
        ("spawn", kind, x, y, hp, alert)   the same, hurt or already hunting
        ("remove", x, y)        take away the creature there; it does not count as a death
        ("tiles", x, y, row)    draw "#" walls and "." floor eastwards from (x, y), near the player
        ("reveal",)             the player knows all chunks nearby
        ("forget",)             the player knows only what is in sight, of the chunks nearby
        ("hp", n)               the player's health
        ("die",)                kill the player; creatures ignore the dead, so the world runs undisturbed

        Tiles that change out of sight change in the player's memory too, because
        the game keeps which cells are known, not what they looked like.
        """
        match command:
            case ("teleport", int(x), int(y)):
                self._need_living_player()
                self._check_landing(x, y)
                self._place_player(x, y, self.turn + 1)
            case ("spawn", str(kind), int(x), int(y)):
                self._check_spawn(kind, x, y)
                self._add_creature(kind, x, y)
            case ("spawn", str(kind), int(x), int(y), int(hp), int(alert)):
                self._check_spawn(kind, x, y)
                if not 0 < hp <= KINDS[kind]["hp"]:
                    raise IllegalAction(f"a {kind}'s hp must be from 1 to {KINDS[kind]['hp']}")
                if not 0 <= alert <= KINDS[kind]["memory"] + 1:
                    raise IllegalAction(f"a {kind}'s alert must be from 0 to {KINDS[kind]['memory'] + 1}")
                self._add_creature(kind, x, y)
                creature = self.creature_at(x, y)
                creature.hp, creature.alert = hp, alert
            case ("remove", int(x), int(y)):
                key = (x >> _SHIFT, y >> _SHIFT)
                if key not in self._active or self.creature_at(x, y) is None:
                    raise IllegalAction(f"there is no creature at ({x}, {y}) near the player")
                del self.chunks[key].creatures[cell_index(x, y)]
                self._dirty.add(key)
            case ("tiles", int(x), int(y), str(row)):
                self._check_tiles(x, y, row)
                self._draw_tiles(x, y, row)
            case ("reveal",) | ("forget",):
                for key, chunk in self._active.items():
                    chunk.seen_grid[:] = command[0] == "reveal"
                    self._dirty.add(key)
                self._look()
            case ("hp", int(n)):
                self._need_living_player()
                if not 0 < n <= self.player.max_hp:
                    raise IllegalAction(f"hp must be from 1 to {self.player.max_hp}")
                self.player.hp = n
            case ("die",):
                self._need_living_player()
                self.player.hp = 0
            case _:
                raise IllegalAction(
                    "debug commands are: teleport X Y, spawn KIND X Y [HP ALERT], remove X Y, "
                    "tiles X Y ROW, reveal, forget, hp N, die"
                )
        self.log.append(("debug", *command))
        self.last_events = [_event("debug", command=command)]
        return [dict(event) for event in self.last_events]

    def _check_spawn(self, kind: str, x: int, y: int) -> None:
        if kind not in KINDS:
            raise IllegalAction(f"no such creature: {kind!r}")
        if not self.is_free(x, y):
            raise IllegalAction(f"({x}, {y}) is not a free cell near the player")

    def _check_tiles(self, x: int, y: int, row: str) -> None:
        """Refuse the whole row if any cell of it is impossible."""
        if not row or set(row) - {"#", "."}:
            raise IllegalAction(f'a row of tiles is made of "#" and ".", not {row!r}')
        # The active area is a square, so a row lies inside it if both its ends do.
        for end in (x, x + len(row) - 1):
            if (end >> _SHIFT, y >> _SHIFT) not in self._active:
                raise IllegalAction(f"({end}, {y}) is not near the player")
        for at, tile in enumerate(row, x):
            if tile == "#" and (at, y) == (self.player.x, self.player.y):
                raise IllegalAction(f"the player is at ({at}, {y}), so it cannot become a wall")
            if tile == "#" and self.creature_at(at, y):
                raise IllegalAction(f"a creature stands at ({at}, {y}), so it cannot become a wall")

    def _draw_tiles(self, x: int, y: int, row: str) -> None:
        for at, tile in enumerate(row, x):
            key = (at >> _SHIFT, y >> _SHIFT)
            self.chunks[key].tiles[cell_index(at, y)] = WALL if tile == "#" else FLOOR
            self._dirty.add(key)
        # Walls decide both the ways to the player and what the player sees.
        self._distances = None
        self._look()

    def _check_landing(self, x: int, y: int) -> None:
        """Refuse a wall or an occupied cell, without generating or thawing anything."""
        key = (x >> _SHIFT, y >> _SHIFT)
        chunk = self.chunks.get(key)
        if chunk is not None:
            tiles, occupied = chunk.tiles, cell_index(x, y) in chunk.creatures
        else:
            tiles, spawns = generate(self.seed, *key)
            occupied = any((x, y) == (sx, sy) for _, sx, sy in spawns)
        if tiles[cell_index(x, y)] == WALL:
            raise IllegalAction(f"({x}, {y}) is a wall")
        if occupied:
            raise IllegalAction(f"a creature stands at ({x}, {y})")

    def _need_living_player(self) -> None:
        if not self.player.alive:
            raise IllegalAction("the player is dead")

    # ---- reading the world ---------------------------------------------

    def tile(self, x: int, y: int) -> int | None:
        """The tile there, or None if that chunk has not been generated."""
        chunk = self.chunks.get((x >> _SHIFT, y >> _SHIFT))
        return None if chunk is None else chunk.tiles[cell_index(x, y)]

    def creature_at(self, x: int, y: int) -> Creature | None:
        chunk = self.chunks.get((x >> _SHIFT, y >> _SHIFT))
        return None if chunk is None else chunk.creatures.get(cell_index(x, y))

    def is_free(self, x: int, y: int) -> bool:
        """Whether something could move there now. Frozen chunks are never free."""
        chunk = self._active.get((x >> _SHIFT, y >> _SHIFT))
        if chunk is None:
            return False
        i = cell_index(x, y)
        player = self.player
        return (
            chunk.tiles[i] != WALL
            and i not in chunk.creatures
            and not (x == player.x and y == player.y and player.hp > 0)
        )

    def sees(self, x: int, y: int) -> bool:
        """Whether the player can see that cell now."""
        dx, dy = x - self.player.x + SIGHT, y - self.player.y + SIGHT
        return 0 <= dx < _SIGHT_SIDE and 0 <= dy < _SIGHT_SIDE and self._visible[dy * _SIGHT_SIDE + dx] != 0

    def window(self, layer: str, x: int, y: int, width: int, height: int) -> np.ndarray:
        """A copy of "tiles" or "seen" with (x, y) at its top left. Ungenerated cells are 0."""
        out = np.zeros((height, width), np.uint8)
        for cx, cy, inside, outside in _overlaps(x, y, width, height):
            chunk = self.chunks.get((cx, cy))
            if chunk is not None:
                grid = chunk.tiles_grid if layer == "tiles" else chunk.seen_grid
                out[outside] = grid[inside]
        return out

    # ---- creatures -----------------------------------------------------

    def _active_creatures(self) -> list[Creature]:
        found = [c for chunk in self._active.values() for c in chunk.creatures.values()]
        found.sort(key=lambda c: c.id)
        return found

    def _creature_acts(self, creature: Creature) -> None:
        kind = KINDS[creature.kind]
        if self.turn % kind["regen"] == 0 and creature.hp < kind["hp"]:
            creature.hp += 1
            self._dirty.add((creature.x >> _SHIFT, creature.y >> _SHIFT))

        # Sight is symmetric: a creature sees the player when the player sees it.
        if self.player.alive and self.sees(creature.x, creature.y):
            if creature.alert == 0:
                self.last_events.append(
                    _event("notice", id=creature.id, kind=creature.kind, at=(creature.x, creature.y))
                )
            self._set_alert(creature, kind["memory"] + 1)  # one is used up each turn out of sight
        elif creature.alert:
            self._set_alert(creature, creature.alert - 1 if self.player.alive else 0)

        if creature.alert and self._chase(creature):
            return
        choice = self.rng.below(2 * len(_STEPS))  # half the time it stays put
        if choice < len(_STEPS):
            dx, dy = _STEPS[choice]
            self._move_creature(creature, creature.x + dx, creature.y + dy)

    def _set_alert(self, creature: Creature, alert: int) -> None:
        if creature.alert != alert:
            creature.alert = alert
            self._dirty.add((creature.x >> _SHIFT, creature.y >> _SHIFT))

    def _chase(self, creature: Creature) -> bool:
        """Attack the player or step closer. False if it knows no way."""
        player = self.player
        if max(abs(creature.x - player.x), abs(creature.y - player.y)) == 1:
            self._creature_attacks(creature)
            return True
        distance = self._distances_to_player()
        left, top = player.x - CHASE_RANGE - 1, player.y - CHASE_RANGE - 1
        column, row = creature.x - left, creature.y - top
        if not (0 < column < _CHASE_SIDE - 1 and 0 < row < _CHASE_SIDE - 1):
            return False
        here = row * _CHASE_SIDE + column
        best = distance[here]
        if best < 0:
            return False
        closer = self._step_closer(creature.x, creature.y, here, distance)
        if closer is None:
            # Something is in the way. Step aside, but only to where a closer cell
            # is free; otherwise wait, rather than shuffle to and fro.
            for dx, dy in _STEPS:
                x, y, there = creature.x + dx, creature.y + dy, here + dy * _CHASE_SIDE + dx
                if (
                    distance[there] == best
                    and self.is_free(x, y)
                    and self._step_closer(x, y, there, distance) is not None
                ):
                    closer = x, y
                    break
        if closer is not None:
            self._move_creature(creature, *closer)
        return True

    def _step_closer(self, x: int, y: int, here: int, distance: list[int]) -> tuple[int, int] | None:
        """A free neighbour of (x, y) that is nearer to the player. `here` is its place in the map."""
        for dx, dy in _STEPS:
            if 0 <= distance[here + dy * _CHASE_SIDE + dx] < distance[here] and self.is_free(x + dx, y + dy):
                return x + dx, y + dy
        return None

    def _distances_to_player(self) -> list[int]:
        """Steps to the player from each cell within CHASE_RANGE, or -1.

        One map is shared by every chasing creature, and kept until the player moves.
        """
        if self._distances is not None:
            return self._distances
        inner = _CHASE_SIDE - 2
        grid = np.zeros((_CHASE_SIDE, _CHASE_SIDE), np.uint8)
        grid[1:-1, 1:-1] = self.window(
            "tiles", self.player.x - CHASE_RANGE, self.player.y - CHASE_RANGE, inner, inner
        )
        open_cells = bytearray(grid.tobytes())
        distance = [-1] * len(open_cells)
        start = (CHASE_RANGE + 1) * (_CHASE_SIDE + 1)
        distance[start] = 0
        open_cells[start] = WALL
        offsets = [dy * _CHASE_SIDE + dx for dx, dy in _STEPS]
        edge = [start]
        for steps in range(1, CHASE_RANGE + 1):
            next_edge = []
            for here in edge:
                for offset in offsets:
                    there = here + offset
                    if open_cells[there] != WALL:
                        open_cells[there] = WALL  # visited
                        distance[there] = steps
                        next_edge.append(there)
            edge = next_edge
        self._distances = distance
        return distance

    def _move_creature(self, creature: Creature, x: int, y: int) -> None:
        if not self.is_free(x, y):
            return
        self.last_events.append(
            _event(
                "move", id=creature.id, kind=creature.kind,
                start=(creature.x, creature.y), end=(x, y),
                seen=self.sees(creature.x, creature.y) or self.sees(x, y),
            )
        )
        old = (creature.x >> _SHIFT, creature.y >> _SHIFT)
        new = (x >> _SHIFT, y >> _SHIFT)
        del self.chunks[old].creatures[cell_index(creature.x, creature.y)]
        creature.x, creature.y = x, y
        self.chunks[new].creatures[cell_index(x, y)] = creature
        self._dirty.add(old)
        self._dirty.add(new)

    def _add_creature(self, kind: str, x: int, y: int) -> None:
        key = (x >> _SHIFT, y >> _SHIFT)
        creature = Creature(self.next_id, kind, x, y, KINDS[kind]["hp"])
        self.next_id += 1
        self.chunks[key].creatures[cell_index(x, y)] = creature
        self._dirty.add(key)

    # ---- combat --------------------------------------------------------

    def _roll_damage(self, damage: tuple[int, int]) -> int:
        """0 is a miss."""
        return self.rng.between(*damage) if self.rng.below(100) < HIT_PERCENT else 0

    def _player_attacks(self, target: Creature) -> None:
        damage = self._roll_damage(PLAYER_DAMAGE)
        target.hp -= damage
        key = (target.x >> _SHIFT, target.y >> _SHIFT)
        self._dirty.add(key)
        self.last_events.append(
            _event("attack", id=PLAYER_ID, target=target.id, target_kind=target.kind,
                   at=(target.x, target.y), damage=damage)
        )
        if target.hp <= 0:
            del self.chunks[key].creatures[cell_index(target.x, target.y)]
            self.last_events.append(
                _event("death", id=target.id, kind=target.kind, at=(target.x, target.y))
            )

    def _creature_attacks(self, creature: Creature) -> None:
        player = self.player
        damage = self._roll_damage(KINDS[creature.kind]["damage"])
        player.hp = max(0, player.hp - damage)
        self.last_events.append(
            _event("attack", id=creature.id, kind=creature.kind, target=PLAYER_ID,
                   at=(player.x, player.y), damage=damage)
        )
        if not player.alive:
            self.last_events.append(
                _event("death", id=PLAYER_ID, at=(player.x, player.y), killer=creature.kind)
            )

    # ---- active and frozen chunks --------------------------------------

    # `coming` is the next turn in which creatures act: the current one while the
    # player is moving, the one after it between turns.

    def _place_player(self, x: int, y: int, coming: int) -> None:
        self.player.x, self.player.y = x, y
        self._distances = None
        self._update_active(coming)
        self._look()

    def _update_active(self, coming: int) -> None:
        """Make the chunks around the player active: generate new ones, freeze and thaw others."""
        centre = (self.player.x >> _SHIFT, self.player.y >> _SHIFT)
        if centre == self._centre:
            return
        self._centre = centre
        span = range(-ACTIVE_RADIUS, ACTIVE_RADIUS + 1)
        wanted = [(centre[0] + i, centre[1] + j) for j in span for i in span]
        for key in self._active.keys() - set(wanted):
            self.chunks[key].frozen_at = coming
            self._dirty.add(key)
        # The order of `wanted` is fixed, so new creatures get the same ids every run.
        previous, self._active = self._active, {}
        for key in wanted:
            chunk = self.chunks.get(key)
            if chunk is None:
                tiles, spawns = generate(self.seed, *key)
                self.chunks[key] = chunk = Chunk(*key, tiles)
                self._dirty.add(key)
                for spawn in spawns:
                    self._add_creature(*spawn)
            elif key not in previous and chunk.frozen_at is not None:
                self._thaw(chunk, coming)
            self._active[key] = chunk

    def _thaw(self, chunk: Chunk, coming: int) -> None:
        """Bring a frozen chunk up to date in one go, at a cost that does not grow with time away.

        Creatures heal exactly as much as they would have, and wander inside
        their chunk. The randomness is the chunk's own, so thawing never shifts
        the main sequence.
        """
        start = chunk.frozen_at
        missed = coming - start
        rng = Rng(derive(self.seed, "thaw", chunk.cx, chunk.cy, start, coming))
        player_at = (self.player.x, self.player.y)
        for creature in chunk.creatures_by_id():
            kind = KINDS[creature.kind]
            healed = (coming - 1) // kind["regen"] - (start - 1) // kind["regen"]
            creature.hp = min(kind["hp"], creature.hp + healed)
            if missed:
                creature.alert = 0
            for _ in range(min(missed, CATCH_UP_STEPS)):
                choice = rng.below(2 * len(_STEPS))
                if choice >= len(_STEPS):
                    continue
                x, y = creature.x + _STEPS[choice][0], creature.y + _STEPS[choice][1]
                i = cell_index(x, y)
                if (
                    (x >> _SHIFT, y >> _SHIFT) == (chunk.cx, chunk.cy)
                    and chunk.tiles[i] != WALL
                    and i not in chunk.creatures
                    and (x, y) != player_at
                ):
                    del chunk.creatures[cell_index(creature.x, creature.y)]
                    creature.x, creature.y = x, y
                    chunk.creatures[i] = creature
        chunk.frozen_at = None
        self._dirty.add((chunk.cx, chunk.cy))

    def _look(self) -> None:
        """Work out what the player sees, and remember it."""
        left, top = self.player.x - SIGHT, self.player.y - SIGHT
        visible = tcod.map.compute_fov(
            self.window("tiles", left, top, _SIGHT_SIDE, _SIGHT_SIDE),
            (SIGHT, SIGHT),
            radius=SIGHT,
            algorithm=tcod.constants.FOV_SYMMETRIC_SHADOWCAST,
        ).astype(np.uint8)
        self._visible = visible.tobytes()
        for cx, cy, inside, outside in _overlaps(left, top, _SIGHT_SIDE, _SIGHT_SIDE):
            self.chunks[cx, cy].seen_grid[inside] |= visible[outside]
            self._dirty.add((cx, cy))

    # ---- fingerprint ---------------------------------------------------

    def fingerprint(self) -> str:
        """A short value that changes if anything in the state changes.

        Each chunk has its own hash, and the total is their sum, so only chunks
        that changed since the last call are hashed again. The cost stays flat
        however much has been explored. The log is left out: it is how the state
        came about, not part of it.
        """
        for key in self._dirty:
            fresh = _chunk_hash(self.chunks[key])
            self._sum = (self._sum + fresh - self._hashes.get(key, 0)) & _SUM_MASK
            self._hashes[key] = fresh
        self._dirty.clear()
        p = self.player
        rest = (
            self.seed, self.turn, self.rng.state, self.next_id,
            (p.x, p.y, p.hp, p.max_hp), self.last_events, self._sum,
        )
        return blake2b(repr(rest).encode(), digest_size=16).hexdigest()

    def _reset_caches(self) -> None:
        self._active: dict[tuple[int, int], Chunk] = {}
        self._centre: tuple[int, int] | None = None
        self._visible = b""
        self._distances: list[int] | None = None
        self._dirty = set(self.chunks)  # chunks changed since the last fingerprint
        self._hashes: dict[tuple[int, int], int] = {}
        self._sum = 0


def _event(type_: str, seen: bool = True, **details) -> dict:
    """`seen` says whether the player witnessed it."""
    return {"type": type_, **details, "seen": seen}


def _chunk_hash(chunk: Chunk) -> int:
    h = blake2b(chunk.tiles, digest_size=32)
    h.update(chunk.seen)
    creatures = [c.as_list() for c in chunk.creatures_by_id()]
    h.update(repr((chunk.cx, chunk.cy, chunk.frozen_at, creatures)).encode())
    return int.from_bytes(h.digest(), "big")


def _overlaps(x: int, y: int, width: int, height: int):
    """For each chunk a rectangle touches: its position, the slice in it, the slice in the rectangle."""
    for cy in range(y >> _SHIFT, ((y + height - 1) >> _SHIFT) + 1):
        y0, y1 = max(y, cy * CHUNK), min(y + height, (cy + 1) * CHUNK)
        for cx in range(x >> _SHIFT, ((x + width - 1) >> _SHIFT) + 1):
            x0, x1 = max(x, cx * CHUNK), min(x + width, (cx + 1) * CHUNK)
            yield (
                cx, cy,
                (slice(y0 - cy * CHUNK, y1 - cy * CHUNK), slice(x0 - cx * CHUNK, x1 - cx * CHUNK)),
                (slice(y0 - y, y1 - y), slice(x0 - x, x1 - x)),
            )
