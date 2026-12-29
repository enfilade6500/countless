import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from game.core import Game, copy, doing, load, observe, replay, save
from game.core.lands import CLIMATES
from game.core.replay import apply, checkpoints
from game.core.save import BadSave, from_dict, to_dict
from game.core.worlds import nature
from game.testkit.bots import RandomBot, WalkerBot

from .replays import RECIPES, first_difference, read, record

ROOT = Path(__file__).parent.parent


def played(seed: int, turns: int, bot=WalkerBot) -> Game:
    game, choose = Game(seed), bot(seed)
    for _ in range(turns):
        game.step(choose(observe(game)))
    return game


def test_a_1000_turn_run_gives_the_same_fingerprint_in_separate_processes():
    code = (
        "from tests.test_determinism import played;"
        "g = played(11, 1000); print(g.turn, g.fingerprint())"
    )
    results = {
        subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
        ).stdout
        for hash_seed in ("0", "1", "12345")
    }
    assert len(results) == 1
    assert results.pop().startswith("1000 ")


def test_replaying_a_log_rebuilds_the_run():
    game = played(5, 400)
    assert replay(5, game.log).fingerprint() == game.fingerprint()


def test_debug_commands_are_replayed():
    game = Game(5)
    game.step(("wait",))
    game.debug("teleport", 16 + 32 * 20, 16)
    game.debug("hp", 3)
    game.step(None)
    assert len(game.log) == 4
    assert replay(5, game.log).fingerprint() == game.fingerprint()


def test_different_seeds_differ():
    assert Game(1).fingerprint() != Game(2).fingerprint()


@pytest.mark.parametrize("bot", [WalkerBot, RandomBot])
def test_the_incremental_fingerprint_equals_one_computed_from_scratch(bot):
    game, choose = Game(11), bot(11)
    for _ in range(300):
        game.step(choose(observe(game)))
        incremental = game.fingerprint()
        assert incremental == copy(game).fingerprint()


def test_asking_for_fingerprints_or_views_changes_nothing():
    quiet = replay(8, played(8, 200).log)
    nosy = Game(8)
    for entry in quiet.log:
        apply(nosy, entry)
        nosy.fingerprint()
        observe(nosy)
        nosy.legal_actions()
    assert nosy.fingerprint() == quiet.fingerprint()


def _change_player(g):
    g.player.hp -= 1


def _change_rng(g):
    g.rng.state += 1


def _change_tile(g):
    g.chunks[0, 0].tiles[5] ^= 1


def _change_seen(g):
    g.chunks[0, 0].seen[5] ^= 1


def _change_frozen(g):
    g.chunks[0, 0].frozen_at = 3


def _change_events(g):
    g.last_events.append({"type": "x"})


def _change_pile(g):
    g.chunks[0, 0].piles[5] = {"0:1": 1}


def _change_pack(g):
    g.character.pack["0:1"] = 1


def _change_background(g):
    g.character.background = "hunter"


def _change_stat(g):
    g.character.stats["wits"] += 1


def _change_effort(g):
    g.character.effort["wits"] += 1


def _change_practice(g):
    g.character.practice["botany"] = 1


def _change_met(g):
    g.character.met["granite"] = 1


def _change_felt(g):
    g.character.felt["granite"] = 1


def _change_work(g):
    g.character.work = (0, 5, 5, 3)


@pytest.mark.parametrize("change", [
    _change_player, _change_rng, _change_tile, _change_seen, _change_frozen, _change_events,
    _change_pile, _change_pack, _change_background, _change_stat, _change_effort, _change_practice, _change_met,
    _change_felt, _change_work,
])
def test_the_fingerprint_notices_a_change(change):
    game = Game(4)
    before = game.fingerprint()
    change(game)
    game._dirty.update(game.chunks)  # the change bypassed the game, so tell it
    assert game.fingerprint() != before


def test_fingerprint_work_does_not_grow_with_the_world(monkeypatch):
    import game.core.game as module

    game = Game(9)
    for i in range(1, 40):
        game.debug("teleport", i * 96 + 16, 16)
    assert len(game.chunks) > 300
    game.fingerprint()
    hashed = []
    original = module._chunk_hash
    monkeypatch.setattr(module, "_chunk_hash", lambda chunk: hashed.append(1) or original(chunk))
    for _ in range(20):
        game.step(None)
        game.fingerprint()
    assert len(hashed) <= 20 * 25


