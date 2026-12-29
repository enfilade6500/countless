"""Exact rules, one small scene each.

These pin down behaviour that the regression replays would also notice, so that
accepting new recordings can never hide a mistake here.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from game.agent.cli import main, play_plan
from game.agent.view import describe_all, parse_action
from game.core import Game, IllegalAction, copy, load, observe, save
from game.core.generate import _gates, generate
from game.core.rng import Rng
from game.core.rules import CATCH_UP_STEPS, KINDS, PLAYER_DAMAGE, PLAYER_REGEN, SAFE_START, SIGHT, START
from game.core.state import FLOOR, WALL, cell_index
from game.core.worlds import HOME, nature
from game.testkit.bots import WalkerBot


def arena(*goblins, at=(16, 16), sight=None) -> Game:
    """Chunk (0, 0) as one open floor, holding only these goblins. Never replayed."""
    game = Game(1)
    if sight:
        game.nature = replace(game.nature, sight=sight)
    for chunk in game.chunks.values():
        chunk.creatures.clear()
    game.chunks[0, 0].tiles_grid[:] = FLOOR
    game._dirty.update(game.chunks)
    game.debug("teleport", *at)
    for x, y in goblins:
        game.debug("spawn", "goblin", x, y)
    return game


def goblins(game: Game) -> list:
    return [c for chunk in game.chunks.values() for c in chunk.creatures_by_id()]


# ---- fingerprint and save --------------------------------------------------


def test_spawn_notice_and_healing_reach_the_fingerprint():
    # copy() refuses a state whose incremental fingerprint is stale.
    game = arena()
    game.fingerprint()
    game.debug("spawn", "goblin", 17, 16)
    copy(game)
    game.step(("wait",))  # it notices and attacks without moving
    copy(game)
    game = arena((30, 30), at=(2, 2))
    for _ in range(400):  # it often heals on a turn in which it stays put
        goblins(game)[0].hp = 1
        game._dirty.update(game.chunks)
        game.fingerprint()
        game.step(("wait",))
        copy(game)


@pytest.mark.parametrize("field", ["id", "kind", "x", "y", "hp", "alert", "next_id"])
def test_the_fingerprint_covers_every_creature_field_and_next_id(field):
    game = arena((20, 20))
    before = game.fingerprint()
    target = game if field == "next_id" else goblins(game)[0]
    value = getattr(target, field)
    setattr(target, field, value + ("x" if field == "kind" else 1))
    game._dirty.update(game.chunks)
    assert game.fingerprint() != before


def test_a_copy_keeps_alertness_and_the_next_id():
    game = arena((20, 16), (17, 16))
    game.step(("wait",))
    while ("attack", "e") in game.legal_actions() and len(goblins(game)) == 2:
        game.debug("hp", 20)
        game.step(("attack", "e"))
    twin = copy(game)
    assert any(c.alert for c in goblins(game))
    assert goblins(twin) == goblins(game)
    chunk = game.chunks[0, 0]
    chunk.creatures.clear()  # the newest creature is gone; its id must not be used again
    game._dirty.add((0, 0))
    assert copy(game).next_id == game.next_id


def test_the_order_creatures_entered_a_chunk_is_not_state():
    a, b = arena((20, 20), (22, 22)), arena((20, 20), (22, 22))
    chunk = b.chunks[0, 0]
    chunk.creatures = dict(reversed(chunk.creatures.items()))
    assert a.fingerprint() == b.fingerprint()


def test_a_crash_while_saving_keeps_the_old_save(tmp_path, monkeypatch):
    path, game = tmp_path / "run.json", Game(1)
    save(game, path)

    def crash(self, text, **_):
        with open(self, "w") as file:
            file.write(text[:50])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", crash)
    game.step(("wait",))
    with pytest.raises(OSError, match="disk full"):
        save(game, path)
    assert load(path).turn == 0


# ---- cost ------------------------------------------------------------------


def test_a_turn_never_scans_the_explored_world():
    class NoScan(dict):
        def _refuse(self):
            raise AssertionError("scanned every chunk")

        __iter__ = keys = values = items = _refuse

    game, choose = Game(9), WalkerBot(9)
    game.chunks = game.world.chunks = NoScan(game.chunks)
    for _ in range(150):
        game.step(choose(observe(game)))
        game.fingerprint()


# ---- time ------------------------------------------------------------------


def test_health_returns_on_exact_turns_even_while_walking():
    game = arena()
    game.debug("hp", 10)
    healed = []
    for i in range(3 * PLAYER_REGEN):
        before = game.player.hp
        game.step(("move", "ew"[i % 2]))
        if game.player.hp != before:
            healed.append((game.turn, game.player.hp - before))
    assert healed == [(PLAYER_REGEN * n, 1) for n in (1, 2, 3)]


@pytest.mark.parametrize("away", [False, True])
def test_creatures_heal_on_the_same_turns_active_or_frozen(away):
    regen = KINDS["goblin"]["regen"]
    game = arena((30, 30), at=(2, 2))
    goblin = goblins(game)[0]
    for _ in range(regen - 5):
        game.step(("wait",))
    goblin.hp = 1
    if away:
        game.debug("teleport", 16 + 32 * 10, 16)
    for turns, health in ((4, 1), (1, 2)):  # turn 19: not yet; turn 20: healed
        for _ in range(turns):
            game.step(None)
        branch = copy(game)
        if away:
            branch.debug("teleport", 2, 2)
        assert next(c for c in goblins(branch) if c.id == goblin.id).hp == health


def test_a_creature_forgets_after_its_memory_runs_out():
    game = arena((20, 16))
    game.step(("wait",))
    goblin, memory = goblins(game)[0], KINDS["goblin"]["memory"]
    assert goblin.alert == memory + 1
    game.debug("teleport", 2, 30)  # out of sight, same active chunk
    alerts = [game.step(None) is not None and goblin.alert for _ in range(memory + 1)]
    assert alerts == [*range(memory, -1, -1)]


def test_a_thawed_creature_has_forgotten_the_player_and_wandered(monkeypatch):
    import game.core.game as module
    draws = []

    class Counting(Rng):
        def below(self, n):
            draws.append(n)
            return super().below(n)

    game = arena((20, 16))
    game.step(("wait",))
    goblin = goblins(game)[0]
    assert goblin.alert
    game.debug("teleport", 16 + 32 * 10, 16)
    left = (goblin.x, goblin.y)
    for _ in range(3 * CATCH_UP_STEPS):
        game.debug("hp", 20)
        game.step(None)
    monkeypatch.setattr(module, "Rng", Counting)
    game.debug("teleport", 2, 2)
    assert goblin.alert == 0
    assert (goblin.x, goblin.y) != left
    assert len(draws) == CATCH_UP_STEPS  # one goblin came back, and the cost is capped


# ---- creatures -------------------------------------------------------------


def test_a_creature_notices_once_and_leaves_a_dead_player_alone():
    game = arena((18, 16))
    events = [e["type"] for _ in range(5) for e in game.step(("wait",))]
    assert events.count("notice") == 1
    game.debug("hp", 1)
    while game.player.alive:
        game.step(("wait",))
    after = [e["type"] for _ in range(30) for e in game.step(None)]
    assert "attack" not in after and "notice" not in after


@pytest.mark.parametrize("spot", [(22, 16), (10, 16), (16, 22), (16, 10), (20, 20), (12, 12), (19, 11)])
def test_a_chaser_takes_the_shortest_way_and_attacks_only_when_adjacent(spot):
    game = arena(spot)
    goblin = goblins(game)[0]
    away = max(abs(spot[0] - 16), abs(spot[1] - 16))
    while away > 1:
        events = game.step(("wait",))
        assert not any(e["type"] == "attack" for e in events)
        away -= 1
        assert max(abs(goblin.x - 16), abs(goblin.y - 16)) == away
    assert game.step(("wait",))[-1]["type"] == "attack"


def test_a_chaser_goes_round_one_that_is_in_the_way():
    game = arena((17, 16), (18, 16), (19, 16))
    for _ in range(5):
        game.debug("hp", 20)
        game.step(("wait",))
    assert all(max(abs(c.x - 16), abs(c.y - 16)) == 1 for c in goblins(game))


def test_nothing_can_enter_a_frozen_chunk():
    game = arena()
    game.debug("teleport", 16 + 32 * 3, 16)
    assert game.chunks[0, 0].frozen_at is not None and game.tile(31, 16) != WALL
    assert not game.is_free(31, 16)
    with pytest.raises(IllegalAction):
        game.debug("spawn", "goblin", 31, 16)


def test_damage_covers_its_whole_range_and_hits_about_as_often_as_it_should():
    game = Game(1)
    rolls = [game._roll_damage(PLAYER_DAMAGE) for _ in range(4000)]
    low, high = PLAYER_DAMAGE
    assert set(rolls) == {0, *range(low, high + 1)}
    assert 0.72 < sum(r > 0 for r in rolls) / len(rolls) < 0.78


@pytest.mark.parametrize("name, end", [
    ("n", (16, 15)), ("ne", (17, 15)), ("e", (17, 16)), ("se", (17, 17)),
    ("s", (16, 17)), ("sw", (15, 17)), ("w", (15, 16)), ("nw", (15, 15)),
])
def test_directions_are_spelled_out(name, end):
    # Written out on purpose: a test that uses DIRECTIONS cannot see an error in it.
    game = arena()
    game.step(("move", name))
    assert (game.player.x, game.player.y) == end


def test_a_teleport_into_a_far_wall_changes_nothing():
    game = Game(1)
    x, y = next((320 + i % 32, i // 32) for i, t in enumerate(generate(1, 10, 0)[0]) if t == WALL)
    before, chunks = game.fingerprint(), len(game.chunks)
    with pytest.raises(IllegalAction, match="cave rock"):
        game.debug("teleport", x, y)
    assert game.fingerprint() == before and len(game.chunks) == chunks


# ---- world -----------------------------------------------------------------


def test_neighbours_agree_on_their_gates_and_open_them():
    for seed in range(5):
        key = nature(seed, HOME).key
        for cx in range(-3, 3):
            for cy in range(-3, 3):
                west, east, north, south = _gates(key, cx, cy)
                assert (0, east[1]) == _gates(key, cx + 1, cy)[0]
                assert (south[0], 0) == _gates(key, cx, cy + 1)[2]
                tiles = generate(seed, cx, cy)[0]
                assert all(tiles[cell_index(*gate)] != WALL for gate in (west, east, north, south))


def test_new_creatures_are_numbered_chunk_by_chunk_in_reading_order():
    for seed in range(5):
        game = Game(seed)
        homes = [(c.y // 32, c.x // 32) for c in sorted(goblins(game), key=lambda c: c.id)]
        assert homes == sorted(homes)


def test_only_a_square_around_the_start_is_kept_empty():
    # In line with the start, but far from it, is an ordinary place to be generated.
    found = [s for cx in range(1, 60) for s in generate(1, cx, 0)[1]]
    assert any(abs(y - START[1]) <= SAFE_START for _, _, y in found)


def test_sight_is_symmetric():
    # At home, and in woods and high grass, where a plant hides things only among others.
    for world in (0, 8, 32):
        game = Game(7)
        if world:
            game.debug("world", world)
        reach = game.sight + 1
        assert reach <= SIGHT + 1
        for chunk in game.chunks.values():
            chunk.creatures.clear()
        cells = [(x, y) for y in range(16 - reach, 17 + reach, 3) for x in range(16 - reach, 17 + reach, 4)
                 if game.nature.walk[game.tile(x, y)] and game._clear(x, y, 1)[0, 0]]
        seen = {cell for cell in cells if game.sees(*cell)}
        assert 20 < len(seen) < len(cells) - 20
        for cell in cells:
            for chunk in game.chunks.values():
                chunk.creatures.clear()
            game.debug("teleport", *cell)
            assert game.sees(16, 16) == (cell in seen), (world, cell)


# ---- observe ---------------------------------------------------------------


def test_a_creature_on_remembered_floor_is_hidden():
    game = arena(at=(24, 24), sight=12)
    game.debug("teleport", 4, 4)
    game.debug("spawn", "goblin", 26, 26)
    assert game.window("seen", 26, 26, 1, 1)[0, 0]
    assert observe(game)["creatures"] == []


def test_creatures_are_listed_nearest_first():
    view = observe(arena((22, 16), (18, 16), (16, 20)))
    assert [(c["x"], c["y"]) for c in view["creatures"]] == [(18, 16), (16, 20), (22, 16)]


def test_a_creature_walking_into_sight_is_reported_without_its_origin():
    game = arena((26, 16), sight=8)
    goblins(game)[0].alert = 5
    moves = []
    for _ in range(4):
        game.step(("wait",))
        moves += [e for e in observe(game)["events"] if e["type"] == "move"]
    assert moves[0]["start"] is None and moves[0]["end"] is not None


# ---- text and command line -------------------------------------------------


EVENTS = [
    {"type": "attack", "id": 0, "target": 4, "target_kind": "goblin", "at": [12, 20], "damage": 4},
    {"type": "attack", "id": 0, "target": 4, "target_kind": "goblin", "at": [12, 20], "damage": 0},
    {"type": "attack", "id": 4, "kind": "goblin", "target": 0, "at": [10, 20], "damage": 2},
    {"type": "attack", "id": 4, "kind": "goblin", "target": 0, "at": [10, 20], "damage": 0},
    {"type": "notice", "id": 4, "kind": "goblin", "at": [12, 20]},
    {"type": "death", "id": 4, "kind": "goblin", "at": [12, 20]},
]


def test_events_in_words():
    assert describe_all(EVENTS) == [
        "You hit the goblin #4 for 4.",
        "You miss the goblin #4.",
        "The goblin #4 hits you for 2.",
        "The goblin #4 misses you.",
        "The goblin #4 notices you.",
        "The goblin #4 dies.",
    ]


def test_a_plan_stops_when_a_hunter_comes_into_view():
    # It has noticed the player already, so no "notice" event announces it.
    game = arena((26, 16), sight=8)
    goblins(game)[0].alert = 6
    _, stop = play_plan(game, [("wait",)] * 10)
    assert "came near" in stop


def test_every_long_direction_name():
    names = {"north": "n", "north-east": "ne", "east": "e", "southeast": "se",
             "south": "s", "south-west": "sw", "west": "w", "northwest": "nw"}
    for long, short in names.items():
        assert parse_action(f"move {long}") == (("move", short), 1)


def test_debug_and_play_are_kept_in_the_file(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "run.json")
    main(["new", "--save", path, "--seed", "7"])
    main(["debug", "--save", path, "hp", "5"])
    assert load(path).player.hp == 5
    lines = iter(["wait", "attack nowhere", "wait", "quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    assert main(["play", "--save", path]) == 0
    assert load(path).turn == 2
