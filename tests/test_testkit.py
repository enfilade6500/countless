"""The test kit has to be right about what is wrong, so each check is shown a game broken in that way."""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

import game.core.game as core
from game.core import Game, IllegalAction, copy, load, observe, replay
from game.core.flora import FORMS_OF_PLANTS
from game.core.rules import CHUNK
from game.core.state import FLOOR, PORTAL, WALL, Creature, cell_index
from game.core.worlds import Material, _finish, nature
from game.testkit import BOTS, Checker, build, check, run_batch, summary
from game.testkit.batch import Job, Result, play
from game.testkit.checker import check_terrain
from game.testkit.cli import main
from game.testkit.failures import first_problem, turn_after
from game.testkit.report import growth, quartiles
from game.testkit.scenario import BadScenario, read_file
from game.testkit.survey import _oddities, _room, describe, in_short, line, survey

ROOT = Path(__file__).parent.parent
SCENARIOS = sorted((ROOT / "scenarios").glob("*.toml"))

# ---- the checker -----------------------------------------------------------


def scene() -> Game:
    """Goblin #a at (3, 1), goblin #b at (5, 1), and chunks both active and frozen."""
    game = build("""
        #.@g.g..
        ........
    """)
    game.debug("tiles", 72, 5, "...")
    game.debug("teleport", 73, 5)
    return game


def test_the_scene_is_sound_before_it_is_broken():
    assert check(scene(), thorough=True) == []


def goblin(game: Game):
    return game.creature_at(3, 0)


def _move_cell(g):
    chunk = g.chunks[0, 0]
    chunk.creatures[cell_index(6, 0)] = chunk.creatures.pop(cell_index(3, 0))


def _wrong_chunk(g):
    g.chunks[1, 0].creatures[cell_index(3, 0)] = g.chunks[0, 0].creatures.pop(cell_index(3, 0))


def _onto_player(g):
    c = g.chunks[0, 0].creatures.pop(cell_index(3, 0))
    c.x, c.y = 73, 5
    g.chunks[2, 0].creatures[cell_index(73, 5)] = c


def _missing_chunk(g):
    del g.chunks[4, 1]


def _other_chunk_object(g):
    g._active[0, 0] = copy(g).chunks[0, 0]


def _extra_active(g):
    g._active[9, 9] = g.chunks[0, 0]


def _work_on_a_portal(g):
    g.chunks[0, 0].tiles[cell_index(9, 9)] = PORTAL
    g.character.work = (0, 9, 9, 1)


def _pile(g, index, pile):
    g.chunks[0, 0].piles[index] = pile


BROKEN = {
    "endless food": (lambda g: setattr(g.character, "mending", 99), "health still to come from food is 99"),
    "in a wall": (lambda g: g.chunks[0, 0].tiles.__setitem__(cell_index(3, 0), WALL),
                  "is in cave rock, where it cannot go"),
    "wrong cell": (_move_cell, "under the wrong cell"),
    "wrong chunk": (_wrong_chunk, "stored in chunk (1, 0)"),
    "on the player": (_onto_player, "the player shares (73, 5) with goblin"),
    "dead but there": (lambda g: setattr(goblin(g), "hp", 0), "has 0 of 6 hp"),
    "too healthy": (lambda g: setattr(goblin(g), "hp", 7), "has 7 of 6 hp"),
    "too alert": (lambda g: setattr(goblin(g), "alert", 99), "alert 99"),
    "negative alert": (lambda g: setattr(goblin(g), "alert", -1), "alert -1"),
    "unknown kind": (lambda g: setattr(goblin(g), "kind", "elf"), "unknown kind"),
    "same number": (lambda g: setattr(goblin(g), "id", g.creature_at(5, 0).id), "same number as"),
    "number from the future": (lambda g: setattr(goblin(g), "id", g.next_id), "never given out"),
    "the player's number": (lambda g: setattr(goblin(g), "id", 0), "never given out"),
    "player in a wall": (lambda g: g.chunks[2, 0].tiles.__setitem__(cell_index(73, 5), WALL),
                         "the player is inside cave rock at (73, 5)"),
    "player too healthy": (lambda g: setattr(g.player, "hp", 21), "the player has 21 of 20"),
    "player below zero": (lambda g: setattr(g.player, "hp", -1), "the player has -1 of 20"),
    "near but frozen": (lambda g: setattr(g.chunks[0, 0], "frozen_at", 1), "near the player but frozen"),
    "near but missing": (_missing_chunk, "never generated"),
    "near but not active": (lambda g: g._active.pop((0, 0)), "near the player but not active"),
    "not the same chunk": (_other_chunk_object, "near the player but not active"),
    "far but active": (_extra_active, "active but far"),
    "far but not frozen": (lambda g: setattr(g.chunks[-1, 0], "frozen_at", None), "but not frozen"),
    "frozen in the future": (lambda g: setattr(g.chunks[-1, 0], "frozen_at", 50), "says it froze at turn 50"),
    "too strong": (lambda g: g.character.stats.update(strength=21), "strength is 21, outside 1 to 20"),
    "no wits": (lambda g: g.character.stats.update(wits=0), "wits is 0"),
    "a stat too many": (lambda g: g.character.stats.update(charm=5), "other base stats than there are"),
    "half a point": (lambda g: g.character.stats.update(wits=5.5), "wits is 5.5"),
    "overdue": (lambda g: g.character.effort.update(wits=1500), "the effort towards wits is 1500, outside 0 to 1499"),
    "negative effort": (lambda g: g.character.effort.update(wits=-1), "the effort towards wits is -1"),
    "unknown skill": (lambda g: g.character.practice.update(singing=5), "no skill 'singing'"),
    "negative practice": (lambda g: g.character.practice.update(botany=-5), "the practice in botany is -5"),
    "half practised": (lambda g: g.character.practice.update(botany=0.5), "the practice in botany is 0.5"),
    "met nothing": (lambda g: g.character.met.update(granite=0), "the experience with granite is 0"),
    "met what is not": (lambda g: g.character.met.update(kryptonite=3), "knows 'kryptonite', which does not exist"),
    "met it in the wrong world": (lambda g: g.character.met.update({"0:granite": 3}), "knows '0:granite'"),
    "felt what is not": (lambda g: g.character.felt.update({"3:phlogiston": 1}), "knows '3:phlogiston'"),
    "felt twice": (lambda g: g.character.felt.update(granite=2), "felt more than once"),
    "none of it in the pack": (lambda g: g.character.pack.update({"0:0": 0}), "the pack holds 0 of '0:0'"),
    "less than none": (lambda g: g.character.pack.update({"0:0": -1}), "the pack holds -1 of '0:0'"),
    "a portal in the pack": (lambda g: g.character.pack.update({"0:2": 1}), "the pack holds '0:2', which is no item"),
    "a goblin in the pack": (lambda g: g.character.pack.update(goblin=1), "which is no item"),
    "too much in the pack": (lambda g: g.character.pack.update({"0:0": 33}), "weighs 825, and nobody can carry"),
    "health without endurance": (lambda g: setattr(g.player, "max_hp", 30), "but that endurance gives 20"),
    "a strange past": (lambda g: setattr(g.character, "background", "king"), "which is no background"),
    "work where nothing is": (lambda g: setattr(g.character, "work", (0, 9999, 0, 1)), "the player never was"),
    "work in an unknown world": (lambda g: setattr(g.character, "work", (9, 0, 0, 1)), "the player never was"),
    "work on a portal": (_work_on_a_portal, "is on portal, which cannot be gathered"),
    "work done but not finished": (lambda g: setattr(g.character, "work", (0, -1, -1, 36)), "is 36 of 36 done"),
    "work not begun": (lambda g: setattr(g.character, "work", (0, -1, -1, 0)), "is 0 of 36 done"),
    "an empty pile": (lambda g: _pile(g, 5, {}), "the pile at (5, 0) is empty"),
    "a pile of nothing": (lambda g: _pile(g, 5, {"0:1": 0}), "the pile at (5, 0) holds 0 of '0:1'"),
    "a pile of what is no item": (lambda g: _pile(g, 33, {"0:7": 1}), "the pile at (1, 1) holds '0:7', which is no"),
    "a pile outside its chunk": (lambda g: _pile(g, 1024, {"0:1": 1}), "has a pile at cell 1024"),
}