def test_a_loaded_run_continues_exactly_like_the_original(tmp_path):
    game = played(11, 300)
    save(game, tmp_path / "run.json")
    loaded = load(tmp_path / "run.json")
    assert loaded.fingerprint() == game.fingerprint()
    assert observe(loaded) == observe(game)
    assert loaded.log == game.log
    a, b = WalkerBot(1), WalkerBot(1)
    for _ in range(300):
        assert game.step(a(observe(game))) == loaded.step(b(observe(loaded)))
        assert loaded.fingerprint() == game.fingerprint()


def test_a_copy_is_independent():
    game = played(11, 50)
    before = game.fingerprint()
    branch = copy(game)
    for _ in range(20):
        branch.step(None)
    assert game.fingerprint() == before


def test_damaged_and_unknown_saves_are_refused(tmp_path):
    data = to_dict(Game(1))
    with pytest.raises(BadSave, match="fingerprint"):
        from_dict({**data, "turn": 99})
    with pytest.raises(BadSave, match="format"):
        from_dict({**data, "format": 999})
    with pytest.raises(BadSave, match="damaged"):
        from_dict({k: v for k, v in data.items() if k != "player"})
    for content in (b"not json", b"\xff\xfe"):
        (tmp_path / "x.json").write_bytes(content)
        with pytest.raises(BadSave, match="not a save"):
            load(tmp_path / "x.json")


def test_nothing_handed_out_shares_memory_with_the_game():
    game = played(11, 60)
    snapshot = to_dict(game)
    expected = game.fingerprint()
    view = observe(game)
    for event in [*view["events"], *snapshot["last_events"]]:
        event.clear()
    snapshot["log"].clear()
    assert game.fingerprint() == expected and len(game.log) == 60
    events = game.step(None)
    expected = game.fingerprint()
    events.append({"type": "x"})
    events[0]["type"] = "changed"
    assert game.fingerprint() == expected
    assert all(not isinstance(v, (list, dict)) for e in game.last_events for v in e.values())


@pytest.mark.parametrize("name", RECIPES)
def test_regression_replay(name):
    problem = first_difference(read(name))
    assert problem is None, (
        f"{name} {problem}. If a rule change was meant to alter play, run: "
        'python -m tests.replays accept --reason "what changed". Otherwise this is a bug.'
    )


def test_the_recordings_cover_what_the_rules_can_do():
    happened, elements, worlds, verbs, two_turns = set(), set(), set(), set(), False
    for name in RECIPES:
        stored = read(name)
        game = Game(stored["seed"])
        for entry in stored["log"]:
            before = game.turn
            events = apply(game, entry)
            if entry and entry[0] not in ("debug", "begin"):
                verbs.add(entry[0])
            happened |= {e["type"] for e in events}
            elements |= {e["element"] for e in events if e["type"] == "harm"}
            two_turns |= game.turn == before + 2
        worlds |= {(game.seed, number) for number in game.worlds}
    assert happened == {
        "move", "attack", "notice", "death", "travel", "respawn", "harm", "mend", "debug", "begin",
        "work", "gather", "take", "drop", "eat", "study", "skill", "stat",
    }
    assert verbs == {"wait", "move", "attack", "enter", "respawn", *doing.VERBS}
    assert len(worlds) > 10 and two_turns and "thorns" in elements and len(elements) > 1
    climates = {nature(seed, number).climate for seed, number in worlds}
    assert climates == set(CLIMATES)  # home counts as underground


def test_a_replay_that_goes_wrong_is_reported():
    stored = json.loads(json.dumps(record(RECIPES["debug_commands"])))
    stored["checkpoints"][2][1] = "0" * 32
    assert first_difference(stored) == "differs between log entries 200 and 300"
    stored["log"][0] = ["attack", "n"]
    assert "cannot be played" in first_difference(stored)


def test_checkpoints_cover_the_last_entry():
    assert [n for n, _ in checkpoints(1, [None] * 250)] == [100, 200, 250]
    assert [n for n, _ in checkpoints(1, [None] * 200)] == [100, 200]
