"""The game: its whole state, and the only two ways to change it, step and debug."""

from functools import lru_cache
from hashlib import blake2b
from operator import attrgetter

import numpy as np
import tcod.constants
import tcod.map

from . import doing
from .character import BACKGROUNDS, MOST, SKILLS, STATS, USUAL, Character
from .character import begin as begin_as
from .generate import generate
from .kinds import key as name_of
from .rng import Rng, derive
from .rules import (
    ACTIVE_RADIUS,
    CATCH_UP_STEPS,
    CHASE_RANGE,
    CHUNK,
    HIT_PERCENT,
    MENDING,
    PLAYER_DAMAGE,
    QUIET_WAKING,
    SIGHT,
    START,
    THICKET,
    WATCH_RANGE,
)
from .state import DIRECTIONS, FLOOR, PLAYER_ID, PORTAL, WALL, Chunk, Creature, Player, World, cell_index
from .worlds import HOME, SOLID, THIN, Nature, Species, destination, nature

_SHIFT = CHUNK.bit_length() - 1
_INSIDE = CHUNK - 1  # masks a coordinate to its place in the chunk
_BY_ID = attrgetter("id")
_STEPS = tuple(DIRECTIONS.values())
_WANDERING = 2 * len(_STEPS)  # half the time a creature with nothing to do stays put
_BESIDE = tuple(dy * CHUNK + dx for dx, dy in _STEPS)  # the same, as places inside a chunk
_CHASE_SIDE = 2 * CHASE_RANGE + 3  # one extra cell all round, always blocked
_SUM_MASK = (1 << 256) - 1
_WORLD = None  # stands for the world's own record where chunks are named by position


class IllegalAction(ValueError):
    """The action is not possible now. The game has not changed."""