@pytest.mark.parametrize("name", BROKEN)
def test_each_kind_of_damage_is_reported(name):
    damage, message = BROKEN[name]
    game = scene()
    damage(game)
    assert any(message in problem for problem in check(game)), check(game)


def _spawn_elsewhere(g, **change):
    chunk = g.worlds[3].chunks[0, 0]
    x, y = 16, 16
    creature = Creature(g.next_id, "goblin", x, y, 6)
    g.next_id += 1
    for name, value in change.items():
        setattr(creature, name, value)
    chunk.creatures[cell_index(x, y)] = creature


BROKEN_ELSEWHERE = {
    "not frozen": (lambda g: setattr(g.worlds[3].chunks[0, 0], "frozen_at", None),
                   "in world 3: chunk (0, 0) is not frozen"),
    "frozen in the future": (lambda g: setattr(g.worlds[3].chunks[0, 0], "frozen_at", 50), "froze at turn 50"),
    "a creature that is not from there": (lambda g: _spawn_elsewhere(g, kind="elf"), "unknown kind"),
    "too healthy": (lambda g: _spawn_elsewhere(g, hp=7), "in world 3: goblin #"),
    "the same number in two worlds": (lambda g: _spawn_elsewhere(g, id=goblin(g).id), "same number as"),
    "in the wrong ground": (lambda g: _spawn_elsewhere(g) or g.worlds[3].chunks[0, 0].tiles.__setitem__(
        cell_index(16, 16), WALL), "is in cave rock, where it cannot go"),
    "no such tile": (lambda g: g.worlds[3].chunks[0, 0].tiles.__setitem__(5, 99), "tile 99, which means nothing"),
    "changed while away": (lambda g: g.worlds[3].chunks[0, 0].seen.__setitem__(5, 1),
                           "in world 3: chunk (0, 0) changed while the player was away"),
    "a pile of what is no item": (lambda g: g.worlds[3].chunks[0, 0].piles.update({5: {"3:99": 1}}),
                                  "in world 3: the pile at (5, 0) holds '3:99', which is no item"),
    "a pile that came while away": (lambda g: g.worlds[3].chunks[0, 0].piles.update({5: {"0:1": 1}}),
                                    "in world 3: chunk (0, 0) changed while the player was away"),
    "its record changed": (lambda g: setattr(g.worlds[3], "came_from", (0, 0, 0)), "its record changed"),
    "never left": (lambda g: setattr(g.worlds[3], "left_at", None), "world 3 was left, but not from anywhere"),
    "left from nowhere": (lambda g: setattr(g.worlds[3], "left_at", (9999, 0)), "where nobody can stand"),
    "entered from nowhere": (lambda g: setattr(g.worlds[3], "came_from", (8, 1, 1)), "where the player never was"),
    "wrong number": (lambda g: setattr(g.worlds[3], "number", 4), "stored under another number"),
}


@pytest.mark.parametrize("name", BROKEN_ELSEWHERE)
def test_damage_in_another_world_is_reported_by_the_thorough_check(name):
    damage, message = BROKEN_ELSEWHERE[name]
    game = build("@..g")
    game.debug("world", 3)
    game.debug("world", 0)
    assert check(game, thorough=True) == []
    damage(game)
    assert check(game) == []
    assert any(message in problem for problem in check(game, thorough=True)), check(game, thorough=True)


@pytest.mark.parametrize("damage, message", [
    (lambda g: setattr(g.world, "came_from", (0, 9999, 0)), "where the player never was"),
    (lambda g: setattr(g, "chunks", {**g.chunks}), "are not those of world 3"),
    (lambda g: setattr(g, "nature", g.nature.__class__(**{**vars(g.nature), "number": 4})), "not those of world 3"),
])
def test_a_broken_record_of_this_world_is_reported_at_once(damage, message):
    game = Game(1)
    game.debug("world", 3)
    assert check(game) == []
    damage(game)
    assert any(message in problem for problem in check(game)), check(game)


def test_a_way_that_only_leads_through_harm_is_reported():
    number = next(n for n in range(1, 50) if any(m.harm and m.walk for m in nature(1, n).materials))
    game = Game(1)
    game.debug("world", number)
    assert all(check_terrain(game, key, set(game.chunks) - {key}) == [] for key in game.chunks)
    fire = next(i for i, m in enumerate(game.nature.materials) if m.harm and m.walk)
    game.chunks[0, 0].tiles_grid[14:19, 14:19] = fire
    game.chunks[0, 0].tiles_grid[16, 16] = PORTAL
    problems = check_terrain(game, (0, 0), set())
    assert len(problems) == 4 and all("no harmless way leads from the gate" in p for p in problems)


def test_a_change_to_the_record_of_a_world_that_marks_nothing_is_reported():
    game = Game(1)
    checker = Checker(game, thorough_every=0)
    assert checker() == []
    game.step(None)
    checker()
    game.world.left_at = (1, 1)
    assert checker() == ["the record of world 0 changed without being marked in _dirty"]


def test_the_thorough_check_is_not_skipped_by_steps_of_two_turns():
    game = Game(1)
    checker, seen = Checker(game, thorough_every=10), []
    for turn in (0, 9, 11, 12, 19, 21, 30, 31):
        game.turn = turn
        checker()
        seen.append(checker.thorough)
    assert seen == [True, False, True, False, False, True, True, False]


