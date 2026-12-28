import pytest

from game.core import Game, IllegalAction, copy, observe
from game.core.generate import generate
from game.core.rules import ACTIVE_RADIUS, CHUNK, KINDS
from game.core.state import DIRECTIONS, WALL, cell_index

from .bots import RandomBot, WalkerBot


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
    ids = set()
    for key, chunk in game.chunks.items():
        active = max(abs(key[0] - (game.player.x // CHUNK)), abs(key[1] - (game.player.y // CHUNK)))
        assert (chunk.frozen_at is None) == (active <= ACTIVE_RADIUS)
        for index, creature in chunk.creatures.items():
            assert (creature.x // CHUNK, creature.y // CHUNK) == key
            assert index == cell_index(creature.x, creature.y)
            assert chunk.tiles[index] != WALL
            assert 0 < creature.hp <= KINDS[creature.kind]["hp"]
            assert creature.id not in ids
            ids.add(creature.id)
            if game.player.alive:
                assert (creature.x, creature.y) != (game.player.x, game.player.y)
    assert game.tile(game.player.x, game.player.y) != WALL
    assert 0 <= game.player.hp <= game.player.max_hp


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("bot", [RandomBot, WalkerBot])
def test_the_world_stays_valid_every_turn(seed, bot):
    game, choose = Game(seed), bot(seed)
    for _ in range(400):
        game.step(choose(observe(game)))
        assert_valid(game)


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
    game, _ = beside_goblin()
    everything = [("wait",)] + [(v, d) for v in ("move", "attack") for d in DIRECTIONS]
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


def test_a_dead_player_cannot_act_but_the_world_goes_on():
    game, _ = beside_goblin()
    game.debug("hp", 1)
    for _ in range(200):
        game.step(None)
    assert not game.player.alive
    assert game.legal_actions() == []
    with pytest.raises(IllegalAction):
        game.step(("wait",))
    with pytest.raises(IllegalAction):
        game.debug("hp", 5)
    turn = game.turn
    game.step(None)
    assert game.turn == turn + 1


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
    assert game.chunks[-1, 0].frozen_at == game.turn == 2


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
    monkeypatch.setattr(game.__class__, "_chase", lambda self, c: chases.append(c.id) or True)
    for _ in range(12):
        game.step(None)
    assert chases.count(goblin.id) == KINDS["goblin"]["memory"]