class Game:
    """One run.

    State: seed, turn, rng, player, character, next_id, worlds, world, last_events, log.
    `chunks` are those of the current world, and `nature` says what that world is like.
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
        self.character = Character()
        self.player = Player(*START, self.character.max_hp(), self.character.max_hp())
        self.next_id = PLAYER_ID + 1
        self.worlds: dict[int, World] = {HOME: World(HOME)}  # every world visited
        self._stand_in(self.worlds[HOME])
        self.last_events: list[dict] = []
        self.log: list[tuple | None] = []  # every action and debug command so far
        self._reset_caches()
        self._update_active(self.turn + 1)
        self._look()

    def begin(self, background: str) -> list[dict]:
        """Say who the player was before. Only possible before anything else has happened."""
        if self.log:
            raise IllegalAction("that can only be chosen before the first turn")
        if not isinstance(background, str) or background not in BACKGROUNDS:
            raise IllegalAction(f"no such background: {background!r}; there are {', '.join(BACKGROUNDS)}")
        self.character = begin_as(background)
        self.player.hp = self.player.max_hp = self.character.max_hp()
        self.log.append(("begin", background))
        self.last_events = [_event("begin", background=background)]
        self._look()  # some have better eyes
        return [dict(event) for event in self.last_events]

    # ---- the turn step -------------------------------------------------

    def step(self, action: tuple | None = None) -> list[dict]:
        """Play one turn and return what happened.

        Actions: ("wait",), ("move", direction), ("attack", direction),
        ("enter",) on a portal, and ("respawn",) once dead, which wakes the
        player at the world's gate. With things: ("gather", direction or "here"),
        ("take",), ("drop", item, count), ("eat", item) and ("study", x, y); see
        doing.py. None advances the world with no player
        input, dead or alive.
        """
        if action is not None:
            action = self._checked(action)

        self.turn += 1
        self.log.append(action)
        self.last_events = events = []
        player = self.player
        slowed = False

        match action:
            case ("move", name):
                dx, dy = DIRECTIONS[name]
                x, y = player.x + dx, player.y + dy
                events.append(_event("move", id=PLAYER_ID, start=(player.x, player.y), end=(x, y)))
                self._place_player(x, y, self.turn)
                slowed = self._is_hard_going(x, y)
            case ("attack", name):
                dx, dy = DIRECTIONS[name]
                self._player_attacks(self.creature_at(player.x + dx, player.y + dy))
            case ("enter",):
                self._enter_portal()
            case ("respawn",):
                x, y = self._waking_place()
                player.hp, self.character.mending = player.max_hp, 0
                self._place_player(x, y, self.turn)
                self._scatter()
                events.append(_event("respawn", at=(x, y)))
            case (verb, *_) if verb in doing.VERBS:
                doing.perform(self, action)

        self._world_acts()
        if slowed and player.alive:  # the step takes a second turn
            self.turn += 1
            self._world_acts()
        # Copies, so that a caller who edits them cannot change the game.
        return [dict(event) for event in events]

    def _is_hard_going(self, x: int, y: int) -> bool:
        """Whether a step there takes a second turn, because of the ground or the load. Practice makes that rarer."""
        rough = bool(self.nature.slow) and self.nature.slow[self.tile(x, y)] != 0
        if not rough and doing.load(self) <= self.character.capacity():
            return False
        skill = self.character.level("athletics")
        self.practise("athletics", 1)
        return not (skill and self.rng.below(100) < min(75, 6 * skill))

    # What doing.py and others use to change the state during a step.

    def tell(self, type_: str, **details) -> None:
        self.last_events.append(_event(type_, **details))

    def mark(self, chunk: tuple[int, int]) -> None:
        """The chunk has changed."""
        self._dirty.add(chunk)

    def practise(self, skill: str, amount: int) -> None:
        for what, name, value in self.character.practise(skill, amount):
            self.tell(what, name=name, value=value)
            if name == "endurance":
                self.player.max_hp = self.character.max_hp()
            elif name == "perception":
                self._look()  # one sees further from now on

    def change_tile(self, x: int, y: int, code: int) -> None:
        chunk = (x >> _SHIFT, y >> _SHIFT)
        self.chunks[chunk].tiles[cell_index(x, y)] = code
        self.mark(chunk)
        self._distances = {}
        self._look()

    def _world_acts(self) -> None:
        """Everything but the player's own action."""
        slow, turn, player, kinds = self.nature.slow, self.turn, self.player, self.nature.species
        below = self.rng.below
        # `speed` is actions in two turns, so an odd one gives one more every other turn.
        actions = [range((turn - 1) * speed // 2, turn * speed // 2) for speed in range(5)]
        for creature in self._active_creatures():
            if creature.hp == 0:
                continue  # another creature killed it before its turn came
            species = kinds[creature.kind]
            if turn % species.regen == 0 and creature.hp < species.hp:
                creature.hp += 1
                self._dirty.add((creature.x >> _SHIFT, creature.y >> _SHIFT))
            # Most are far off and unaware. Those cannot notice anything, so they are not asked.
            notices = species.notices
            if creature.alert or (
                -notices <= creature.x - player.x <= notices and -notices <= creature.y - player.y <= notices
            ):
                self._look_out(creature, species)
            idle = not creature.alert and not species.prey
            if idle and species.temper == "ambusher":
                continue
            for number in actions[species.speed]:
                # Wading costs those that walk every other action, however fast they are.
                if slow and (number + creature.id) & 1 and species.movement == "walks":
                    if slow[self.tile(creature.x, creature.y)]:
                        continue
                if not idle:
                    self._creature_acts(creature, species)
                elif (choice := below(_WANDERING)) < len(_STEPS):
                    dx, dy = _STEPS[choice]
                    self._move_creature(creature, species, creature.x + dx, creature.y + dy)
        if player.alive:
            self._feel_the_ground()
        regen = self.nature.regen
        if player.alive and regen and self.turn % regen == 0 and player.hp < player.max_hp:
            player.hp += 1
        character = self.character
        if player.alive and character.mending and self.turn % MENDING == 0:
            character.mending -= 1
            player.hp = min(player.max_hp, player.hp + 1)

    def _feel_the_ground(self) -> None:
        """What the player stands on harms or mends. Having felt it, the player knows it."""
        player = self.player
        code = self.tile(player.x, player.y)
        self.character.felt[self.nature.keys[code]] = 1
        material = self.nature.materials[code]
        at = (player.x, player.y)
        if material.harm:
            player.hp = max(0, player.hp - material.harm)
            self.last_events.append(
                _event("harm", material=material.name, element=material.element, damage=material.harm, at=at)
            )
            if not player.alive:
                self.last_events.append(_event("death", id=PLAYER_ID, at=at, killer=material.name))
        elif material.mend and player.hp < player.max_hp:
            player.hp = min(player.max_hp, player.hp + material.mend)
            self.last_events.append(_event("mend", material=material.name, at=at))

    def legal_actions(self) -> list[tuple]:
        """Every action `step` would accept from the player now."""
        if not self.player.alive:
            return [("respawn",)] if self._waking_place() else []
        actions = [("wait",)]
        if self.tile(self.player.x, self.player.y) == PORTAL:
            actions.append(("enter",))
        for name, (dx, dy) in DIRECTIONS.items():
            x, y = self.player.x + dx, self.player.y + dy
            if self.is_free(x, y):
                actions.append(("move", name))
            elif self.creature_at(x, y):
                actions.append(("attack", name))
        return actions + doing.possible(self)

    def _checked(self, action) -> tuple:
        if not isinstance(action, (tuple, list)) or not action:
            raise IllegalAction(f"not an action: {action!r}")
        action = tuple(action)
        if action == ("respawn",):
            if self.player.alive:
                raise IllegalAction("only the dead can respawn")
            if not self._waking_place():
                raise IllegalAction("there is no free place to wake up in")
            return action
        self._need_living_player()
        if action == ("enter",):
            if self.tile(self.player.x, self.player.y) != PORTAL:
                raise IllegalAction("there is no portal here")
            return action
        if action == ("wait",):
            return action
        if action[0] in doing.VERBS:
            try:
                doing.check(self, action)
            except doing.CannotDo as error:
                raise IllegalAction(str(error)) from None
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
            what = self.nature.materials[self.tile(x, y)].name
            raise IllegalAction(f"the way {name} is blocked by {what}")
        return action

    # ---- debug commands ------------------------------------------------

    def debug(self, *command) -> list[dict]:
        """Change the state directly, for tests. Takes no turn, but is logged like one.

        ("world", number)       to any world, to where the player last was in it
        ("teleport", x, y)      the cell must be walkable, with no creature on it
        ("spawn", kind, x, y)   the cell must be free and near the player
        ("spawn", kind, x, y, hp, alert)   the same, hurt or already hunting
        ("remove", x, y)        take away the creature there; it does not count as a death
        ("tiles", x, y, row)    draw "#" walls and "." floor eastwards from (x, y), near the player
        ("reveal",)             the player knows all chunks nearby
        ("forget",)             the player knows only what is in sight, of the chunks nearby
        ("hp", n)               the player's health
        ("give", item, count)   put something in the pack; an item is "world:code"
        ("stat", name, value)   set a base stat
        ("skill", name, level)  set a skill
        ("die",)                kill the player; creatures ignore the dead, so the world runs undisturbed

        Tiles that change out of sight change in the player's memory too, because
        the game keeps which cells are known, not what they looked like.
        """
        match command:
            case ("world", int(number)):
                self._need_living_player()
                if number == self.world.number:
                    raise IllegalAction(f"this already is world {number}")
                self._travel(number, None, self.turn + 1)
            case ("teleport", int(x), int(y)):
                self._need_living_player()
                self._check_landing(x, y)
                self._place_player(x, y, self.turn + 1)
            case ("spawn", str(kind), int(x), int(y)):
                self._check_spawn(kind, x, y)
                self._add_creature(kind, x, y)
            case ("spawn", str(kind), int(x), int(y), int(hp), int(alert)):
                self._check_spawn(kind, x, y)
                if not 0 < hp <= self.nature.species[kind].hp:
                    raise IllegalAction(f"a {kind}'s hp must be from 1 to {self.nature.species[kind].hp}")
                if not 0 <= alert <= self.nature.species[kind].memory + 1:
                    raise IllegalAction(f"a {kind}'s alert must be from 0 to {self.nature.species[kind].memory + 1}")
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
            case ("give", str(item), int(count)):
                if not doing.is_item(self, item) or count < 1:
                    raise IllegalAction(f"no such item: {item!r}")
                self.character.pack[item] = self.character.pack.get(item, 0) + count
            case ("stat", str(name), int(value)):
                self._need_living_player()
                if name not in STATS or not 1 <= value <= MOST:
                    raise IllegalAction(f"base stats go from 1 to {MOST}: {', '.join(STATS)}")
                self.character.stats[name], self.character.effort[name] = value, 0
                self.player.max_hp = self.character.max_hp()
                self.player.hp = min(self.player.hp, self.player.max_hp)
                self._look()
            case ("skill", str(name), int(level)):
                if name not in SKILLS or not 0 <= level <= 100:
                    raise IllegalAction(f"skills go from 0 to 100: {', '.join(SKILLS)}")
                self.character.practice[name] = 10 * level * level
            case ("die",):
                self._need_living_player()
                self.player.hp = 0
            case _:
                raise IllegalAction(
                    "debug commands are: world N, teleport X Y, spawn KIND X Y [HP ALERT], remove X Y, "
                    "tiles X Y ROW, reveal, forget, hp N, give ITEM N, stat NAME N, skill NAME N, die"
                )
        self.log.append(("debug", *command))
        self.last_events = [_event("debug", command=command)]
        return [dict(event) for event in self.last_events]

    def _check_spawn(self, kind: str, x: int, y: int) -> None:
        if kind not in self.nature.species:
            known = ", ".join(self.nature.species)
            raise IllegalAction(f"no such creature in this world: {kind!r}; it has {known}")
        if not self.is_free(x, y, self.nature.species[kind]):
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
            if self.character.work and self.character.work[:3] == (self.world.number, at, y):
                self.character.work = None  # what was being worked on is gone
        # Walls decide both the ways to the player and what the player sees.
        self._distances = {}
        self._look()

    def _check_landing(self, x: int, y: int) -> None:
        """Refuse a wall or an occupied cell, without generating or thawing anything."""
        key = (x >> _SHIFT, y >> _SHIFT)
        chunk = self.chunks.get(key)
        if chunk is not None:
            tiles, occupied = chunk.tiles, cell_index(x, y) in chunk.creatures
        else:
            tiles, spawns = generate(self.seed, *key, self.world.number)
            occupied = any((x, y) == (sx, sy) for _, sx, sy in spawns)
        code = tiles[cell_index(x, y)]
        if not self.nature.walk[code]:
            raise IllegalAction(f"({x}, {y}) is {self.nature.materials[code].name}")
        if occupied:
            raise IllegalAction(f"a creature stands at ({x}, {y})")

    def _need_living_player(self) -> None:
        if not self.player.alive:
            raise IllegalAction("the player is dead")

    # ---- between worlds ------------------------------------------------

    def _stand_in(self, world: World) -> None:
        self.world = world
        self.nature: Nature = nature(self.seed, world.number)
        self.chunks = world.chunks

    def _enter_portal(self) -> None:
        """The gate leads back to where the player came from; other portals lead somewhere of their own."""
        here = self.world.number, self.player.x, self.player.y
        if here[1:] == START and self.world.came_from:
            number, x, y = self.world.came_from
            self._travel(number, (x, y), self.turn)
        else:
            number = destination(self.seed, *here)
            self._travel(number, START, self.turn)
            self.world.came_from = here
            self._dirty.add(_WORLD)
        self.last_events.append(_event("travel", world=number, name=self.nature.name))

    def _travel(self, number: int, to: tuple[int, int] | None, coming: int) -> None:
        """Leave this world frozen as it is and stand in another. `to` None means where the player last was."""
        for key, chunk in self._active.items():
            chunk.frozen_at = coming
            self._dirty.add(key)
        self.world.left_at = self.player.x, self.player.y
        self._dirty.add(_WORLD)
        self._hash_changes()  # the marks only hold for the current world
        if number not in self.worlds:
            self.worlds[number] = World(number)
        self._stand_in(self.worlds[number])
        self._active, self._centre = {}, None
        self._dirty.add(_WORLD)
        x, y = to or self.world.left_at or START
        self._place_player(*(self._free_near(x, y) or (x, y)), coming)

    def _waking_place(self) -> tuple[int, int] | None:
        return self._free_near(*START) or self._free_near(self.player.x, self.player.y)

    def _scatter(self) -> None:
        """Creatures lost interest while the player lay dead: they forget, and those close by went elsewhere.

        Otherwise the pack that killed the player would do so again at once.
        """
        player = self.player
        for creature in self._active_creatures():
            self._set_alert(creature, 0)
            if max(abs(creature.x - player.x), abs(creature.y - player.y)) >= QUIET_WAKING:
                continue
            species = self.nature.species[creature.kind]
            chunk = self.chunks[creature.x >> _SHIFT, creature.y >> _SHIFT]
            left, top = chunk.cx * CHUNK, chunk.cy * CHUNK
            spots = [
                i for i, code in enumerate(chunk.tiles)
                if species.enters[code] and i not in chunk.creatures
                and max(abs(left + i % CHUNK - player.x), abs(top + i // CHUNK - player.y)) >= QUIET_WAKING
            ]
            if spots and species.movement != "stays":
                i = spots[self.rng.below(len(spots))]
                del chunk.creatures[cell_index(creature.x, creature.y)]
                creature.x, creature.y = left + i % CHUNK, top + i // CHUNK
                chunk.creatures[i] = creature
                self._dirty.add((chunk.cx, chunk.cy))

    def _free_near(self, x: int, y: int) -> tuple[int, int] | None:
        """The nearest cell of the same chunk where the player could stand, whether or not it is frozen."""
        chunk = self.chunks.get((x >> _SHIFT, y >> _SHIFT))
        if chunk is None:
            return x, y  # not generated yet; nothing starts on a gate
        walk, i = self.nature.walk, cell_index(x, y)
        if walk[chunk.tiles[i]] and i not in chunk.creatures:
            return x, y
        column, row = i % CHUNK, i // CHUNK
        spots = [i for i, code in enumerate(chunk.tiles) if walk[code] and i not in chunk.creatures]
        if not spots:
            return None
        i = min(spots, key=lambda i: (max(abs(i % CHUNK - column), abs(i // CHUNK - row)), i))
        return chunk.cx * CHUNK + i % CHUNK, chunk.cy * CHUNK + i // CHUNK

    # ---- reading the world ---------------------------------------------

    def tile(self, x: int, y: int) -> int | None:
        """The tile there, or None if that chunk has not been generated."""
        chunk = self.chunks.get((x >> _SHIFT, y >> _SHIFT))
        return None if chunk is None else chunk.tiles[cell_index(x, y)]

    def creature_at(self, x: int, y: int) -> Creature | None:
        chunk = self.chunks.get((x >> _SHIFT, y >> _SHIFT))
        return None if chunk is None else chunk.creatures.get(cell_index(x, y))

    def is_free(self, x: int, y: int, species: Species | None = None) -> bool:
        """Whether the player, or one of that species, could move there now. Frozen chunks are never free."""
        chunk = self._active.get((x >> _SHIFT, y >> _SHIFT))
        if chunk is None:
            return False
        i = cell_index(x, y)
        player = self.player
        enters = species.enters if species else self.nature.walk
        return (
            enters[chunk.tiles[i]] != 0
            and i not in chunk.creatures
            and not (x == player.x and y == player.y and player.hp > 0)
        )

    def sees(self, x: int, y: int) -> bool:
        """Whether the player can see that cell now."""
        reach, player = self._reach, self.player
        dx, dy = x - player.x, y - player.y
        if not (-reach <= dx <= reach and -reach <= dy <= reach):
            return False
        return self._visible[(dy + reach) * (2 * reach + 1) + dx + reach] != 0

    def in_sight(self) -> np.ndarray:
        """The square around the player that sight can reach, 1 where it does. The player is in its middle."""
        side = 2 * self._reach + 1
        return np.frombuffer(self._visible, np.uint8).reshape(side, side)

    def window(self, layer: str, x: int, y: int, width: int, height: int) -> np.ndarray:
        """A copy of "tiles" or "seen" with (x, y) at its top left. Ungenerated cells are 0."""
        out = np.zeros((height, width), np.uint8)
        left, top, get, tiles = x >> _SHIFT, y >> _SHIFT, self.chunks.get, layer == "tiles"
        columns = _spans(x & _INSIDE, width)
        for cy, rows_in, rows_out in _spans(y & _INSIDE, height):
            for cx, inside, outside in columns:
                chunk = get((left + cx, top + cy))
                if chunk is not None:
                    out[rows_out, outside] = (chunk.tiles_grid if tiles else chunk.seen_grid)[rows_in, inside]
        return out

    # ---- creatures -----------------------------------------------------

    def _active_creatures(self) -> list[Creature]:
        found = [c for chunk in self._active.values() for c in chunk.creatures.values()]
        found.sort(key=_BY_ID)
        return found

    def creatures_within(self, reach: int) -> list[Creature]:
        """Creatures in sight that near, by id."""
        px, py = self.player.x, self.player.y
        found = [
            c
            for cy in range((py - reach) >> _SHIFT, ((py + reach) >> _SHIFT) + 1)
            for cx in range((px - reach) >> _SHIFT, ((px + reach) >> _SHIFT) + 1)
            if (cx, cy) in self._active
            for c in self._active[cx, cy].creatures.values()
            if abs(c.x - px) <= reach and abs(c.y - py) <= reach and self.sees(c.x, c.y)
        ]
        found.sort(key=_BY_ID)
        return found

    def _look_out(self, creature: Creature, species: Species) -> None:
        """Notice or forget the player. Once a turn whatever its speed, because memory is counted in turns."""
        if self.player.alive and self._notices(creature, species):
            if creature.alert == 0:
                self.last_events.append(_event(
                    "notice", id=creature.id, kind=creature.kind, at=(creature.x, creature.y),
                    flees=species.temper == "timid", seen=self.sees(creature.x, creature.y),
                ))
            self._set_alert(creature, species.memory + 1)  # one is used up each turn out of sight
        elif creature.alert:
            self._set_alert(creature, creature.alert - 1 if self.player.alive else 0)

    def _creature_acts(self, creature: Creature, species: Species) -> None:
        if creature.alert:
            respond = self._flee if species.temper == "timid" else self._chase
            if respond(creature, species):
                return
        elif species.prey and self._hunt_prey(creature, species):
            return
        if species.temper == "ambusher":
            return
        choice = self.rng.below(_WANDERING)
        if choice < len(_STEPS):
            dx, dy = _STEPS[choice]
            self._move_creature(creature, species, creature.x + dx, creature.y + dy)

    def _notices(self, creature: Creature, species: Species) -> bool:
        if species.temper == "calm" and not creature.alert:
            return False  # only being attacked rouses it
        away = max(abs(creature.x - self.player.x), abs(creature.y - self.player.y))
        near = away <= species.notices
        if near and species.scent:
            return True
        # Sight is symmetric: a creature sees the player when the player sees it.
        # Once roused, it follows the player with its eyes for some way.
        return (near or (creature.alert > 0 and away <= WATCH_RANGE)) and self.sees(creature.x, creature.y)

    def _set_alert(self, creature: Creature, alert: int) -> None:
        if creature.alert != alert:
            creature.alert = alert
            self._dirty.add((creature.x >> _SHIFT, creature.y >> _SHIFT))

    def _flee(self, creature: Creature, species: Species) -> bool:
        """Step to where the player is furthest. A cornered creature bites."""
        px, py = self.player.x, self.player.y
        best, target = (creature.x - px) ** 2 + (creature.y - py) ** 2, None
        for dx, dy in _STEPS:
            x, y = creature.x + dx, creature.y + dy
            away = (x - px) ** 2 + (y - py) ** 2
            if away > best and self.is_free(x, y, species):
                best, target = away, (x, y)
        if target:
            self._move_creature(creature, species, *target)
        elif self._beside_player(creature):
            self._creature_attacks(creature, species)
        return True

    def _hunt_prey(self, creature: Creature, species: Species) -> bool:
        """Attack a creature beside it that it eats."""
        i = cell_index(creature.x, creature.y)
        if 0 < i % CHUNK < CHUNK - 1 and CHUNK <= i < CHUNK * (CHUNK - 1):
            # Nearly always there is nothing there, and all cells beside it are in its own chunk.
            near = self.chunks[creature.x >> _SHIFT, creature.y >> _SHIFT].creatures
            if not any(i + step in near for step in _BESIDE):
                return False
        for dx, dy in _STEPS:
            x, y = creature.x + dx, creature.y + dy
            other = self.creature_at(x, y)
            if other is not None and other.kind in species.prey and (x >> _SHIFT, y >> _SHIFT) in self._active:
                damage = self._roll_damage(species.damage)
                self._drain(creature, species, min(damage, other.hp))
                self._hurt_creature(other, damage, creature)
                return True
        return False

    def _beside_player(self, creature: Creature) -> bool:
        player = self.player
        return player.alive and max(abs(creature.x - player.x), abs(creature.y - player.y)) == 1

    def _chase(self, creature: Creature, species: Species) -> bool:
        """Attack the player or step closer. False if it knows no way."""
        player = self.player
        if not player.alive:
            return False  # it died earlier this turn
        away = max(abs(creature.x - player.x), abs(creature.y - player.y))
        if away == 1 or (away <= species.reach and self.sees(creature.x, creature.y)):
            self._creature_attacks(creature, species)
            return True
        distance = self._distances_to_player(species.enters)
        left, top = player.x - CHASE_RANGE - 1, player.y - CHASE_RANGE - 1
        column, row = creature.x - left, creature.y - top
        if not (0 < column < _CHASE_SIDE - 1 and 0 < row < _CHASE_SIDE - 1):
            return False
        here = row * _CHASE_SIDE + column
        best = distance[here]
        if best < 0:
            return False
        closer = self._step_closer(creature.x, creature.y, here, distance, species)
        if closer is None:
            # Something is in the way. Step aside, but only to where a closer cell
            # is free; otherwise wait, rather than shuffle to and fro.
            for dx, dy in _STEPS:
                x, y, there = creature.x + dx, creature.y + dy, here + dy * _CHASE_SIDE + dx
                if (
                    distance[there] == best
                    and self.is_free(x, y, species)
                    and self._step_closer(x, y, there, distance, species) is not None
                ):
                    closer = x, y
                    break
        if closer is not None:
            self._move_creature(creature, species, *closer)
        return True

    def _step_closer(self, x: int, y: int, here: int, distance: list[int],
                     species: Species) -> tuple[int, int] | None:
        """A free neighbour of (x, y) that is nearer to the player. `here` is its place in the map."""
        for dx, dy in _STEPS:
            nearer = 0 <= distance[here + dy * _CHASE_SIDE + dx] < distance[here]
            if nearer and self.is_free(x + dx, y + dy, species):
                return x + dx, y + dy
        return None

    def _distances_to_player(self, enters: bytes) -> list[int]:
        """Steps to the player from each cell within CHASE_RANGE, or -1.

        One map is shared by all chasing creatures that can go to the same
        places, and kept until the player moves.
        """
        if enters in self._distances:
            return self._distances[enters]
        inner = _CHASE_SIDE - 2
        grid = np.zeros((_CHASE_SIDE, _CHASE_SIDE), np.uint8)
        grid[1:-1, 1:-1] = np.frombuffer(enters, np.uint8)[
            self.window("tiles", self.player.x - CHASE_RANGE, self.player.y - CHASE_RANGE, inner, inner)
        ]
        open_cells = bytearray(grid.tobytes())
        distance = [-1] * len(open_cells)
        start = (CHASE_RANGE + 1) * (_CHASE_SIDE + 1)
        distance[start] = 0
        open_cells[start] = 0
        offsets = [dy * _CHASE_SIDE + dx for dx, dy in _STEPS]
        edge = [start]
        for steps in range(1, CHASE_RANGE + 1):
            next_edge = []
            for here in edge:
                for offset in offsets:
                    there = here + offset
                    if open_cells[there]:
                        open_cells[there] = 0  # visited
                        distance[there] = steps
                        next_edge.append(there)
            edge = next_edge
        self._distances[enters] = distance
        return distance

    def _move_creature(self, creature: Creature, species: Species, x: int, y: int) -> None:
        # This runs more often than anything else, so it does by hand what `is_free` and `_event` do.
        new = (x >> _SHIFT, y >> _SHIFT)
        chunk, i = self._active.get(new), (y & _INSIDE) * CHUNK + (x & _INSIDE)
        if chunk is None or not species.enters[chunk.tiles[i]] or i in chunk.creatures:
            return
        player, from_x, from_y = self.player, creature.x, creature.y
        if x == player.x and y == player.y and player.hp > 0 or species.movement == "stays":
            return
        self.last_events.append({
            "type": "move", "id": creature.id, "kind": creature.kind, "start": (from_x, from_y), "end": (x, y),
            "seen": self.sees(from_x, from_y) or self.sees(x, y),
        })
        old = (from_x >> _SHIFT, from_y >> _SHIFT)
        del self._active[old].creatures[(from_y & _INSIDE) * CHUNK + (from_x & _INSIDE)]
        creature.x, creature.y = x, y
        chunk.creatures[i] = creature
        self._dirty.add(old)
        if new != old:
            self._dirty.add(new)

    def _add_creature(self, kind: str, x: int, y: int) -> None:
        key = (x >> _SHIFT, y >> _SHIFT)
        creature = Creature(self.next_id, kind, x, y, self.nature.species[kind].hp)
        self.next_id += 1
        self.chunks[key].creatures[cell_index(x, y)] = creature
        self._dirty.add(key)

    # ---- combat --------------------------------------------------------

    def _roll_damage(self, damage: tuple[int, int], better: int = 0) -> int:
        """0 is a miss. `better` is added to the chance to hit."""
        chance = min(95, max(25, HIT_PERCENT + better))
        return self.rng.between(*damage) if self.rng.below(100) < chance else 0

    def _player_attacks(self, target: Creature) -> None:
        character, species = self.character, self.nature.species[target.kind]
        low, high = PLAYER_DAMAGE
        stronger = (character.stats["strength"] - USUAL) // 2
        deft = 2 * (character.stats["agility"] - USUAL)
        damage = (max(1, low + stronger), max(1, high + stronger))
        self._hurt_creature(target, self._roll_damage(damage, deft + 2 * character.level("fighting")))
        self.practise("fighting", 2)
        if target.hp:  # even a calm one minds, and even a miss is noticed
            self._set_alert(target, species.memory + 1)
            doing.meet(self, name_of(species, self.world.number), "beast lore", 1)
        else:
            doing.meet(self, name_of(species, self.world.number), "beast lore", 4, 3)

    def _hurt_creature(self, target: Creature, damage: int, by: Creature | None = None) -> None:
        """`by` is the attacker, or None for the player, who learns of others only what is in sight."""
        target.hp = max(0, target.hp - damage)
        key, at = (target.x >> _SHIFT, target.y >> _SHIFT), (target.x, target.y)
        self._dirty.add(key)
        attacker = {"id": by.id, "kind": by.kind} if by else {"id": PLAYER_ID}
        victim_seen, attacker_seen = self.sees(*at), by is None or self.sees(by.x, by.y)
        self.last_events.append(_event(
            "attack", **attacker, target=target.id, target_kind=target.kind, at=at, damage=damage,
            seen=victim_seen and attacker_seen,
        ))
        if target.hp == 0:
            del self.chunks[key].creatures[cell_index(*at)]
            killer = "you" if by is None else by.kind if attacker_seen else "something unseen"
            self.last_events.append(_event(
                "death", id=target.id, kind=target.kind, at=at, killer=killer, seen=victim_seen,
            ))

    def _creature_attacks(self, creature: Creature, species: Species) -> None:
        player = self.player
        deft = 2 * (self.character.stats["agility"] - USUAL)
        damage = self._roll_damage(species.damage, -deft - 2 * self.character.level("evasion"))
        self._drain(creature, species, min(damage, player.hp))
        player.hp = max(0, player.hp - damage)
        at = player.x, player.y
        away = max(abs(creature.x - player.x), abs(creature.y - player.y))
        self.last_events.append(_event(
            "attack", id=creature.id, kind=creature.kind, target=PLAYER_ID, at=at, damage=damage, far=away > 1,
        ))
        if player.alive:
            self.practise("evasion", 2)
            doing.meet(self, name_of(species, self.world.number), "beast lore", 1)
        else:
            self.last_events.append(_event("death", id=PLAYER_ID, at=at, killer=creature.kind))

    def _drain(self, creature: Creature, species: Species, taken: int) -> None:
        if species.drains and taken:
            creature.hp = min(species.hp, creature.hp + taken)
            self._dirty.add((creature.x >> _SHIFT, creature.y >> _SHIFT))

    # ---- active and frozen chunks --------------------------------------

    # `coming` is the next turn in which creatures act: the current one while the
    # player is moving, the one after it between turns.

    def _place_player(self, x: int, y: int, coming: int) -> None:
        self.player.x, self.player.y = x, y
        self._distances = {}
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
                tiles, spawns = generate(self.seed, *key, self.world.number)
                self.chunks[key] = chunk = Chunk(*key, tiles, world=self.world.number)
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
        rng = Rng(derive(self.nature.key, "thaw", chunk.cx, chunk.cy, start, coming))
        player_at = (self.player.x, self.player.y)
        for creature in chunk.creatures_by_id():
            species = self.nature.species[creature.kind]
            healed = (coming - 1) // species.regen - (start - 1) // species.regen
            creature.hp = min(species.hp, creature.hp + healed)
            if missed:
                creature.alert = 0
            steps = 0 if species.temper == "ambusher" or species.movement == "stays" else min(missed, CATCH_UP_STEPS)
            for _ in range(steps):
                choice = rng.below(_WANDERING)
                if choice >= len(_STEPS):
                    continue
                x, y = creature.x + _STEPS[choice][0], creature.y + _STEPS[choice][1]
                i = cell_index(x, y)
                if (
                    (x >> _SHIFT, y >> _SHIFT) == (chunk.cx, chunk.cy)
                    and species.enters[chunk.tiles[i]]
                    and i not in chunk.creatures
                    and (x, y) != player_at
                ):
                    del chunk.creatures[cell_index(creature.x, creature.y)]
                    creature.x, creature.y = x, y
                    chunk.creatures[i] = creature
        chunk.frozen_at = None
        self._dirty.add((chunk.cx, chunk.cy))

    @property
    def sight(self) -> int:
        """What is nearer than this can be seen: a matter of the world, and of the player's eyes."""
        return min(SIGHT, max(4, self.nature.sight * (70 + 6 * self.character.stats["perception"]) // 100))

    def _look(self) -> None:
        """Work out what the player sees, and remember it."""
        self._reach = reach = self.sight - 1
        left, top, side = self.player.x - reach, self.player.y - reach, 2 * reach + 1
        visible = tcod.map.compute_fov(
            self._clear(left, top, side),
            (reach, reach),
            radius=reach + 1,
            algorithm=tcod.constants.FOV_SYMMETRIC_SHADOWCAST,
        ).astype(np.uint8)
        self._visible = visible.tobytes()
        fresh = visible > self.window("seen", left, top, side, side)
        if not fresh.any():
            return
        # Which chunks that is in: whether there is any in each stretch of columns, and of those in each of rows.
        columns, rows = _spans(left & _INSIDE, side), _spans(top & _INSIDE, side)
        changed = np.logical_or.reduceat(fresh, [outside.start for _, _, outside in columns], axis=1)
        changed = np.logical_or.reduceat(changed, [outside.start for _, _, outside in rows], axis=0).tolist()
        for (cy, rows_in, rows_out), line in zip(rows, changed, strict=True):
            for (cx, inside, outside), new in zip(columns, line, strict=True):
                if new:
                    key = (left >> _SHIFT) + cx, (top >> _SHIFT) + cy
                    self.chunks[key].seen_grid[rows_in, inside] |= visible[rows_out, outside]
                    self._dirty.add(key)

    def _clear(self, left: int, top: int, side: int) -> np.ndarray:
        """Where light passes in that square. A lone tree hides nothing, but a wood does.

        This does not depend on where the player is. So of two cells that light
        passes, each can be seen from the other or neither can. Cells that hide
        things are seen from somewhat further than one sees when standing in them.
        """
        around = self.window("tiles", left - 1, top - 1, side + 2, side + 2)  # one cell more on each side
        cover = np.frombuffer(around.tobytes().translate(self.nature.cover), np.uint8).reshape(side + 2, side + 2)
        within = cover[1:-1, 1:-1]
        if THIN not in self.nature.cover:
            return within == 0
        opaque = (cover != 0).view(np.uint8)
        rows = opaque[:-2] + opaque[1:-1] + opaque[2:]
        near = rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:]  # of the nine cells there and around, so itself too
        return (within != SOLID) & ((within == 0) | (near <= THICKET))

    # ---- fingerprint ---------------------------------------------------

    def fingerprint(self) -> str:
        """A short value that changes if anything in the state changes.

        Each chunk has its own hash, and the total is their sum, so only chunks
        that changed since the last call are hashed again. The cost stays flat
        however much has been explored. The log is left out: it is how the state
        came about, not part of it.
        """
        self._hash_changes()
        p = self.player
        rest = (
            self.seed, self.turn, self.rng.state, self.next_id, self.world.number,
            (p.x, p.y, p.hp, p.max_hp), self.character.as_list(), self.last_events, self._sum,
        )
        return blake2b(repr(rest).encode(), digest_size=16).hexdigest()

    def _hash_changes(self) -> None:
        hashes = self.world.hashes
        for key in self._dirty:
            fresh = _world_hash(self.world) if key is _WORLD else _chunk_hash(self.chunks[key])
            self._sum = (self._sum + fresh - hashes.get(key, 0)) & _SUM_MASK
            hashes[key] = fresh
        self._dirty.clear()

    def _reset_caches(self) -> None:
        self._active: dict[tuple[int, int], Chunk] = {}
        self._centre: tuple[int, int] | None = None
        self._visible, self._reach = b"", 0
        self._distances: dict[bytes, list[int]] = {}  # by where a species can go
        self._sum = 0
        for world in self.worlds.values():
            world.hashes = {}
            if world is not self.world:
                world.hashes = {key: _chunk_hash(chunk) for key, chunk in world.chunks.items()}
                world.hashes[_WORLD] = _world_hash(world)
                self._sum = (self._sum + sum(world.hashes.values())) & _SUM_MASK
        # What changed since the last fingerprint: chunks of the current world, and its record.
        self._dirty = {_WORLD, *self.chunks}


def _event(type_: str, seen: bool = True, **details) -> dict:
    """`seen` says whether the player witnessed it."""
    return {"type": type_, **details, "seen": seen}


def _chunk_hash(chunk: Chunk) -> int:
    h = blake2b(chunk.tiles, digest_size=32)
    h.update(chunk.seen)
    creatures = [c.as_list() for c in chunk.creatures_by_id()]
    h.update(repr((chunk.world, chunk.cx, chunk.cy, chunk.frozen_at, creatures, chunk.piles_in_order())).encode())
    return int.from_bytes(h.digest(), "big")


def _world_hash(world: World) -> int:
    record = world.number, world.came_from, world.left_at
    return int.from_bytes(blake2b(repr(record).encode(), digest_size=32).digest(), "big")


@lru_cache(maxsize=1024)
def _spans(start: int, length: int) -> list[tuple[int, slice, slice]]:
    """A stretch of cells cut up by chunk: how many chunks on, the part of that chunk, the part of the stretch.

    `start` is the place of its first cell in the first chunk.
    """
    found = []
    for chunk in range(((start + length - 1) >> _SHIFT) + 1):
        a, b = max(start, chunk * CHUNK), min(start + length, (chunk + 1) * CHUNK)
        found.append((chunk, slice(a - chunk * CHUNK, b - chunk * CHUNK), slice(a - start, b - start)))
    return found
