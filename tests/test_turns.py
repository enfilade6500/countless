import json

import pytest

from game.core import Game, IllegalAction, copy, replay
from game.core.generate import generate
from game.core.rules import KINDS
from game.core.state import DIRECTIONS, WALL, cell_index
from game.testkit import check
from game.testkit.batch import Job, play


def free_direction(game: Game) -> str:
    return next(a[1] for a in game.legal_actions() if a[0] == "move")


def beside_goblin(seed: int = 1) -> tuple[Game, str]:
    """A game with a goblin next to the player, and the direction it is in."""
    game = Game(seed)
    name = free_direction(game)
    dx, dy = DIRECTIONS[name]
    game.debug("spawn", "goblin", game.player.x + dx, game.player.y + dy)
    return game, name


def assert_valid(game: Game) -> None:
    assert check(game, thorough=True) == []


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("bot", ["random", "walker", "explorer", "forager"])
def test_the_world_stays_valid_every_turn(seed, bot, tmp_path):
    result = play(Job(seed, bot, turns=200, folder=tmp_path))
    assert result.failure is None


@pytest.mark.parametrize("action", [
    ("fly",), ("move",), ("move", "up"), ("move", "n", "n"), ("attack", "n"),
    (), "move n", 7, ("move", ["n"]),
])
def test_an_illegal_action_changes_nothing(action):
    game = Game(1)
    before, entries = game.fingerprint(), len(game.log)
    with pytest.raises(IllegalAction):
        game.step(action)
    assert game.fingerprint() == before
    assert len(game.log) == entries


def test_legal_actions_are_exactly_what_step_accepts():
    living, _ = beside_goblin()  # on the gate, where it can also enter
    off_the_gate, name = beside_goblin()
    dx, dy = DIRECTIONS[name]
    off_the_gate.debug("remove", 16 + dx, 16 + dy)
    off_the_gate.step(("move", name))
    dead, _ = beside_goblin()
    dead.debug("die")
    for game in (living, off_the_gate, dead):
        assert_step_accepts_what_is_legal(game)


def assert_step_accepts_what_is_legal(game: Game) -> None:
    everything = [("wait",), ("enter",), ("respawn",)] + [(v, d) for v in ("move", "attack") for d in DIRECTIONS]
    everything += [("gather", d) for d in ("here", *DIRECTIONS)] + [("take",)]
    everything += [("study", game.player.x + dx, game.player.y + dy) for dx in range(-2, 3) for dy in range(-2, 3)
                   if max(abs(dx), abs(dy)) < 2 or game.creature_at(game.player.x + dx, game.player.y + dy)]
    accepted = []
    for action in everything:
        try:
            copy(game).step(action)
            accepted.append(action)
        except IllegalAction:
            pass
    assert sorted(accepted) == sorted(game.legal_actions())


def test_moving():
    game = Game(1)
    name = free_direction(game)
    x, y = game.player.x, game.player.y
    events = game.step(("move", name))
    dx, dy = DIRECTIONS[name]
    assert (game.player.x, game.player.y) == (x + dx, y + dy)
    assert events[0]["type"] == "move" and events[0]["id"] == 0
    assert game.turn == 1


def test_a_creature_can_be_killed():
    game, name = beside_goblin()
    game.debug("hp", 20)
    for _ in range(100):
        if ("attack", name) not in game.legal_actions():
            break
        events = game.step(("attack", name))
        game.debug("hp", 20)
    assert events[1]["type"] == "death" or any(e["type"] == "death" for e in events)


def test_a_dead_player_can_only_wake_up_but_the_world_goes_on():
    game, _ = beside_goblin()
    game.debug("hp", 1)
    for _ in range(200):
        game.step(None)
    assert not game.player.alive
    assert game.legal_actions() == [("respawn",)]
    for action in (("wait",), ("enter",), ("move", "n"), ("attack", "n")):
        with pytest.raises(IllegalAction, match="dead"):
            game.step(action)
    for command in (("hp", 5), ("teleport", 16, 16), ("world", 3)):
        with pytest.raises(IllegalAction, match="dead"):
            game.debug(*command)
    turn = game.turn
    game.step(None)
    assert game.turn == turn + 1
    game.step(("respawn",))
    assert game.player.alive and ("wait",) in game.legal_actions()
    with pytest.raises(IllegalAction, match="only the dead"):
        game.step(("respawn",))


