"""Exact rules for worlds: travel, their laws, their ground and their creatures. One small scene each."""

import json
from dataclasses import replace

import pytest

from game.core import Game, IllegalAction, copy, load, observe, replay, save
from game.core.fauna import TEMPERS
from game.core.game import _chunk_hash
from game.core.generate import _gates, generate
from game.core.lands import CLIMATES
from game.core.rules import CHUNK, QUIET_WAKING, SIGHT, START
from game.core.state import FLOOR, PORTAL, cell_index
from game.core.worlds import _BASE, GOBLIN, HOME, Material, Species, _finish, destination, nature
from game.testkit import Checker, check
from game.testkit.bots import RandomBot


def place(game: Game) -> tuple[int, int, int]:
    return game.world.number, game.player.x, game.player.y


def portal_away_from_the_gate(seed: int, number: int = HOME) -> tuple[int, int]:
    for cx in range(1, 50):
        tiles, spawns = generate(seed, cx, 0, number)
        at = tiles.find(PORTAL)
        if at >= 0 and (cx * CHUNK + at % CHUNK, at // CHUNK) not in {(x, y) for _, x, y in spawns}:
            return cx * CHUNK + at % CHUNK, at // CHUNK
    raise AssertionError("no portal in 50 chunks")


def go_to_portal(game: Game) -> None:
    """To one away from the gate, with no creature on it."""
    x, y = portal_away_from_the_gate(game.seed, game.world.number)
    chunk = game.chunks.get((x // CHUNK, y // CHUNK))
    if chunk and chunk.creatures.pop(cell_index(x, y), None):  # behind the log's back
        game._dirty.add((chunk.cx, chunk.cy))
    game.debug("teleport", x, y)


def frozen(game: Game, number: int) -> dict:
    """Everything a world holds, as plain data."""
    world = game.worlds[number]
    return {
        key: (bytes(c.tiles), bytes(c.seen), c.frozen_at, [m.as_list() for m in c.creatures_by_id()])
        for key, c in world.chunks.items()
    }


# ---- travel ----------------------------------------------------------------


def test_a_portal_leads_to_a_gate_and_the_gate_leads_back_to_that_portal():
    game = Game(5)
    x, y = portal_away_from_the_gate(5)
    game.debug("teleport", x, y)
    number = destination(5, HOME, x, y)
    events = game.step(("enter",))
    assert place(game) == (number, *START)
    assert {"type": "travel", "world": number, "name": nature(5, number).name, "seen": True} in events
    game.step(("enter",))
    assert place(game) == (HOME, x, y)
    game.step(("enter",))  # and the same portal always leads to the same world
    assert place(game) == (number, *START)


def test_a_chain_of_worlds_leads_back_step_by_step():
    game = Game(5)
    way = [place(game)]
    game.step(("enter",))
    for _ in range(3):
        number = game.world.number
        go_to_portal(game)
        way.append(place(game))
        game.step(("enter",))
        assert game.world.number != number
    for expected in reversed(way):
        game.debug("hp", 20)
        if (game.player.x, game.player.y) != START:
            chunk = game.chunks[0, 0]
            if chunk.creatures.pop(cell_index(*START), None):
                game._dirty.add((0, 0))
            game.debug("teleport", *START)
        game.step(("enter",))
        assert place(game) == expected


def test_a_gate_that_was_not_entered_by_leads_onward():
    game = Game(5)
    game.debug("world", 7)
    assert place(game) == (7, *START) and game.world.came_from is None
    game.step(("enter",))
    assert place(game) == (destination(5, 7, *START), *START)
    game.step(("enter",))
    assert place(game) == (7, *START)


def test_only_a_portal_can_be_entered():
    game = Game(5)
    game.debug("tiles", 17, 16, ".")
    game.step(("move", "e"))
    assert ("enter",) not in game.legal_actions()
    before = game.fingerprint()
    with pytest.raises(IllegalAction, match="no portal"):
        game.step(("enter",))
    assert game.fingerprint() == before


def test_going_to_a_world_by_number_returns_to_where_the_player_was():
    game, spots = Game(5), {}
    for number in (0, 1, 2, 3):
        if number:
            game.debug("world", number)
        game.debug("teleport", *portal_away_from_the_gate(5, number))
        spots[number] = place(game)
    turn = game.turn
    for number in (2, 1, 0, 3, 0, 2):
        game.debug("world", number)
        assert place(game) == spots[number]
    assert game.turn == turn  # and it takes no time


def test_portals_never_lead_home_or_nowhere():
    for x in range(300):
        for number in (0, 1, 999_999):
            assert destination(3, number, x, 0) not in (HOME, number)
    assert len({destination(3, 0, x, 0) for x in range(300)}) == 300


def test_a_world_stays_exactly_as_it_was_left():
    game, bot = Game(5), RandomBot(5)
    game.debug("world", 1)
    for _ in range(40):
        game.debug("hp", 20)
        game.step(next(a for a in [bot(observe(game)), ("wait",)] if a != ("enter",)))
    left = game.turn
    game.debug("world", 2)
    held = frozen(game, 1)
    assert {at for _, _, at, _ in held.values()} == {left + 1}  # it misses the next turn
    for _ in range(60):
        game.debug("hp", 20)
        game.step(None)
    assert frozen(game, 1) == held
    known = game.character.as_list()
    game.debug("world", 1)
    assert game.character.as_list() == known
    assert {key: tiles for key, (tiles, *_) in held.items()} == {k: bytes(c.tiles) for k, c in game.chunks.items()}
    for key, (_, _, _, creatures) in held.items():
        assert sorted(m[0] for m in creatures) == [c.id for c in game.chunks[key].creatures_by_id()]


@pytest.mark.parametrize("missed", [0, 1, 19, 45])
def test_creatures_of_another_world_heal_for_the_time_they_missed(missed):
    game = Game(5)
    game.debug("tiles", 17, 16, "...")
    game.debug("spawn", "goblin", 19, 16, 1, 6)
    game.debug("world", 1)
    for _ in range(missed):
        game.debug("hp", 20)
        game.step(None)
    game.debug("world", HOME)
    creature = max(game.chunks[0, 0].creatures.values(), key=lambda c: c.id)
    assert creature.kind == "goblin" and creature.hp == 1 + missed // 20
    assert creature.alert == (0 if missed else 6)


def test_fingerprints_saves_copies_and_replays_are_exact_across_worlds(tmp_path):
    game, bot, checker = Game(8), RandomBot(8), None
    checker = Checker(game, thorough_every=1)  # rebuilds the game from its state every turn
    for turn in range(180):
        if turn % 30 == 29 and game.player.alive:
            game.debug("world", (turn // 30) % 4 + 10 * (turn > 90))
            assert checker() == []
        action = ("enter",) if ("enter",) in game.legal_actions() and turn % 7 == 0 else bot(observe(game))
        game.step(action)
        assert checker() == []
    assert len(game.worlds) > 6
    save(game, tmp_path / "run.json")
    twins = load(tmp_path / "run.json"), copy(game), replay(8, json.loads(json.dumps(game.log)))
    for twin in twins:
        assert twin.fingerprint() == game.fingerprint()
        assert observe(twin) == observe(game)
    for number in sorted(game.worlds):  # and they go on alike in every world
        for g in (game, *twins):
            if not g.player.alive:
                g.step(("respawn",))
            if g.world.number != number:
                g.debug("world", number)
            g.step(("wait",))
        assert len({g.fingerprint() for g in (game, *twins)}) == 1


@pytest.mark.parametrize("change", [
    lambda w: setattr(w, "came_from", (3, 1, 2)), lambda w: setattr(w, "left_at", (1, 2)),
])
def test_the_fingerprint_covers_what_is_kept_about_a_world(change):
    game = Game(5)
    game.debug("world", 1)
    before = game.fingerprint()
    change(game.world)
    game._dirty.add(None)
    assert game.fingerprint() != before


def test_the_order_of_visiting_does_not_change_worlds():
    def tour(numbers):
        game = Game(6)
        for number in numbers:
            game.debug("world", number)
        return {
            number: [(key, bytes(c.tiles), sorted((m.kind, m.x, m.y, m.hp) for m in c.creatures.values()))
                     for key, c in sorted(game.worlds[number].chunks.items())]
            for number in numbers
        }

    assert tour([1, 2, 3]) == tour([3, 1, 2])


def test_work_does_not_grow_with_the_number_of_worlds(monkeypatch):
    import game.core.game as module

    game = Game(5)
    for number in range(1, 40):
        game.debug("world", number)
    game.fingerprint()
    hashed = []
    monkeypatch.setattr(module, "_chunk_hash", lambda chunk: hashed.append(chunk.world) or _chunk_hash(chunk))
    for _ in range(10):
        game.step(None)
        game.fingerprint()
    assert set(hashed) == {39} and len(hashed) <= 250


# ---- natures ---------------------------------------------------------------


def test_a_nature_is_a_pure_function_of_seed_and_number():
    first = nature(3, 12)
    nature.cache_clear()
    again = nature(3, 12)
    assert first is not again and repr(first) == repr(again) and first.walk == again.walk
    assert repr(nature(4, 12)) != repr(first) != repr(nature(3, 13))


def test_worlds_differ_from_each_other():
    worlds = [nature(3, number) for number in range(1, 101)]
    assert len({w.name for w in worlds}) > 80
    assert {w.climate for w in worlds} == set(CLIMATES) and {w.regen for w in worlds} == {5, 8, 12, 16}
    under = {w.sight for w in worlds if w.climate == "underground"}
    outside = {w.sight for w in worlds if w.climate != "underground"}
    assert under <= set(range(20, 41)) and len(under) > 5
    fog = {sight for sight in outside if sight < 45}  # in some
    assert fog and fog <= set(range(9, 17)) and max(outside) <= SIGHT and len(outside - fog) > 10
    assert sum(w.sight >= 45 for w in worlds) > 60
    assert {s.temper for w in worlds for s in w.species.values()} == set(TEMPERS)
    assert {s.speed for w in worlds for s in w.species.values()} == {1, 2, 3, 4}


def test_home_is_plain():
    home = nature(3, HOME)
    assert (home.sight, home.regen, list(home.species)) == (40, 8, ["goblin"])
    assert not any(m.harm or m.slow or m.mend or m.liquid for m in home.materials)


def test_what_is_generated_stays_within_its_limits():
    for number in range(400):
        world = nature(9, number)
        assert len(world.materials) <= 26  # observe gives each a letter
        assert all(m.glyph.isascii() and m.glyph.isprintable() and m.glyph != " " for m in world.materials)
        assert all(0 <= channel <= 255 for m in world.materials for channel in m.colour)
        glyphs = [s.glyph for s in world.species.values()]
        assert len(set(glyphs)) == len(glyphs) and all(g.isascii() and g.isalpha() for g in glyphs)
        # One name for two grounds that act differently would be a lie.
        acts = {}
        for m in world.materials:
            assert acts.setdefault(m.name, replace(m, colour=(0, 0, 0))) == replace(m, colour=(0, 0, 0)), m.name
        for s in world.species.values():
            assert s.hp > 0 and 0 < s.damage[0] <= s.damage[1] and 1 <= s.speed <= 4 and s.regen > 0
            assert s.reach <= s.notices <= 12 and s.temper in TEMPERS and s.prey <= world.species.keys()
        assert 5 <= world.sight <= SIGHT
        for biome in world.biomes:
            ground, solid = world.materials[biome.ground], world.materials[biome.solid]
            assert ground.walk and not ground.harm and not solid.walk
            assert biome.dwellers and {kind for kind, _ in biome.dwellers} <= world.species.keys()


@pytest.mark.parametrize("first", [1, 101, 201])
def test_every_world_is_connected_by_harmless_ways(first):
    """Hundreds of worlds: the gate and one more chunk each. The checker's own flood does the judging."""
    for number in range(first, first + 100):
        seed, far = number, (number % 7 - 3, 1 + number % 5)
        game = Game.__new__(Game)
        game.seed, game.nature = seed, nature(seed, number)
        from game.core.state import Chunk
        from game.testkit.checker import check_terrain
        game.chunks = {}
        for key in ((0, 0), far):
            tiles, spawns = generate(seed, *key, number)
            assert (tiles, spawns) == generate(seed, *key, number)
            game.chunks[key] = Chunk(*key, tiles)
            assert check_terrain(game, key, set()) == [], number
            cells = [(x, y) for _, x, y in spawns]
            assert len(set(cells)) == len(cells)
            for kind, x, y in spawns:
                assert (x // CHUNK, y // CHUNK) == key
                assert game.nature.species[kind].enters[tiles[cell_index(x, y)]]
        assert game.tile(*START) == PORTAL


def test_a_way_without_harm_runs_through_every_gate_of_neighbouring_chunks():
    world = nature(1, 1)
    west, east, north, south = _gates(world.key, 0, 0)
    assert (0, east[1]) == _gates(world.key, 1, 0)[0] and (south[0], 0) == _gates(world.key, 0, 1)[2]


# ---- a scene in a made-up world --------------------------------------------

BEAST = Species("beast", "b", (0, 0, 0), "a beast", hp=50, damage=(1, 1), regen=1000, memory=5)
PREY = replace(BEAST, name="prey", glyph="p", hp=9, temper="calm")
FIRE = Material("fire", "^", (0, 0, 0), harm=2, element="heat")
MUD = Material("mud", ";", (0, 0, 0), slow=True)
BALM = Material("balm", ":", (0, 0, 0), mend=1)
REEDS = Material("reeds", '"', (0, 0, 0), see=False, form="tall grass")
POND = Material("pond", "~", (0, 0, 0), walk=False, liquid=True)
ROCK = Material("rock", "#", (0, 0, 0), walk=False, see=False)
EXTRA = (FIRE, MUD, BALM, REEDS, POND, ROCK)
CODES = {".": FLOOR} | {m.glyph: len(_BASE) + i for i, m in enumerate(EXTRA)}


def scene(drawing: str = "", *species: Species, at=(16, 16), sight=SIGHT, regen=0, under=".") -> Game:
    """One open chunk of a world with exactly these species. Never replayed, because no seed leads to it.

    The rows of the drawing start at (10, 10). A letter is a creature, b beast or p prey,
    and stands on `under`.
    """
    game = Game(1)
    for chunk in game.chunks.values():
        chunk.creatures.clear()
    kinds = {s.name: s for s in (*(species or (BEAST,)), GOBLIN)}  # goblins live in the chunks around
    game.nature = _finish(replace(game.nature, materials=_BASE + EXTRA, species=kinds, sight=sight, regen=regen))
    tiles = game.chunks[0, 0].tiles_grid
    tiles[:] = FLOOR
    found = []
    for y, row in enumerate(drawing.split(), 10):
        for x, glyph in enumerate(row, 10):
            if glyph.isalpha():
                found.append((next(s.name for s in kinds.values() if s.glyph == glyph), x, y))
            tiles[y, x] = CODES[under if glyph.isalpha() else glyph]
    game._dirty.update(game.chunks)
    game.debug("teleport", 1, 1)
    game.debug("teleport", *at)
    for kind, x, y in found:
        game.debug("spawn", kind, x, y)
    return game


def beast(game: Game, kind: str = "beast"):
    return next(c for c in game._active_creatures() if c.kind == kind)


def away(game: Game, creature) -> int:
    return max(abs(creature.x - game.player.x), abs(creature.y - game.player.y))


def kinds_of(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


# ---- ground ----------------------------------------------------------------


def test_harmful_ground_hurts_every_turn_and_can_kill():
    game = scene("^^^", at=(9, 10))
    assert game.step(("move", "e"))[-1] == {
        "type": "harm", "material": "fire", "element": "heat", "damage": 2, "at": (10, 10), "seen": True,
    }
    assert game.player.hp == 18
    game.step(("wait",))
    assert game.player.hp == 16
    game.debug("hp", 1)
    assert game.step(("wait",))[-1] == {"type": "death", "id": 0, "at": (10, 10), "killer": "fire", "seen": True}
    assert game.player.hp == 0
    assert game.step(None) == []


def test_mending_ground_heals_up_to_full_health():
    game = scene(":", at=(10, 10))
    game.debug("hp", 18)
    events = [game.step(("wait",)) for _ in range(4)]
    assert game.player.hp == 20
    assert [kinds_of(e) for e in events] == [["mend"], ["mend"], [], []]


def test_a_step_onto_slow_ground_takes_two_turns_and_a_step_off_it_one():
    game = scene(";;", at=(9, 10))
    turns = []
    for action in (("move", "e"), ("move", "e"), ("wait",), ("move", "e")):
        before = game.turn
        game.step(action)
        turns.append(game.turn - before)
    assert turns == [2, 2, 1, 1]


def test_the_second_turn_of_a_slow_step_is_a_whole_turn():
    # Whoever stands beside the player gets two attacks, and healing falls due on either turn.
    game = scene(";b", at=(9, 10), regen=2)
    game.debug("hp", 10)
    beast(game).alert = 5
    events = game.step(("move", "e"))
    assert kinds_of(events) == ["move", "attack", "attack"]
    assert game.player.hp == 10 - sum(e.get("damage", 0) for e in events) + 1


def test_a_player_killed_in_the_first_turn_of_a_slow_step_does_not_take_the_second():
    game = scene(";", at=(9, 10))
    game.nature = _finish(replace(game.nature, materials=_BASE + (replace(FIRE, slow=True, harm=99), *EXTRA[1:])))
    game.chunks[0, 0].tiles_grid[10, 10] = len(_BASE)
    assert kinds_of(game.step(("move", "e"))) == ["move", "harm", "death"]
    assert game.turn == 1


def test_the_player_learns_what_ground_does_by_standing_on_it():
    game = scene("^;:.", at=(9, 10))

    def effects():
        return {m["name"]: m["effect"] for m in observe(game)["materials"].values()}

    assert {effects()[name] for name in ("fire", "mud", "balm", "cave floor")} == {None}
    game.step(("move", "e"))
    assert effects()["fire"] == "harms (heat)" and effects()["mud"] is None
    game.step(("move", "e"))
    assert effects()["mud"] == "slows" and effects()["balm"] is None
    game.step(("move", "e"))  # even at full health
    game.step(("move", "e"))
    assert effects()["balm"] == "mends" and effects()["cave floor"] == ""


def test_what_is_felt_of_a_thing_belongs_to_its_world_unless_the_thing_is_the_same_everywhere():
    game = Game(5)
    game.step(("wait",))
    assert list(game.character.felt) == ["0:portal"]
    game.debug("world", 1)
    assert observe(game)["materials"]["C"]["effect"] is None  # another portal
    game.debug("world", 0)
    assert observe(game)["materials"]["C"]["effect"] == ""


# ---- laws ------------------------------------------------------------------


@pytest.mark.parametrize("sight", [4, 5, 8, 30])
def test_a_world_has_its_own_sight_and_creatures_share_it(sight):
    game = scene("", sight=sight, at=(1, 16))  # what is nearer than that is in sight
    assert game.sees(1 + sight - 1, 16) and not game.sees(1 + sight, 16)
    for distance in (sight - 1, sight):
        game = scene("", replace(BEAST, notices=SIGHT), sight=sight, at=(1, 16))
        game.debug("spawn", "beast", 1 + distance, 16)
        noticed = any(e["type"] == "notice" for e in game.step(("wait",)))
        assert noticed == (distance < sight)


def test_a_creature_in_plain_view_may_be_too_far_off_to_notice():
    game = scene("", replace(BEAST, notices=6, temper="ambusher"), at=(5, 16))
    game.debug("spawn", "beast", 5 + 8, 16)
    assert observe(game)["creatures"] and "notice" not in kinds_of(game.step(("wait",)))
    # But once roused it follows the player with its eyes, as far as they reach.
    beast(game).alert = 2
    game.debug("teleport", 1, 16)
    game.step(None)
    assert beast(game).alert == BEAST.memory + 1


def test_a_roused_creature_smells_no_further_than_before():
    walled = "\n".join(["#############", "#...........#", "#############"])
    for distance, noticed in ((7, True), (8, False)):
        game = scene(walled, replace(BEAST, scent=True, notices=7, speed=1), at=(9, 11))
        game.debug("spawn", "beast", 9 + distance, 11, 50, 3)
        assert not game.sees(9 + distance, 11)
        game.step(("wait",))
        assert (beast(game).alert > 3) == noticed


@pytest.mark.parametrize("regen, healed", [(0, 0), (3, 4), (12, 1)])
def test_a_world_has_its_own_healing(regen, healed):
    game = scene("", regen=regen)
    game.debug("hp", 5)
    for _ in range(12):
        game.step(("wait",))
    assert game.player.hp == 5 + healed


def test_what_grows_high_hides_what_is_behind_it():
    game = scene('"""""\n"""""\n""b""', replace(BEAST, temper="ambusher"), at=(12, 8))
    assert observe(game)["creatures"] == []
    assert not any(e["type"] == "notice" for _ in range(5) for e in game.step(("wait",)))
    game.debug("teleport", 12, 11)  # in the reeds, beside it
    assert [c["kind"] for c in observe(game)["creatures"]] == ["beast"]


# ---- waking up -------------------------------------------------------------


def test_the_dead_wake_at_the_gate_of_the_same_world_in_full_health():
    game = Game(5)
    game.debug("world", 1)
    game.debug("teleport", *portal_away_from_the_gate(5, 1))
    game.debug("die")
    assert game.legal_actions() == [("respawn",)] == observe(game)["legal_actions"]
    turn, events = game.turn, game.step(("respawn",))
    assert place(game) == (1, *START) and game.player.hp == 20 and game.turn == turn + 1
    assert events[0] == {"type": "respawn", "at": START, "seen": True}
    assert check(game, thorough=True) == []


def test_what_killed_the_player_has_gone_elsewhere_on_waking():
    game = Game(1)
    for x, y in ((15, 15), (17, 17), (16, 17), (15, 17)):
        if game.is_free(x, y):
            game.debug("spawn", "goblin", x, y)
    pack = {c.id for c in game.chunks[0, 0].creatures.values()}
    game.step(None)
    game.debug("die")
    game.step(("respawn",))
    left = {c.id: c for c in game.chunks[0, 0].creatures.values()}
    assert len(left) > 1 and left.keys() == pack  # none is lost
    # They may have taken a step since, but no more.
    assert all(max(abs(c.x - 16), abs(c.y - 16)) >= QUIET_WAKING - 1 for c in left.values())
    assert check(game, thorough=True) == []


def test_every_species_of_a_world_has_a_home_and_swimmers_have_water():
    for number in range(1, 200):
        world = nature(3, number)
        homes = {name for biome in world.biomes for name, _ in biome.dwellers}
        swimmers = {name for name, s in world.species.items() if s.movement == "swims"}
        assert swimmers == set(world.swimmers) and not homes & swimmers
        assert homes | swimmers == world.species.keys() - {"goblin"}
        assert not swimmers or world.deep
        # A liquid belongs to low land or to rivers, so where it has a name it also lies somewhere.
        assert bool(world.deep) == bool(world.shallow) == bool(world.shore) == bool(world.sea or world.river)
        assert [m.liquid for m in world.materials].count(True) == (2 if world.deep else 0)


def test_a_rooted_creature_strikes_but_never_moves():
    number, vine = next((n, s) for n in range(1, 200) for s in nature(1, n).species.values() if s.movement == "stays")
    game = Game(1)
    game.debug("world", number)
    x, y = next((x, y) for x in (15, 16, 17) for y in (15, 16, 17) if game.is_free(x, y, vine))
    game.debug("spawn", vine.name, x, y)
    hits = 0
    for _ in range(60):
        game.debug("hp", 20)
        hits += sum(e["type"] == "attack" and e["target"] == 0 for e in game.step(None))
        assert game.creature_at(x, y) is not None
    assert hits


def test_the_dead_wake_beside_the_gate_if_something_stands_on_it():
    game = scene("", at=(25, 25))
    game.debug("spawn", "beast", *START)
    game.debug("die")
    game.step(("respawn",))
    assert away(game, beast(game)) >= QUIET_WAKING - 2  # and it has wandered off
    assert max(abs(game.player.x - 16), abs(game.player.y - 16)) == 1


# ---- tempers ---------------------------------------------------------------


def roused(temper: str, distance: int, turns: int = 1, **more) -> tuple[Game, list[dict]]:
    game = scene("", replace(BEAST, temper=temper, **more), at=(10, 16))
    game.debug("spawn", "beast", 10 + distance, 16)
    return game, [e for _ in range(turns) for e in game.step(("wait",))]


def test_a_hunter_attacks_on_sight():
    game, events = roused("hunter", 6, turns=6)
    assert kinds_of(events) == ["notice", *["move"] * 5, "attack"]


def test_a_guard_attacks_only_those_who_come_close():
    game, events = roused("guard", 5, notices=4)
    assert "notice" not in kinds_of(events)
    game, events = roused("guard", 4, notices=4)
    assert kinds_of(events) == ["notice", "move"] and away(game, beast(game)) == 3


def test_an_ambusher_keeps_still_until_something_is_near():
    game, events = roused("ambusher", 3, turns=30, notices=2)
    assert events == []
    game.step(("move", "e"))
    assert beast(game).alert and game.last_events[1]["type"] == "notice"


def test_a_calm_one_minds_only_being_attacked():
    game, events = roused("calm", 1, turns=20)
    assert not {"notice", "attack"} & set(kinds_of(events))
    creature = beast(game)
    game.debug("teleport", 5, 16)
    game.debug("remove", creature.x, creature.y)
    game.debug("spawn", "beast", 6, 16)
    events = game.step(("attack", "e"))  # it strikes back at once, whether or not it was hit
    assert [(e["type"], e["id"] == 0) for e in events] == [("attack", True), ("attack", False)]


def test_a_timid_one_flees_and_bites_only_when_cornered():
    game, events = roused("timid", 3, turns=3)
    assert events[0]["type"] == "notice" and events[0]["flees"]
    assert away(game, beast(game)) == 6 and "attack" not in kinds_of(events)
    assert observe(game)["creatures"][0]["mood"] == "fleeing"
    # In a dead end.
    game = scene("""
        ####
        #b..
        ####
    """, replace(BEAST, temper="timid"), at=(12, 11))
    assert kinds_of(game.step(("wait",))) == ["notice", "attack"]


def test_scent_needs_no_sight_and_reaches_only_so_far():
    walled = "\n".join(["######", "#...b#", "######"])
    for scent, notices, noticed in ((False, 9, False), (True, 9, True), (True, 7, False)):
        game = scene(walled, replace(BEAST, scent=scent, notices=notices), at=(6, 11))
        assert not game.sees(14, 11)
        events = game.step(("wait",))
        assert ("notice" in kinds_of(events)) == noticed
        assert "notice" not in kinds_of(observe(game)["events"])  # the player is not told


# ---- speed -----------------------------------------------------------------


@pytest.mark.parametrize("speed, steps", [(1, [0, 1, 0]), (2, [1, 1, 1]), (3, [1, 2, 1]), (4, [2, 2, 2])])
def test_a_creature_acts_as_often_as_its_speed_says(speed, steps):
    game = scene("", replace(BEAST, speed=speed), at=(16, 16))
    game.debug("spawn", "beast", 23, 16)
    assert [kinds_of(game.step(("wait",))).count("move") for _ in range(3)] == steps


@pytest.mark.parametrize("speed", [1, 2, 3, 4])
def test_wading_costs_every_other_action_whatever_the_speed_or_number(speed):
    for skipped in range(2):  # one creature with an even number, one with an odd one
        game = scene("", replace(BEAST, speed=speed), at=(9, 11))
        game.chunks[0, 0].tiles_grid[:] = CODES[";"]
        game.next_id += skipped
        game.debug("spawn", "beast", 16, 11)
        moves = sum(kinds_of(game.step(("wait",))).count("move") for _ in range(8))
        assert moves == min(speed * 2, 6), beast(game).id  # after 6 it is beside the player


def test_only_those_on_foot_wade():
    game = scene("", replace(BEAST, movement="flies"), at=(9, 11))
    game.chunks[0, 0].tiles_grid[:] = CODES[";"]
    game.debug("spawn", "beast", 16, 11)
    assert [kinds_of(game.step(("wait",))).count("move") for _ in range(6)] == [1] * 6


@pytest.mark.parametrize("speed", [1, 2, 3, 4])
def test_memory_is_counted_in_turns_whatever_the_speed(speed):
    game = scene("", replace(BEAST, speed=speed, memory=6), at=(16, 16))
    game.debug("spawn", "beast", 22, 16)
    game.step(("wait",))
    creature = beast(game)
    assert creature.alert == 7
    game.debug("teleport", *next((x, y) for x in range(45, 60) for y in range(32) if game.is_free(x, y)))
    alerts = []
    for _ in range(7):
        game.step(None)
        alerts.append(creature.alert)
    assert alerts == [6, 5, 4, 3, 2, 1, 0]


# ---- fighting --------------------------------------------------------------


@pytest.mark.parametrize("reach", [1, 3, 5])
def test_a_creature_attacks_from_as_far_as_it_reaches(reach):
    for distance in (reach, reach + 1):
        game = scene("", replace(BEAST, reach=reach))
        game.debug("spawn", "beast", 16 + distance, 16)
        events = game.step(("wait",))
        assert ("attack" in kinds_of(events)) == (distance == reach)
        if distance == reach:
            assert events[-1]["far"] == (reach > 1)


def test_nothing_shoots_through_a_wall():
    game = scene("....#....", replace(BEAST, reach=6, scent=True), at=(12, 10))
    game.debug("spawn", "beast", 16, 10)
    assert "attack" not in kinds_of(game.step(("wait",)))


def test_a_draining_creature_heals_by_what_it_deals():
    game = scene("b", replace(BEAST, drains=True, damage=(3, 3)), at=(11, 10))
    beast(game).hp = 40
    dealt = 0
    for _ in range(6):
        game.debug("hp", 20)
        dealt += sum(e["damage"] for e in game.step(("wait",)) if e["type"] == "attack")
    assert dealt and beast(game).hp == min(50, 40 + dealt)
    # It cannot take more than there is.
    beast(game).hp = 40
    while game.player.alive:
        game.debug("hp", 1)
        game.step(("wait",))
    assert beast(game).hp == 41


def test_a_predator_attacks_its_prey_and_the_player_may_watch():
    hunter = replace(BEAST, temper="ambusher", notices=1, prey=frozenset({"prey"}), damage=(9, 9))
    game = scene("bp", hunter, replace(PREY, speed=1), at=(14, 10))
    events = []
    while not any(e["type"] == "death" for e in events) and game.turn < 60:
        events = game.step(("wait",))
        near = away(game, beast(game)) and any(c.kind == "prey" for c in game._active_creatures())
        if near:  # it wanders off, so put it back
            c = beast(game, "prey")
            game.debug("remove", c.x, c.y)
            game.debug("spawn", "prey", 11, 10)
    death = events[-1]
    assert (death["kind"], death["killer"], death["seen"]) == ("prey", "beast", True)
    assert {"type": "attack", "id": beast(game).id, "kind": "beast", "target": death["id"], "target_kind": "prey",
            "at": (11, 10), "damage": 9, "seen": True} in events
    assert all(c.kind != "prey" for c in game._active_creatures())
    assert game.player.hp == 20


def test_a_creature_killed_before_its_turn_does_not_act():
    hunter = replace(BEAST, temper="ambusher", notices=1, prey=frozenset({"prey"}), damage=(9, 9))
    killed = 0
    for luck in range(12):
        game = scene("bp", hunter, replace(PREY, temper="hunter", scent=True), at=(12, 10))
        game.rng.state = luck
        beast(game, "prey").alert = 5
        events = game.step(("wait",))
        killed += any(e["type"] == "death" for e in events)
        # The beast has the lower number, so it acts first. Only prey that lives bites the player.
        bites = [e for e in events if e["type"] == "attack" and e["kind"] == "prey"]
        assert bool(bites) != any(e["type"] == "death" for e in events)
    assert 0 < killed < 12


def test_the_player_is_told_nothing_of_an_attacker_out_of_sight():
    # The prey stands in sight. What bites it does not.
    hunter = replace(BEAST, temper="ambusher", notices=1, prey=frozenset({"prey"}), damage=(9, 9))
    game = scene("""
        ......
        #####.
        p#....
        b#....
    """, hunter, replace(PREY, temper="ambusher", notices=1), at=(9, 6), sight=8)
    prey, hidden = beast(game, "prey"), beast(game)
    spot = next((x, y) for x in range(5, 25) for y in range(3, 25)
                if game.is_free(x, y) and _sees_only(game, (x, y), (prey.x, prey.y), (hidden.x, hidden.y)))
    game.debug("teleport", *spot)
    told = []
    while game.creature_at(prey.x, prey.y):
        game.step(("wait",))
        told += observe(game)["events"]
    assert told == [{"type": "death", "id": prey.id, "kind": "prey", "at": (prey.x, prey.y),
                     "killer": "something unseen"}]


def _sees_only(game: Game, spot, wanted, hidden) -> bool:
    game.debug("teleport", *spot)
    return game.sees(*wanted) and not game.sees(*hidden) and max(abs(spot[0] - hidden[0]), abs(spot[1] - hidden[1])) > 1


# ---- where creatures go ----------------------------------------------------


def runs(game: Game, turns: int = 80) -> set[int]:
    """The tile codes that the beast stands on in that time."""
    creature, codes = beast(game), set()
    for _ in range(turns):
        game.debug("hp", 20)
        game.step(("wait",))
        codes.add(game.tile(creature.x, creature.y))
    return codes


def test_a_swimmer_never_leaves_the_water():
    pool = "~~~~\n~b~~\n~~~~"
    game = scene(pool, replace(BEAST, movement="swims"), at=(14, 11), under="~")
    assert runs(game) == {CODES["~"]}
    assert away(game, beast(game)) == 1  # it comes as near as the shore
    game.debug("teleport", 17, 11)
    assert runs(game) == {CODES["~"]}


def test_a_burrower_goes_through_rock_but_not_through_water():
    row = "b####"
    game = scene(f"#####\n{row}\n#####", replace(BEAST, movement="burrows", scent=True), at=(17, 11))
    runs(game, 7)
    assert away(game, beast(game)) == 1
    game = scene("~~~~~\n~b.~~\n~~~~~", replace(BEAST, movement="burrows", scent=True), at=(17, 11))
    assert runs(game) == {FLOOR}


def test_a_flier_crosses_water_and_fire_but_not_rock():
    game = scene("b~~^^.\n######", replace(BEAST, movement="flies"), at=(16, 10))
    runs(game, 6)
    assert away(game, beast(game)) == 1
    game = scene("####\n#b.#\n####", replace(BEAST, movement="flies", scent=True), at=(17, 11))
    assert runs(game) == {FLOOR}


@pytest.mark.parametrize("immune, crosses", [((), False), (("cold",), False), (("heat",), True)])
def test_a_walker_avoids_harm_unless_it_is_immune(immune, crosses):
    # A cell shut in by fire.
    game = scene("^^^^\n^b.^\n^^^^", replace(BEAST, immune=frozenset(immune)), at=(17, 11))
    codes = runs(game)
    assert (CODES["^"] in codes) == crosses
    assert (away(game, beast(game)) == 1) == crosses


def test_a_walker_goes_round_harm_to_reach_the_player():
    game = scene("""
        #######
        #b^^..#
        #.##..#
        #.....#
        #######
    """, at=(15, 11))
    assert CODES["^"] not in runs(game, 12)
    assert away(game, beast(game)) == 1


# ---- what the player is shown ----------------------------------------------


def words(value) -> set[str]:
    """Every key and every word of text in a view."""
    if isinstance(value, dict):
        return set(value) | {w for v in value.values() for w in words(v)}
    if isinstance(value, (list, tuple)):
        return {w for v in value for w in words(v)}
    return set(value.split()) if isinstance(value, str) else set()


def test_a_view_tells_nothing_about_the_nature_of_a_world():
    for number in range(1, 30):
        game = Game(4)
        game.debug("world", number)
        shown = {k: v for k, v in observe(game).items() if k not in ("map", "materials")}
        assert not words(shown) & {
            "temper", "prey", "immune", "speed", "notices", "scent", "reach", "drains", "damage", "memory", "regen",
            "harm", "slow", "mend", "element", "species", "came_from", *TEMPERS,
        }
        for ground in observe(game)["materials"].values():
            assert set(ground) == {"name", "glyph", "colour", "accent", "form", "walk", "see", "look", "effect",
                                   "facts", "known", "field", "craft"}
            assert ground["effect"] is None and ground["facts"] == []
            assert ground["known"] == ("strange to you" if ground["field"] else "")
        for creature in observe(game)["creatures"]:
            assert creature["facts"] == [] and creature["known"] == "strange to you"


def test_what_is_hidden_does_not_change_the_view():
    game = Game(4)
    game.debug("world", 3)
    view = observe(game)
    hidden = [c for c in game._active_creatures() if not game.sees(c.x, c.y)]
    assert hidden
    for creature in hidden:
        creature.hp, creature.alert = 1, 3
    for chunk in game.chunks.values():  # ground the player has not seen
        chunk.tiles_grid[chunk.seen_grid == 0] = FLOOR
    assert observe(game) == view


def test_the_letters_of_the_map_agree_with_its_glyphs():
    for number in range(20):
        game = Game(4)
        if number:
            game.debug("world", number)
        view = observe(game)
        game.debug("reveal")
        for shown in (view, observe(game)):
            left, top = shown["map"]["left"], shown["map"]["top"]
            for y, (row, tiles) in enumerate(zip(shown["map"]["rows"], shown["map"]["tiles"], strict=True), top):
                for x, (glyph, letter) in enumerate(zip(row, tiles, strict=True), left):
                    if letter == " ":
                        assert glyph == " "
                        continue
                    ground = shown["materials"][letter.upper()]
                    assert letter.isupper() == game.sees(x, y)
                    assert ground["name"] == game.nature.materials[game.tile(x, y)].name
                    assert glyph == ground["glyph"] or (glyph == "," and ground["glyph"] == "." and letter.islower())