def test_damage_far_away_is_left_to_the_thorough_check():
    game = scene()
    game.debug("teleport", *next(
        (320 + i % 32, i // 32) for i, t in enumerate(core.generate(1, 10, 0)[0]) if t != WALL
    ))
    goblin(game).hp = 99
    game.chunks[1, 1].frozen_at = None
    assert check(game) == []
    assert len(check(game, thorough=True)) == 2


@pytest.mark.parametrize("damage, message", [
    (lambda g: g.chunks[0, 0].seen.__setitem__(700, 1), "the fingerprint is stale"),
    (lambda g: setattr(g, "_visible", bytes(len(g._visible))), "what the player sees is stale"),
    (lambda g: g._distances.update(dict.fromkeys(g._distances, [0])), "the distance map is stale"),
    (lambda g: g.chunks[1, 0].piles.update({5: {"0:1": 1}}), "the fingerprint is stale"),
    # A sharper eye without a new look: loaded again, the player sees, and so remembers, more.
    (lambda g: g.character.stats.update(perception=6), "the fingerprint is stale"),
])
def test_stale_caches_are_reported(damage, message):
    game = scene()
    game.fingerprint()
    game._distances_to_player(game.nature.species["goblin"].enters)
    assert check(game, thorough=True) == []
    damage(game)
    assert check(game) == []
    assert message in check(game, thorough=True)[0]


def test_a_creature_that_vanishes_is_reported_but_dying_and_freezing_are_fine():
    game = Game(3)
    checker = Checker(game)
    assert checker() == []
    game.step(None)
    chunk = next(c for c in game._active.values() if c.creatures)
    lost = chunk.creatures.pop(next(iter(chunk.creatures)))
    game._dirty.add((chunk.cx, chunk.cy))
    assert checker() == [f"goblin #{lost.id} at ({lost.x}, {lost.y}) vanished without dying"]
    # Removed by a debug command, which says so in the log.
    game = build("@g")
    checker = Checker(game)
    checker()
    game.debug("remove", 1, 0)
    game.step(None)
    assert checker() == []


def test_a_change_that_marks_no_chunk_is_reported_before_the_next_one_hides_it():
    game = build("@")
    checker = Checker(game, thorough_every=0)
    assert checker() == []
    game.step(None)
    game.chunks[0, 0].seen[700] = 1
    assert checker() == ["chunk (0, 0) changed without being marked in _dirty"]
    game.step(None)
    game.chunks[1, 0].piles[7] = {"0:1": 2}
    assert "chunk (1, 0) changed without being marked in _dirty" in checker()


def test_the_view_is_compared_with_that_of_the_game_loaded_again(monkeypatch):
    """So whatever the player is shown may not depend on anything that a save leaves out."""
    from game.testkit import checker as module
    game, shown = scene(), []
    monkeypatch.setattr(module, "observe", lambda game: shown.append(1) or {**observe(game), "chance": len(shown)})
    assert check(game) == []
    assert check(game, thorough=True) == ["the player's view is not that of the same game loaded again"]


def test_a_pack_may_be_too_heavy_only_if_a_debug_command_made_it_so():
    game = build("@..")
    game.debug("give", "0:0", 32)
    assert check(game) == []
    game.debug("give", "0:0", 40)
    assert check(game, thorough=True) == []
    game = build("@..", background="quarrier")
    game.character.pack["0:0"] = 37
    assert "the pack weighs 925, and nobody can carry more than 900" in check(game)
    game.debug("stat", "strength", 1)
    assert check(game) == []


def test_who_the_player_was_is_no_turn_to_the_checker():
    game = Game(3)
    checker = Checker(game)
    assert checker() == []
    game.begin("scholar")
    assert checker() == []
    game.step(None)
    assert checker() == []
    assert first_problem(3, game.log) is None and turn_after(Game(3), ("begin", "scholar")) == 0


def test_a_creature_still_there_after_its_death_is_reported():
    game = build("@.g")
    checker = Checker(game)
    checker()
    game.step(None)
    number = game._active_creatures()[0].id
    game.last_events.append({"type": "death", "id": number, "kind": "goblin", "at": (2, 0), "seen": True})
    assert any("died but is still there" in p for p in checker())


def test_terrain_that_cannot_be_reached_is_reported():
    game = Game(1)
    key, everyone = (0, 0), set(game.chunks)
    assert all(check_terrain(game, k, everyone - {k}) == [] for k in game.chunks)
    chunk = game.chunks[key]
    chunk.tiles_grid[:3, :3] = WALL
    chunk.tiles[0] = FLOOR
    assert check_terrain(game, key, set()) == [
        "1 open cells of chunk (0, 0) cannot be reached, such as (0, 0)"
    ]
    chunk.tiles_grid[:, -1] = WALL
    assert "no way leads from chunk (0, 0) to chunk (1, 0)" in check_terrain(game, key, everyone)
    chunk.tiles_grid[:] = WALL
    assert check_terrain(game, key, everyone) == ["chunk (0, 0) has no way through"]


def test_new_chunks_are_judged_once_and_drawn_ones_never(monkeypatch):
    judged = []
    from game.testkit import checker as module
    monkeypatch.setattr(module, "check_terrain", lambda game, key, others: judged.append(key) or [])
    game = Game(1)
    game.debug("tiles", 40, 5, "...")
    checker = Checker(game)
    checker()
    game.debug("teleport", 41, 5)
    checker()
    game.step(None)
    checker()
    assert sorted(judged) == sorted(game.chunks.keys() - {(1, 0)})


# ---- cost ------------------------------------------------------------------


def explored(chunks: int, world: int = 0) -> Game:
    game = Game(9)
    if world:
        game.debug("world", world)
    for i in range(1, chunks // 25 + 1):
        game.debug("teleport", i * 160 + 16, 16)
    game.debug("teleport", 16, 16)
    return game


def lines_run(action) -> int:
    """How many lines of the core and the checker run. Unlike time, it is the same on every run."""
    count = 0
    watched = ("game/core/", "game/testkit/")

    def trace(frame, event, _):
        nonlocal count
        if not any(part in frame.f_code.co_filename.replace(os.sep, "/") for part in watched):
            return None
        count += event == "line"
        return trace

    before = sys.gettrace()
    sys.settrace(trace)
    try:
        action()
    finally:
        sys.settrace(before)
    return count


@pytest.mark.parametrize("world", [0, 3])
def test_work_per_turn_stays_small_and_does_not_grow_with_the_world(world):
    """Counts work, not time, so that a slow machine cannot fail it.

    If a feature is worth more work per turn, raise the budget in the same
    commit, and run the benchmark to see what it costs.
    """
    # Lines a turn. It was about 3,900 at home when this was written. Other worlds hold more creatures.
    budget = 9000 if world else 5200
    turns, costs = 50, []
    for chunks in (25, 400):
        game = explored(chunks, world)
        for other in range(10, 10 + chunks // 40):  # nor with the number of worlds
            game.debug("world", other)
            game.debug("world", world)
        checker = Checker(game, thorough_every=0)
        checker()

        def play_on(game=game, checker=checker):
            for _ in range(turns):
                game.step(None)
                game.fingerprint()
                observe(game)
                checker()

        costs.append(lines_run(play_on) / turns)
    assert max(costs) < budget, costs
    assert costs[1] < costs[0] * 1.3, costs


def test_a_crowd_of_hunters_shares_one_search_for_the_player():
    """The usual way to lose speed is a path search for each creature."""
    costs = []
    for hunters in ("..g...g..", "ggggggggg"):
        game = build("\n".join([hunters] + ["." * 9] * 6 + ["....@...."]))

        def dodge(game=game):
            for direction in "ewew":  # moving, so that the search is repeated every turn
                game.step(("move", direction))

        costs.append(lines_run(dodge) / 4)
    assert costs[1] < 1.5 * costs[0], costs


def test_the_checker_never_scans_the_explored_world():
    class NoScan(dict):
        def _refuse(self):
            raise AssertionError("scanned every chunk")

        __iter__ = keys = values = items = _refuse

    game = explored(50)
    checker = Checker(game, thorough_every=0)
    game.chunks = game.world.chunks = NoScan(game.chunks)
    for _ in range(20):
        assert checker() == []
        game.step(None)


# ---- scenarios -------------------------------------------------------------

ROOM = """
    #####
    #@.g#
    #..G#
    #####
"""


def test_a_scenario_holds_exactly_what_was_drawn():
    game = build(ROOM, hp=5, legend={"G": {"kind": "goblin", "hp": 2, "alert": 6}})
    assert (game.player.x, game.player.y, game.player.hp) == (1, 1, 5)
    assert [(c.x, c.y, c.hp, c.alert) for c in game._active_creatures()] == [(3, 1, 6, 0), (3, 2, 2, 6)]
    wall, open_ = [0] * 7, [0, 0, 1, 1, 1, 0, 0]
    assert game.window("tiles", -1, -1, 7, 6).tolist() == [wall, wall, open_, open_, wall, wall]
    assert game.turn == 0
    assert check(game, thorough=True) == []


def test_a_scenario_replays_and_saves_like_any_run():
    game = build(ROOM.replace("G", "g"), seed=5)
    bot = BOTS["explorer"](5)
    for _ in range(30):
        game.step(bot(observe(game)))
    assert replay(5, game.log).fingerprint() == game.fingerprint() == copy(game).fingerprint()


def test_nothing_gets_into_or_out_of_a_scenario():
    row = "." * CHUNK
    rows = [row] * 5 + [".g..g" + row[5:]] + [row] * 10 + ["@" + row[1:]] + [row] * 15
    game = build("\n".join(rows), hp=1)
    game.debug("die")
    for _ in range(2000):
        game.step(None)
    inside = game._active_creatures()
    assert len(inside) == 2
    assert all(0 <= c.x < CHUNK and 0 <= c.y < CHUNK for c in inside)
    assert len(game.chunks) == 25  # and no more world was generated


def test_only_what_is_in_sight_is_known_unless_revealed():
    room = "@.#..\n..#.."
    assert "".join(observe(build(room))["map"]["rows"]).count(",") == 0
    assert "".join(observe(build(room, reveal=True))["map"]["rows"]).count(",") > 0
    seen = build(room).window("seen", -32, -32, 96, 96)
    assert not seen[:, 32 + 3:].any()


def test_a_map_can_cross_chunks():
    game = build("@" + "." * 60, seed=2)
    for _ in range(60):
        game.step(("move", "e"))
        assert check(game) == []
    assert game.player.x == 60


@pytest.mark.parametrize("map, options", [
    ("", {}), ("...", {}), ("@@", {}), ("@x", {}), ("@" + "." * 63, {}), ("@\n" * 64, {}),
    ("@G", {"legend": {"G": {"kind": "elf"}}}), ("@G", {"legend": {"G": {"kind": "goblin", "mood": 1}}}),
    ("@G", {"legend": {"GG": {"kind": "goblin"}}}), ("@", {"legend": {"#": {"kind": "goblin"}}}),
])
def test_a_bad_map_is_refused(map, options):
    with pytest.raises(BadScenario):
        build(map, **options)


def test_an_impossible_scenario_says_why():
    with pytest.raises(IllegalAction, match="hp must be"):
        build("@", hp=99)
    with pytest.raises(IllegalAction, match="alert must be"):
        build("@G", legend={"G": {"kind": "goblin", "alert": 99}})


@pytest.mark.parametrize("text", [
    "map = ", "hp = 3", 'map = "@"\nspeed = 3', 'map = "@"\nturns = "many"', "map = 3",
])
def test_a_bad_scenario_file_is_refused(tmp_path, text):
    path = tmp_path / "bad.toml"
    path.write_text(text)
    with pytest.raises(BadScenario):
        read_file(path)


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_the_scenarios_in_the_repository_run(path, tmp_path, capsys):
    assert main(["scenario", str(path), "--games", "2", "--workers", "1", "--failures", str(tmp_path)]) == 0
    assert "Failures: none" in capsys.readouterr().out


# ---- bots ------------------------------------------------------------------


def test_the_explorer_finds_its_way_through_a_maze():
    game = build("""
        @.#......
        #.#.####.
        #.#.#....
        #...#.###
        #####...g
    """, seed=4)
    bot = BOTS["explorer"](4)
    for _ in range(100):
        game.step(bot(observe(game)))
    assert game._active_creatures() == [] and game.player.alive


def test_the_explorer_stays_out_of_reach_when_hurt_and_rests_after():
    row = "." * 20
    game = build("\n".join([row] * 9 + ["......@..g.........."] + [row] * 9), hp=4)
    bot, seen = BOTS["explorer"](1), []
    for _ in range(12):
        for event in game.step(bot(observe(game))):
            seen.append(event["type"])
    assert "attack" not in seen
    game.debug("remove", *next((c.x, c.y) for c in game._active_creatures()))
    assert [bot(observe(game)) for _ in range(3)] == [("wait",)] * 3


def test_the_explorer_fights_when_cornered():
    game = build("@G", hp=2, legend={"G": {"kind": "goblin", "alert": 6}})
    assert BOTS["explorer"](1)(observe(game)) == ("attack", "e")


def step_with(name: str, game: Game, turns: int, seed: int = 1) -> list[tuple]:
    bot, actions = BOTS[name](seed), []
    for _ in range(turns):
        actions.append(bot(observe(game)))
        game.step(actions[-1])
    return actions


def with_fire(game: Game, *cells) -> Game:
    """Ground that harms, put there behind the log's back."""
    fire = Material("fire", "^", (0, 0, 0), harm=1, element="heat")
    game.nature = _finish(replace(game.nature, materials=(*game.nature.materials, fire)))
    for x, y in cells:
        game.chunks[0, 0].tiles[cell_index(x, y)] = len(game.nature.materials) - 1
    game._dirty.add((0, 0))
    game._look()
    return game


def test_the_explorer_keeps_off_ground_that_it_knows_to_harm():
    # Fire fills the straight way. The other way round is longer.
    drawing = """
        @......
        .#####.
        .#####.
        .......
        ######.
        ######.
        ######.
    """
    for known in (False, True):
        game = with_fire(build(drawing), (2, 0), (3, 0), (4, 0))
        if known:
            felt(game)
        bot, stood = BOTS["explorer"](1), 0
        for _ in range(60):
            game.step(bot(observe(game)))
            stood += game.tile(game.player.x, game.player.y) == 3
        assert stood <= (0 if known else 2)
        assert game.window("seen", 6, 6, 1, 1)[0, 0]


def felt(game: Game) -> None:
    """The player knows what that ground does."""
    game.character.felt[game.nature.keys[-1]] = 1


def with_brush(game: Game, *cells) -> Game:
    """The same with ground that slows."""
    game = with_fire(game, *cells)
    code = len(game.nature.materials) - 1
    brush = Material("brush", ":", (0, 0, 0), slow=True, form="shrub")
    game.nature = _finish(replace(game.nature, materials=(*game.nature.materials[:code], brush)))
    return game


@pytest.mark.parametrize("wide, through", [(2, True), (6, False)])
def test_the_explorer_goes_round_slow_ground_if_that_is_quicker(wide, through):
    # Brush fills the straight way. The way round costs two steps more.
    row = "." * (wide + 2)
    game = build(f"@{row}..\n.{'#' * wide}...\n{row}...", reveal=True)
    with_brush(game, *((x, 0) for x in range(1, wide + 1)))
    bot, code = BOTS["explorer"](1), len(game.nature.materials) - 1
    felt(game)
    bot._learn(observe(game))
    bot._remember(observe(game))
    path = bot._path(observe(game), lambda cell, _: cell == (wide + 1, 0))
    assert (sum(game.tile(*cell) == code for cell in path) > 0) == through


def test_the_explorer_walks_round_what_is_rooted_instead_of_running_from_it():
    # It stands before the only gap in a wall, and what lies beyond cannot be seen from this side.
    row, gap = "." * 14 + "#" + "." * 11, "." * 26
    game = build("\n".join([row] * 4 + [gap, "@.....G" + "." * 19, gap] + [row] * 4), legend={"G": {"kind": "goblin"}})
    vine = replace(game.nature.species["goblin"], movement="stays", reach=2, notices=15, hp=60, memory=30)
    game.nature = _finish(replace(game.nature, species={"goblin": vine}))
    creature = game._active_creatures()[0]
    creature.hp, creature.alert = 60, 5
    step_with("resident", game, 60)
    assert game.window("seen", 15, 0, 1, 1)[0, 0]  # it has seen what lies beyond
    assert game.player.alive and game.player.x > 8


def test_the_explorer_covers_ground_in_every_climate():
    """Woods, thorns and brush neither stop it nor make it dither."""
    numbers = {}
    for number in range(1, 80):
        numbers.setdefault(nature(2, number).climate, number)
    assert len(numbers) == 7
    for climate, number in numbers.items():
        result = play(Job(2, "resident", 400, world=number, waking=True, checking=False))
        assert result.failure is None and result.chunks >= 4, (climate, number, result)


def test_the_explorer_crosses_harm_when_there_is_no_other_way_but_not_when_weak():
    game = with_fire(build("@..........\n###########"), (4, 0), (5, 0))
    felt(game)
    game.debug("tiles", 11, 0, "..........")
    step_with("explorer", game, 25)
    assert game.player.x > 5
    game = with_fire(build("@..........\n###########"), (4, 0), (5, 0))
    felt(game)
    game.debug("tiles", 11, 0, "..........")
    game.debug("hp", 12)
    assert set(step_with("explorer", game, 40)[4:]) == {("wait",)}


def test_the_explorer_leaves_alone_what_leaves_it_alone():
    game = build("@.g......")
    game.nature = _finish(replace(game.nature, species={"goblin": replace(game.nature.species["goblin"],
                                                                         temper="calm")}))
    actions = step_with("explorer", game, 1)
    assert actions[0][0] != "attack" and observe(game)["creatures"][0]["mood"] == "unaware"
    game = build("@g")  # but not if it bars the only way
    game.nature = _finish(replace(game.nature, species={"goblin": replace(game.nature.species["goblin"],
                                                                         temper="calm")}))
    assert ("attack", "e") in step_with("explorer", game, 3)


def test_the_explorer_learns_how_dangerous_a_kind_is():
    bot = BOTS["explorer"](1)
    foe = {"kind": "beast", "hp": 10}
    guess = bot._cost([foe])
    game = build("@")
    view = observe(game)
    for damage, change in ((9, 1), (0, -1)):
        bot.wounds.clear()
        for turn in range(1, 6):
            hit = {"type": "attack", "id": 5, "kind": "beast", "target": 0, "at": (0, 0), "damage": damage,
                   "far": False}
            bot._learn({**view, "turn": turn, "events": [hit]})
        assert (bot._cost([foe]) > guess) == (change > 0)
    assert bot._cost([foe, foe]) > 2 * bot._cost([foe])  # the second goes on hitting while the first dies


def test_the_explorer_takes_a_portal_after_a_while_and_not_the_one_it_came_by():
    game, bot = Game(2), BOTS["explorer"](2)  # a seed without a creature that kills in one blow
    entered, arrived = [], {0: 0}
    for _ in range(1500):
        game.debug("hp", 20)  # nothing may stop it
        action = bot(observe(game))
        if action == ("enter",):
            assert game.turn - arrived[game.world.number] >= 150
            entered.append((game.world.number, game.player.x, game.player.y))
        game.step(action)
        arrived.setdefault(game.world.number, game.turn)
    assert len(game.worlds) >= 3
    assert len(set(entered)) == len(entered)  # each portal once
    settled = Game(3)
    step_with("resident", settled, 600, seed=3)
    assert list(settled.worlds) == [0]


def test_the_explorer_wakes_up_and_goes_on():
    game, bot = Game(3), BOTS["explorer"](3)
    game.step(bot(observe(game)))
    game.debug("die")
    assert bot(observe(game)) == ("respawn",)
    game.step(("respawn",))
    assert step_with("explorer", game, 10)


def test_the_explorer_leaves_a_world_that_keeps_killing_it():
    game, bot, actions = Game(3), BOTS["explorer"](3), []
    game.debug("world", 5)
    for _ in range(2):
        game.debug("die")
        actions += [bot(observe(game))]
        game.step(actions[-1])
        actions += [bot(observe(game))]
        game.step(actions[-1])
    assert actions[0] == actions[2] == ("respawn",) and actions[1] != ("enter",) == actions[3]


def test_the_explorer_does_not_wait_for_health_that_never_comes():
    game = build("\n".join(["." * 30] * 20 + ["@" + "." * 29]), hp=5)
    game.nature = replace(game.nature, regen=0)
    actions = step_with("explorer", game, 60)
    assert actions.count(("wait",)) == 25 and actions[30][0] == "move"


def test_the_explorer_minds_only_the_hunters_that_are_near():
    row = "." * 40
    for distance, minds in ((13, True), (16, False)):
        game = build("\n".join([row] * 3 + ["@" + "." * (distance - 1) + "G" + "." * (39 - distance)] + [row] * 3),
                     legend={"G": {"kind": "goblin", "alert": 6}})
        view, bot = observe(game), BOTS["explorer"](1)
        assert view["creatures"][0]["mood"] == "hunting"
        assert (bot(view) == ("wait",) and bot.waited == 1) == minds, distance


def test_the_explorer_now_and_then_studies_and_gathers_and_finishes_what_it_began():
    result = play(Job(4, "resident", 800, world=5, waking=True))
    assert result.failure is None
    assert 2 < result.events["study"] < 60 and 2 < result.events["gather"] < 60 and result.events["work"] > 10
    assert {"stone", "plants"} & result.gathered.keys()


def test_the_random_bot_tries_every_verb_and_still_walks():
    game, bot, verbs = Game(4), BOTS["random"](4), []
    game.debug("world", 5)
    for _ in range(400):
        action = bot(observe(game))
        verbs.append(action[0])
        game.step(action)
    count = {verb: verbs.count(verb) for verb in set(verbs)}
    assert count.keys() >= {"move", "wait", "gather", "study", "drop"}
    assert count["move"] > max(n for verb, n in count.items() if verb != "move")


def test_the_forager_lives_off_the_land():
    healed = 0
    for seed in range(1, 4):
        result = play(Job(seed, "forager", 500, world="random", waking=True, background="herbalist"))
        assert result.failure is None
        assert result.gathered["plants"] > 5 and result.events["study"] > 30
        assert sum(result.skills.values()) > 15 and result.skills["botany"] >= 4
        healed += result.events.get("eat", 0)
    assert healed > 5


def forager_with(hp: int, **pack) -> tuple:
    """What it does with that in its pack: a herb that mends, harms or does nothing, and may be known to."""
    herbs = {}
    for number in range(1, 99):
        for code, m in enumerate(nature(1, number).materials):
            if m.form in ("fern", "flower", "fungus"):
                herbs.setdefault("mends" if m.mend else "harms" if m.harm else "nothing", (f"{number}:{code}", m.name))
    game, names = build("@"), {}
    game.debug("hp", hp)
    for name, count in pack.items():
        what, _, known = name.partition("_")
        item, herb = herbs[what]
        names[item] = name
        game.debug("give", item, count)
        if known:
            game.character.felt[f"{item.partition(':')[0]}:{herb}"] = 1
    verb, *rest = BOTS["forager"](1)(observe(game))
    return verb, names.get(rest[0]) if rest else None


def test_the_forager_eats_what_it_knows_to_heal_when_hurt_and_tries_the_unknown_when_well():
    assert forager_with(8, nothing_known=1, mends_known=2) == ("eat", "mends_known")
    assert forager_with(8, harms_known=1)[0] != "eat" and forager_with(20, harms_known=1)[0] != "eat"
    assert forager_with(20, harms=1) == ("eat", "harms")  # it cannot know
    assert forager_with(8, harms=1)[0] != "eat"  # but it takes no such risk when weak


def test_the_forager_drops_the_heaviest_when_its_pack_fills_up():
    game = build("@")
    game.debug("give", "0:0", 11)
    game.debug("give", "0:1", 3)
    bot = BOTS["forager"](1)
    assert [a for a in step_with("forager", game, 40) if a[0] == "drop"] == [("drop", "0:0", 11)]
    assert bot._lighten(observe(game)) is None


def test_the_explorer_covers_more_ground_than_the_random_bot():
    explorer, random = (play(Job(1, name, 500)) for name in ("resident", "random"))
    assert explorer.chunks > 2 * random.chunks


@pytest.mark.parametrize("name", BOTS)
def test_a_bot_never_changes_what_it_is_shown(name):
    game, bot = Game(2), BOTS[name](2)
    for _ in range(100):
        view = observe(game)
        before = json.dumps(view)
        action = bot(view)
        assert json.dumps(view) == before
        game.step(action)


# ---- batches and failures --------------------------------------------------


def test_the_number_of_workers_does_not_change_the_results(tmp_path):
    options = {"games": 4, "turns": 200, "folder": tmp_path}
    alone = run_batch("explorer", **options)
    assert alone == run_batch("explorer", workers=2, **options)
    assert [r.seed for r in alone] == [1, 2, 3, 4]


@pytest.fixture
def broken_move(monkeypatch):
    """A core that loses track of the cell it moved a creature from, now and then."""
    original = Game._move_creature

    def move(self, creature, species, x, y):
        original(self, creature, species, x, y)
        if self.turn == 40:
            creature.hp = 0
            self._dirty.add((creature.x // CHUNK, creature.y // CHUNK))

    monkeypatch.setattr(Game, "_move_creature", move)
    yield
    monkeypatch.undo()


def test_a_failed_check_leaves_a_file_that_shows_it_again(broken_move, monkeypatch, tmp_path, capsys):
    failure = run_batch("random", games=1, turns=100, folder=tmp_path)[0].failure
    assert failure["turn"] == 40 and "has 0 of " in failure["problems"][0]
    assert failure["reproduced"] and failure["opens"]
    # The file is an ordinary save of the turn before.
    assert load(failure["file"]).turn == 39
    assert main(["check", "--save", failure["file"]]) == 1
    assert "has 0 of " in capsys.readouterr().out
    monkeypatch.undo()  # the bug is fixed
    assert main(["check", "--save", failure["file"]]) == 0
    assert "no longer happens" in capsys.readouterr().out


def test_a_crash_is_recorded_and_the_batch_goes_on(monkeypatch, tmp_path, capsys):
    original = Game._world_acts

    def act(self):
        if self.seed == 2 and self.turn == 30:
            raise KeyError("lost")
        original(self)

    monkeypatch.setattr(Game, "_world_acts", act)
    results = run_batch("random", games=3, turns=50, folder=tmp_path)
    assert [bool(r.failure) for r in results] == [False, True, False]
    failure = results[1].failure
    assert failure["turn"] == 30 and "KeyError" in failure["problems"][0] and failure["reproduced"]
    assert load(failure["file"]).turn == 29
    report = summary(results, 50)
    assert "FAILURES: 1 of 3" in report and "seed 2, turn 30" in report and failure["file"] in report
    assert main(["run", "--games", "3", "--turns", "50", "--workers", "1", "--failures", str(tmp_path)]) == 1


def test_a_problem_only_a_thorough_check_sees_is_pinned_to_its_turn(monkeypatch, tmp_path):
    original = Game.step

    def step(self, action=None):
        events = original(self, action)
        if self.turn == 57:
            self._visible = bytes(len(self._visible))
        return events

    monkeypatch.setattr(Game, "step", step)
    failure = play(Job(1, "idle", 300, setup={"map": "@"}, folder=tmp_path)).failure
    assert "what the player sees is stale" in failure["problems"][0]
    assert failure["turn"] == 57 and failure["reproduced"]


def test_a_bot_that_crashes_or_cheats_is_a_failure_too(monkeypatch, tmp_path, capsys):
    class Cheat(BOTS["idle"]):
        def __call__(self, view):
            return ("move", "up")

    class Crash(BOTS["idle"]):
        def __call__(self, view):
            return view["treasure"]

    monkeypatch.setitem(BOTS, "cheat", Cheat)
    monkeypatch.setitem(BOTS, "crash", Crash)
    cheat = play(Job(1, "cheat", 10, folder=tmp_path)).failure
    assert "not a direction" in cheat["problems"][0] and cheat["reproduced"] and not cheat["in_bot"]
    crash = play(Job(1, "crash", 10, folder=tmp_path)).failure
    assert crash["in_bot"] and crash["opens"] and "treasure" in crash["problems"][0]
    assert main(["check", "--save", crash["file"]]) == 1
    assert "The bot crashed" in capsys.readouterr().out


def test_a_game_that_cannot_even_start_is_a_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(Game, "_look", lambda self: 1 / 0)
    failure = play(Job(1, "random", 10, folder=tmp_path)).failure
    assert "ZeroDivisionError" in failure["problems"][0] and not failure["opens"]


def test_a_worker_that_dies_costs_only_its_own_game(tmp_path):
    # A real death of a real process, in a script of its own.
    code = """if True:
        import os
        from game.testkit import BOTS, run_batch
        class Killer(BOTS["random"]):
            def __init__(self, seed):
                super().__init__(seed)
                if seed == 2:
                    os._exit(3)
        BOTS["killer"] = Killer
        if __name__ == "__main__":
            results = run_batch("killer", games=3, turns=20, workers=2)
            print([(r.seed, r.turns, bool(r.failure)) for r in results])
    """
    script = tmp_path / "script.py"
    script.write_text(code)
    out = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True,
                         check=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert out.stdout.strip() == "[(1, 20, False), (2, 0, True), (3, 20, False)]"


def test_a_game_goes_on_after_a_death_only_if_asked(tmp_path):
    options = {"turns": 400, "world": 1, "checking": False, "folder": tmp_path}
    # A seed on which it dies early enough to die again.
    seed = next(seed for seed in range(1, 40) if play(Job(seed, "walker", **options)).turns < 200)
    ended, went_on = play(Job(seed, "walker", **options)), play(Job(seed, "walker", waking=True, **options))
    assert not ended.alive and ended.deaths == 1 and ended.turns == ended.first_death == ended.lifespan < 400
    assert went_on.deaths > 1 and went_on.turns >= 400
    assert went_on.first_death == went_on.lifespan == ended.first_death
    assert went_on.failure is None and ended.worlds == went_on.worlds == [1]


def test_games_start_in_the_world_they_are_told_to(tmp_path):
    options = {"games": 3, "turns": 20, "folder": tmp_path}
    assert [r.worlds for r in run_batch("idle", world=5, **options)] == [[5]] * 3
    worlds = [r.worlds[0] for r in run_batch("idle", world="random", **options)]
    assert len(set(worlds)) == 3 and worlds == [r.worlds[0] for r in run_batch("idle", world="random", **options)]


def test_ground_counts_as_a_killer_and_creatures_killed_by_others_are_not_the_players(monkeypatch, tmp_path):
    original = Game.step

    def step(self, action=None):
        events = original(self, action)
        if self.turn == 3:
            events += [{"type": "death", "id": 0, "at": (0, 0), "killer": "ash"},
                       {"type": "death", "id": 7, "kind": "goblin", "at": (0, 0), "killer": "goblin"},
                       {"type": "death", "id": 8, "kind": "goblin", "at": (0, 0), "killer": "you"}]
        return events

    monkeypatch.setattr(Game, "step", step)
    result = play(Job(1, "idle", 5, setup={"map": "@"}, folder=tmp_path))
    assert (result.killers, result.kills, result.eaten) == ({"ash (ground)": 1}, {"goblin": 1}, 1)


def test_the_turn_of_a_failure_counts_steps_that_take_two_turns(monkeypatch, tmp_path):
    number = next(n for n in range(1, 200) if any(m.slow for m in nature(1, n).materials)
                  and play(Job(1, "walker", 300, world=n, waking=True, checking=False)).turns > 300)
    original = Game._world_acts

    def act(self):
        if self.turn == 250:
            self.player.hp = 99
        original(self)

    monkeypatch.setattr(Game, "_world_acts", act)
    failure = play(Job(1, "walker", 300, world=number, waking=True, folder=tmp_path)).failure
    assert failure["reproduced"] and failure["turn"] in (249, 250)
    assert load(failure["file"]).turn == failure["turn"] - 1


# ---- the survey ------------------------------------------------------------


def test_the_survey_tells_worlds_apart(tmp_path):
    entries = survey(7, range(1, 5), games=2, turns=60)
    assert [e.number for e in entries] == [1, 2, 3, 4] and not any(e.failures for e in entries)
    for entry in entries:
        world = nature(7, entry.number)
        assert (entry.name, entry.sight, entry.regen) == (world.name, world.sight, world.regen)
        assert entry.climate == world.climate and entry.games == 2 and 0 <= entry.survived <= 2
        assert all(0 <= share <= 1 for share in (entry.harm, entry.slow, entry.water, entry.rock, entry.trees))
        assert bool(entry.water) == bool(world.deep)
        assert len(entry.plants) == sum(m.form in FORMS_OF_PLANTS for m in world.materials)
        assert len(entry.species) + len(entry.absent) == len(world.species) - 1  # goblins live at home
    assert entries == survey(7, range(1, 5), games=2, turns=60, workers=2)
    assert len({e.creatures for e in entries}) > 1


def test_the_survey_points_out_what_looks_like_a_mistake():
    entry = describe(7, 4)
    assert entry.odd == [] and entry.room > 1000 and "ODD" not in line(entry)
    bad = replace(entry, room=9, water=0.7, rock=0.7, slow=0.7, harm=0.7, absent=["dun wolf"])
    found = _oddities(bad, 0.7, set(), ("pale eel",))
    assert len(found) == 9 and "homeless: dun wolf" in found and "only 9 dry cells around the gate" in found
    assert "ODD: " in line(replace(bad, odd=found))
    assert _oddities(entry, 0.5, {"pale eel"}, ("pale eel",)) == []
    world = nature(7, 4)
    assert f"4 {world.name}: {world.climate}, sight {world.sight}," in line(entry)
    assert all(b.name in line(entry) for b in world.biomes)


def test_the_room_around_the_gate():
    open_ = np.array([[1, 1, 0, 1], [0, 1, 0, 1], [1, 0, 1, 1]], bool)
    assert [_room(open_, at) for at in ((0, 0), (0, 3), (2, 0), (0, 2))] == [3, 4, 1, 0]


def test_a_species_in_short():
    species = nature(7, 1).species["goblin"]
    assert in_short(species) == "goblin 6hp 1-3 hunter"
    strange = replace(species, speed=3, movement="flies", reach=4, drains=True, scent=True, temper="calm")
    assert in_short(strange) == "goblin^>*! 6hp 1-3 x1.5 calm"


def test_the_survey_on_the_command_line(tmp_path, capsys):
    out = tmp_path / "worlds.json"
    options = ["--seed", "7", "--first", "3", "--worlds", "3", "--games", "1", "--turns", "30", "--workers", "1"]
    assert main(["survey", *options, "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert text.startswith("Worlds 3 to 5 of seed 7, 1 explorers in each for up to 30 turns")
    lines = [line for line in text.splitlines() if " | " in line and not line.startswith("     ")]
    assert [line.split()[0] for line in lines] == ["3", "4", "5"]
    assert "Difficulty" in text and "Failures: none" in text
    assert [entry["number"] for entry in json.loads(out.read_text())] == [3, 4, 5]
    assert main(["survey", "--worlds", "2", "--games", "0"]) == 0
    assert "alive" not in capsys.readouterr().out.split("\n\n")[1]


def test_a_run_with_nobody_acting(tmp_path):
    result = play(Job(7, "idle", 500, away=True, folder=tmp_path))
    assert result.turns == 500 and result.failure is None and set(result.events) == {"move"}


# ---- reports and command line ----------------------------------------------


def test_quartiles():
    assert quartiles([5]) == (5, 5, 5)
    assert quartiles([5, 1, 3, 2, 4]) == (2, 3, 4)


def test_the_summary():
    results = [
        Result(1, 100, True, 9, kills={"goblin": 2}, chunks=3, distance=40, seconds=0.5),
        Result(2, 40, False, 0, 40, {"goblin": 1}, chunks=1, distance=5, seconds=0.2),
    ]
    assert summary(results, 100, 0.7) == """\
Survived: 1 of 2 (killed by: goblin 1)
Lifespan: median 40 turns, middle half 40 to 40; survivors count as the limit
Kills: goblin 2, 1.0 per game
Explored: median 1 chunks entered, furthest 5 steps from the start
Speed: 200 turns/s per process; 140 turns in 0.7 s, 200 turns/s overall
Failures: none"""


def test_the_summary_tells_what_became_of_the_character():
    results = [
        Result(1, 100, skills={"botany": 3, "fighting": 1}, stats={"wits": 6, "agility": 5},
               gathered={"plants": 5, "wood": 3}),
        Result(2, 100, skills={"botany": 4}, stats={"wits": 6, "agility": 5}, gathered={"plants": 1}),
        Result(3, 100, skills={"botany": 6}, stats={"wits": 5, "agility": 5}, killers={"plumcap (food)": 1},
               first_death=50),
    ]
    text = summary(results, 100)
    assert "Skills: median botany 4; base stats +1 points in all" in text
    assert "Gathered: plants 6, wood 3, 3.0 pieces per game" in text and "(killed by: food 1)" in text


def test_a_death_by_eating_is_told_from_one_by_the_ground(monkeypatch, tmp_path):
    number, code = next((n, i) for n in range(1, 99) for i, m in enumerate(nature(1, n).materials)
                        if m.harm and m.form == "fungus")
    item = f"{number}:{code}"

    class Glutton(BOTS["idle"]):
        def __call__(self, view):
            return ("eat", item)

    original = Job.start

    def start(self):
        game = original(self)
        game.debug("give", item, 30)
        return game

    monkeypatch.setattr(Job, "start", start)
    monkeypatch.setitem(BOTS, "glutton", Glutton)
    result = play(Job(1, "glutton", 50, setup={"map": "@"}, folder=tmp_path))
    assert result.failure is None and result.turns == 7  # 20 health, and 3 a bite
    assert result.killers == {f"{nature(1, number).materials[code].name} (food)": 1}


def test_how_characters_come_along(capsys):
    marks = (50, 100, 200)
    results = run_batch("forager", 2, 200, world="random", waking=True, background="scholar", marks=marks)
    for result in results:
        assert tuple(result.growth) == marks
        levels = [sum(result.growth[mark]["skills"].values()) for mark in marks]
        assert levels == sorted(levels) and levels[-1] > 4
        assert result.growth[50]["stats"]["wits"] == 7
    text = growth({"scholar": results})
    assert "scholar            50    100    200" in text and "  wits              7      7      7" in text
    assert "agility" not in text and "Failures: none" in text
    options = ["--games", "1", "--marks", "60", "30", "--background", "hunter", "--world", "0", "--workers", "1"]
    assert main(["growth", *options]) == 0
    out = capsys.readouterr().out
    assert "1 x forager bot for each background" in out and "hunter             30     60" in out
    assert "scholar" not in out


def test_a_batch_may_begin_with_a_background():
    game = Job(1, "idle", 5, background="hunter").start()
    assert game.log[0] == ("begin", "hunter")
    chosen = [Job(seed, "idle", 5, background="random").start().character.background for seed in range(1, 12)]
    assert len(set(chosen)) > 3 and chosen == [
        Job(seed, "idle", 5, background="random").start().character.background for seed in range(1, 12)]
    assert Job(1, "idle", 5, setup={"map": "@"}, background="hunter").start().log[0] == ("begin", "hunter")


def test_the_command_line(tmp_path, capsys):
    out = tmp_path / "out.json"
    options = ["--games", "2", "--turns", "30", "--workers", "1", "--verbose", "--json", str(out)]
    assert main(["run", *options]) == 0
    text = capsys.readouterr().out
    assert text.startswith("2 x random bot, seeds 1 to 2, up to 30 turns, checked every turn")
    assert [r["turns"] for r in json.loads(out.read_text())] == [30, 30]
    assert main(["world", "--seed", "7", "--turns", "50"]) == 0
    assert "Turns: 50" in capsys.readouterr().out
    save = tmp_path / "scene.json"
    assert main(["scenario", str(SCENARIOS[0]), "--setup", str(save)]) == 0
    assert main(["check", "--save", str(save)]) == 0
    assert "no problems" in capsys.readouterr().out
    assert main(["check", "--save", str(tmp_path / "none.json")]) == 2
    assert main(["check", "--save", str(SCENARIOS[0])]) == 2


def test_a_save_that_its_log_does_not_lead_to_is_reported(tmp_path, capsys):
    from game.core import save
    game = Game(3)
    game.step(None)
    game.player.hp = 7  # behind the log's back
    save(game, tmp_path / "x.json")
    assert main(["check", "--save", str(tmp_path / "x.json")]) == 1
    assert "not what its seed and log lead to" in capsys.readouterr().out


def test_the_kit_needs_neither_a_window_nor_the_tests():
    code = ("import game.testkit.cli, sys;"
            "print(any(m.split('.')[0] in ('pygame', 'tests') for m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