def test_a_goblin_chases_the_player_down():
    game = Game(1)
    spot = next(
        (x, y) for y in range(8, 25) for x in range(8, 25)
        if game.is_free(x, y) and game.sees(x, y) and max(abs(x - 16), abs(y - 16)) == 5
    )
    game.debug("spawn", "goblin", *spot)
    seen = [e["type"] for _ in range(8) for e in game.step(("wait",))]
    assert "notice" in seen and "attack" in seen


# ---- frozen chunks ----------------------------------------------------------


def away_and_back(turns_away: int) -> tuple[Game, dict]:
    game = Game(2)
    home = [c for c in game.chunks[0, 0].creatures.values()]
    if not home:
        spot = next((x, y) for y in range(32) for x in range(32) if game.is_free(x, y))
        game.debug("spawn", "goblin", *spot)
    wounded = next(iter(game.chunks[0, 0].creatures.values()))
    wounded.hp = 1  # a direct change is fine here: this run is never replayed
    game.debug("teleport", 16 + 32 * 10, 16)
    frozen = {c.id: (c.x, c.y, c.hp) for c in game.chunks[0, 0].creatures.values()}
    for _ in range(turns_away):
        game.debug("hp", 20)  # so nothing kills the player meanwhile
        game.step(None)
        assert {c.id: (c.x, c.y, c.hp) for c in game.chunks[0, 0].creatures.values()} == frozen
    game.debug("teleport", 16, 16)
    return game, {c.id: c for c in game.chunks[0, 0].creatures.values()} | {"wounded": wounded.id}


def test_frozen_creatures_heal_for_the_time_they_missed():
    for turns, health in ((0, 1), (19, 1), (20, 2), (45, 3), (5000, 6)):
        _, after = away_and_back(turns)
        assert after[after["wounded"]].hp == health, turns


def test_walking_across_an_edge_freezes_and_thaws_at_the_right_turn():
    # Creatures left behind miss the very turn in which the player crosses, and
    # those walked back to act in the turn of the return.
    game = Game(2)
    y = next(y for y in range(32) if game.tile(31, y) != WALL and game.tile(32, y) != WALL)
    game.debug("teleport", 31, y)
    assert (game.player.x, game.player.y) == (31, y)
    game.step(("wait",))
    game.step(("move", "e"))
    assert game.chunks[-2, 0].frozen_at == game.turn == 2


def test_thawing_keeps_every_creature_and_stays_valid():
    game, _ = away_and_back(500)
    assert_valid(game)


def test_time_away_does_not_shift_the_main_random_sequence():
    game = Game(2)
    game.debug("teleport", 16 + 32 * 10, 16)
    game.step(None)
    state = game.rng.state
    game.debug("teleport", 16, 16)
    assert game.rng.state == state


# ---- debug commands ---------------------------------------------------------


@pytest.mark.parametrize("command", [
    (), ("fly",), ("hp", 0), ("hp", 999), ("hp", "5"), ("teleport", 1), ("spawn", "dragon", 16, 16),
    ("spawn", "goblin", 16, 16), ("spawn", "goblin", 9999, 9999),
    ("spawn", "goblin", 17, 16, 0, 0), ("spawn", "goblin", 17, 16, 7, 0), ("spawn", "goblin", 17, 16, 6, -1),
    ("spawn", "goblin", 17, 16, 6, 7), ("spawn", "goblin", 17, 16, 6),
    ("remove", 16, 16), ("remove", 9999, 9999), ("remove", 17),
    ("tiles", 16, 16, "#"), ("tiles", 14, 16, "..##"), ("tiles", 14, 14, ""), ("tiles", 14, 14, "..x"),
    ("tiles", 92, 0, "....."), ("tiles", 0, 96, "."), ("tiles", 14, 14, 3),
    ("give", "0:1"), ("give", "0:1", 0), ("give", "0:2", 1), ("give", "0:9", 1), ("give", "0:01", 1),
    ("give", "nonsense", 1), ("give", "wall", 1), ("give", 1, 1), ("give", "0:1:1", 1),
    ("stat", "charm", 5), ("stat", "wits", 0), ("stat", "wits", 21), ("stat", "wits"),
    ("skill", "singing", 1), ("skill", "botany", -1), ("skill", "botany", 101),
    ("reveal", 1), ("forget", 1), ("die", 1), ("world",), ("world", 0), ("world", "1"), ("world", 1, 2),
])
def test_an_impossible_debug_command_changes_nothing(command):
    game = Game(1)
    before = game.fingerprint()
    with pytest.raises(IllegalAction):
        game.debug(*command)
    assert game.fingerprint() == before and game.log == []


def unchanged_by(game: Game, *command) -> bool:
    before = game.fingerprint(), sorted(game.chunks), sorted(game._active), len(game.log)
    with pytest.raises(IllegalAction):
        game.debug(*command)
    return before == (game.fingerprint(), sorted(game.chunks), sorted(game._active), len(game.log))


def test_teleport_into_a_wall_or_onto_a_creature_is_refused_and_changes_nothing():
    game, _ = beside_goblin()
    wall = next((x, y) for y in range(32) for x in range(32) if game.tile(x, y) == WALL)
    assert unchanged_by(game, "teleport", *wall)
    goblin = next(c for c in game.chunks[0, 0].creatures.values() if c.id == game.next_id - 1)
    at = goblin.x, goblin.y
    assert unchanged_by(game, "teleport", *at)
    # The same in a frozen chunk, and in one that does not exist yet.
    game.debug("teleport", 16 + 32 * 10, 16)
    assert unchanged_by(game, "teleport", *at)
    _, spawns = next(g for cx in range(50, 90) if (g := generate(1, cx, 0))[1])
    assert unchanged_by(game, "teleport", *spawns[0][1:])


def test_a_thawing_creature_never_lands_on_the_player():
    game = Game(1)
    for y in range(12, 21):
        for x in range(12, 21):
            if game.is_free(x, y):
                game.debug("spawn", "goblin", x, y)
    for _ in range(25):
        game.debug("teleport", 16 + 32 * 10, 16)
        game.debug("hp", 20)
        game.step(None)
        if game.creature_at(16, 16) is None:
            game.debug("teleport", 16, 16)
            assert_valid(game)


def test_a_wall_is_never_drawn_on_a_creature_and_the_row_is_all_or_nothing():
    game, _ = beside_goblin()
    goblin = max(game._active_creatures(), key=lambda c: c.id)
    assert unchanged_by(game, "tiles", goblin.x - 3, goblin.y, "...#")
    game.debug("tiles", goblin.x, goblin.y, ".")  # floor is fine
    game.debug("remove", goblin.x, goblin.y)
    assert game.creature_at(goblin.x, goblin.y) is None
    assert unchanged_by(game, "remove", goblin.x, goblin.y)
    if (goblin.x, goblin.y) != (game.player.x, game.player.y):
        game.debug("tiles", goblin.x, goblin.y, "#")
        assert game.tile(goblin.x, goblin.y) == WALL


def test_every_debug_command_replays_and_leaves_nothing_stale():
    # A thorough check rebuilds the game from its state and compares every cache.
    game = Game(1)
    commands = [
        ("tiles", 12, 12, "." * 9), ("tiles", 12, 13, "." * 9), ("spawn", "goblin", 13, 12, 3, 6),
        ("reveal",), ("forget",), ("tiles", 12, 11, "#########"),
        ("teleport", 15, 13), ("tiles", 30, 20, "....."), ("hp", 7), ("hp", 20), ("give", "0:1", 3),
        ("give", "5:4", 50), ("stat", "endurance", 2), ("stat", "perception", 20), ("stat", "wits", 9),
        ("skill", "botany", 4),
    ]
    for command in commands:
        game.fingerprint()
        game._distances_to_player(game.nature.species["goblin"].enters)
        game.debug(*command)
        assert_valid(game)
        game.step(None)
        assert_valid(game)
        assert replay(1, json.loads(json.dumps(game.log))).fingerprint() == game.fingerprint()
    if game.player.alive:
        game.debug("die")
    assert_valid(game)
    goblin = max(game._active_creatures(), key=lambda c: c.id)
    game.debug("remove", goblin.x, goblin.y)
    assert_valid(game)


def test_a_spawned_creature_can_start_hurt_and_hunting():
    game = Game(1)
    name = free_direction(game)
    dx, dy = DIRECTIONS[name]
    game.debug("spawn", "goblin", 16 + dx, 16 + dy, 2, 6)
    goblin = game.creature_at(16 + dx, 16 + dy)
    assert (goblin.hp, goblin.alert) == (2, 6)


def test_a_new_wall_blocks_sight_at_once():
    game = Game(1)
    game.debug("tiles", 14, 15, ".....")
    game.debug("tiles", 14, 14, ".....")
    assert game.sees(16, 14)
    game.debug("tiles", 14, 15, "#####")
    assert not game.sees(16, 14)


def test_reveal_and_forget():
    game = Game(1)
    far = (-32, -32, 96, 96)
    in_sight = game.window("seen", *far).sum()
    game.debug("reveal")
    assert game.window("seen", *far).all()
    assert not game.sees(-32, -32)  # known, not seen
    game.debug("forget")
    assert game.window("seen", *far).sum() == in_sight


def test_nothing_hunts_a_player_who_was_made_to_die():
    game, _ = beside_goblin()
    game.debug("die")
    events = [e["type"] for _ in range(100) for e in game.step(None)]
    assert set(events) == {"move"}
    assert unchanged_by(game, "die")


# ---- chasing ----------------------------------------------------------------


def test_a_blocked_hunter_does_not_shuffle_to_and_fro():
    # A corridor: the first goblin fills it, so the second can only wait.
    game = Game(1)
    chunk = game.chunks[0, 0]
    for y in range(12, 21):
        for x in range(12, 24):
            chunk.tiles[cell_index(x, y)] = WALL if y != 16 or x < 16 else 1
            chunk.creatures.pop(cell_index(x, y), None)
    # Room to shuffle sideways, but nowhere from which to get closer.
    chunk.tiles[cell_index(19, 17)] = chunk.tiles[cell_index(18, 17)] = 1
    game._look()
    game.debug("spawn", "goblin", 17, 16)
    game.debug("spawn", "goblin", 19, 16)
    second = game.creature_at(19, 16)
    places = []
    for _ in range(10):
        game.debug("hp", 20)
        game.step(None)
        places.append((second.x, second.y))
    assert len(set(places[2:])) == 1, places


def test_a_goblin_keeps_chasing_for_as_long_as_its_memory(monkeypatch):
    game = Game(1)
    game.debug("spawn", "goblin", *next(
        (x, y) for y in range(8, 25) for x in range(8, 25)
        if game.is_free(x, y) and game.sees(x, y) and max(abs(x - 16), abs(y - 16)) == 5
    ))
    goblin = max((c for c in game.chunks[0, 0].creatures.values()), key=lambda c: c.id)
    game.step(None)
    assert goblin.alert
    chases = []
    monkeypatch.setattr(game.__class__, "sees", lambda *_: False)
    monkeypatch.setattr(game.__class__, "_chase", lambda self, c, species: chases.append(c.id) or True)
    for _ in range(12):
        game.step(None)
    assert chases.count(goblin.id) == KINDS["goblin"]["memory"]
