"""Characters, and what they do with things: gather, carry, eat, study, know. One small scene each."""

import json
from dataclasses import replace
from math import isqrt

import pytest

import game.core.worlds as worlds
from game.core import BACKGROUNDS, Game, IllegalAction, copy, doing, examine, load, observe, replay, save
from game.core.character import (
    MOST,
    SKILLS,
    STATS,
    STUDIED_OUT,
    TELLS_ALL,
    TELLS_EFFECT,
    TELLS_MAKE,
    Character,
    next_point,
)
from game.core.kinds import Material, Species, craft_of, toughness
from game.core.rules import CHUNK, MENDING, SIGHT
from game.core.state import DIRECTIONS, FLOOR, PORTAL, cell_index
from game.core.worlds import _BASE, GOBLIN, SOLID, THIN, Biome, Nature, _finish, nature
from game.testkit import BOTS, Checker, check

PLACE = 500  # the number of a world made for these tests
_ANY = (90, 90, 90)
THINGS = (
    Material("loam", ".", _ANY, look="loam", common=True, heavy=15),
    Material("oak", "&", _ANY, form="broadleaf", walk=False, see=False, hard=2, heavy=16, burns=8),
    Material("ironwood", "&", _ANY, form="conifer", walk=False, see=False, hard=7, heavy=26),
    Material("granite", "#", _ANY, form="rock", walk=False, see=False, common=True, hard=7, heavy=27, keen=2),
    Material("obsidian", "#", _ANY, form="rock", walk=False, see=False, common=True, hard=5, heavy=24, keen=10),
    Material("plumcap", "=", _ANY, form="fungus", food=3, heavy=1),
    Material("healfern", ";", _ANY, form="fern", mend=1, heavy=1),
    Material("deathcap", "=", _ANY, form="fungus", harm=1, element="spores", heavy=1, food=2),
    Material("bramble", "^", _ANY, form="thorns", slow=True, harm=1, element="thorns", heavy=1),
    Material("hazel", ":", _ANY, form="shrub", slow=True, heavy=4),
    Material("pool", "-", _ANY, form="shallow", liquid=True, slow=True),
    Material("reed", '"', _ANY, form="tall grass", see=False, heavy=1),
)
CODES = {m.name: len(_BASE) + i for i, m in enumerate(THINGS)} | {"cave rock": 0, "cave floor": FLOOR}
ITEMS = {name: f"{PLACE}:{code}" for name, code in CODES.items()}
OX = Species("dun ox", "o", _ANY, "an ox", hp=40, damage=(2, 6), regen=50, memory=3, temper="calm", scent=True,
             reach=3, drains=True, immune=frozenset({"heat", "cold"}), prey=frozenset({"goblin"}))


@pytest.fixture(autouse=True)
def _place(monkeypatch):
    """World 500 is a bare plain with no creatures, but every material above."""
    imagine = worlds._imagine

    def made(seed, number):
        if number != PLACE:
            return imagine(seed, number)
        return _finish(Nature(
            number=PLACE, name="Testland", key=5, sight=30, regen=0, materials=_BASE + THINGS,
            biomes=(Biome("Plain", FLOOR, 0),), species={"goblin": GOBLIN, "dun ox": OX}, crowding=0,
        ))

    monkeypatch.setattr(worlds, "_imagine", made)
    nature.cache_clear()
    doing._material_of.cache_clear()
    yield
    nature.cache_clear()
    doing._material_of.cache_clear()


def plain(at=(10, 10), background=None, **around) -> Game:
    """The player on the plain, with these things beside it: plain(e="oak")."""
    game = Game(1)
    if background:
        game.begin(background)
    game.debug("world", PLACE)
    game.debug("teleport", *at)
    for name, thing in around.items():
        dx, dy = (0, 0) if name == "here" else DIRECTIONS[name]
        put(game, at[0] + dx, at[1] + dy, thing)
    return game


def put(game: Game, x: int, y: int, thing: str) -> None:
    """Behind the log's back, but leaving nothing stale."""
    game.change_tile(x, y, CODES[thing])


def the(events: list[dict], type_: str) -> dict:
    found = [e for e in events if e["type"] == type_]
    assert len(found) == 1
    return found[0]


def names(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


def material_there(game: Game, x: int, y: int) -> str:
    return game.nature.materials[game.tile(x, y)].name


def refused(game: Game, action: tuple, why: str) -> None:
    """It is refused with that reason, and nothing at all has changed."""
    before = game.fingerprint(), len(game.log), json.dumps(observe(game))
    with pytest.raises(IllegalAction, match=why):
        game.step(action)
    assert (game.fingerprint(), len(game.log), json.dumps(observe(game))) == before


# ---- gathering ---------------------------------------------------------------


def expected_turns(needed: int, strength: int, practice: int) -> int:
    """Worked out turn by turn: 3, and 1 more for each level and each point of strength above 5; at least 1."""
    done = turns = 0
    while done < needed:
        done += max(1, 3 + isqrt((practice + turns) // 10) + strength - 5)
        turns += 1
    return turns


@pytest.mark.parametrize("strength, level", [(5, 0), (8, 0), (2, 0), (5, 4), (3, 6), (20, 10)])
@pytest.mark.parametrize("thing, needed", [("oak", 16), ("ironwood", 56), ("granite", 84), ("obsidian", 60)])
def test_gathering_takes_as_long_as_toughness_strength_and_skill_say(thing, needed, strength, level):
    material = THINGS[CODES[thing] - len(_BASE)]
    craft = craft_of(material.form)
    assert toughness(material) == needed
    game = plain(e=thing)
    game.debug("stat", "strength", strength)
    game.debug("skill", craft, level)
    turns = 0
    while material_there(game, 11, 10) == thing:
        events = game.step(("gather", "e"))
        turns += 1
        if material_there(game, 11, 10) == thing:
            work = observe(game)["character"]["work"]
            assert (work["x"], work["y"], work["needed"]) == (11, 10, needed) and 0 < work["done"] < needed
            assert the(events, "work")["done"] == work["done"]
    assert turns == expected_turns(needed, strength, 10 * level**2)
    assert game.character.work is None and observe(game)["character"]["work"] is None


@pytest.mark.parametrize("thing, level, count", [
    ("oak", 0, 3), ("oak", 3, 4), ("granite", 0, 2), ("granite", 6, 4), ("plumcap", 0, 1), ("reed", 9, 4),
    ("cave floor", 0, 1), ("loam", 9, 1),
])
def test_how_much_is_gathered_and_what_remains(thing, level, count):
    game = plain(e=thing)
    game.debug("stat", "strength", 20)
    craft = craft_of(game.nature.materials[CODES[thing]].form)
    game.debug("skill", craft, level)
    for _ in range(20):
        events = game.step(("gather", "e"))
        if events[-1]["type"] != "work":
            break
    gathered = next(e for e in events if e["type"] == "gather")
    assert (gathered["name"], gathered["at"], gathered["left"]) == (thing, (11, 10), 0)
    assert gathered["count"] == game.character.pack[ITEMS[thing]] == count
    # Soil does not run out. Of all else, the bare ground is left, and light passes again.
    assert material_there(game, 11, 10) == (thing if thing == "loam" else "cave floor")
    assert game.is_free(11, 10) and game.sees(12, 10)
    assert check(game, thorough=True) == []


def test_scooping_soil_teaches_no_craft():
    game = plain(here="loam")
    for _ in range(40):
        game.step(("gather", "here"))
    assert game.character.practice == {} and set(game.character.effort.values()) == {0}


def test_gathering_exercises_its_craft_and_the_field_and_the_stat_behind_them():
    game = plain(e="oak", n="plumcap")
    game.step(("gather", "n"))
    assert game.character.practice == {"foraging": 3, "mycology": 1}  # 2, and 1 for its hardness
    assert game.character.effort == {**dict.fromkeys(STATS, 0), "perception": 3, "wits": 1}
    while material_there(game, 11, 10) == "oak":
        game.step(("gather", "e"))
    assert game.character.practice["woodcutting"] == 6 + 2 + 2  # each turn, and then 2 and its hardness
    assert game.character.met == {f"{PLACE}:plumcap": 1, f"{PLACE}:oak": 1}


@pytest.mark.parametrize("around, action, why", [
    ({"e": "pool"}, ("gather", "e"), "pool cannot be gathered"),
    ({}, ("gather", "up"), "not an action"), ({}, ("gather",), "not an action"), ({}, ("gather", 3), "not an action"),
    ({}, ("take",), "nothing lies here"), ({}, ("take", "oak"), "not an action"),
    ({}, ("drop", ITEMS["oak"], 1), "do not have that many"), ({}, ("drop", ITEMS["loam"], 5), "do not have that many"),
    ({}, ("drop", ITEMS["loam"], 0), "do not have that many"),
    ({}, ("drop", ITEMS["loam"], -1), "do not have that many"), ({}, ("drop", ITEMS["loam"]), "not an action"),
    ({}, ("eat", ITEMS["plumcap"]), "do not have that"), ({}, ("eat", "plumcap"), "do not have that"),
    ({}, ("eat", ITEMS["loam"]), "loam cannot be eaten"), ({}, ("eat", ITEMS["bramble"]), "bramble cannot be eaten"),
    ({}, ("eat",), "not an action"),
    ({}, ("study", 21, 10), "too far away to study; go within 10"), ({}, ("study", 10, -1), "too far away"),
    ({"e": "granite"}, ("study", 12, 10), "cannot see"), ({"e": "pool"}, ("study", 11, 10), "nothing to learn"),
    ({}, ("study", 10), "not an action"), ({}, ("study", "10", "10"), "not an action"),
    ({}, ("study", 9999, 0), "cannot see"),
])
def test_what_cannot_be_done_is_refused_and_changes_nothing(around, action, why):
    game = plain(**around)
    game.debug("give", ITEMS["loam"], 4)
    game.debug("give", ITEMS["bramble"], 1)
    refused(game, action, why)


def test_neither_portals_nor_what_a_creature_stands_on_can_be_gathered():
    game = plain()
    game.debug("spawn", "dun ox", 11, 10)
    refused(game, ("gather", "e"), "a dun ox is in the way")
    game.debug("teleport", 16, 16)
    assert game.tile(16, 16) == PORTAL
    refused(game, ("gather", "here"), "portal cannot be gathered")
    refused(game, ("study", 16, 16), "nothing to learn from portal")


def test_the_dead_do_nothing():
    game = plain(e="oak")
    game.debug("give", ITEMS["plumcap"], 1)
    game.debug("die")
    for action in (("gather", "e"), ("take",), ("drop", ITEMS["plumcap"], 1), ("eat", ITEMS["plumcap"]),
                   ("study", 11, 10)):
        refused(game, action, "dead")


def test_legal_actions_are_what_step_accepts_for_every_verb():
    game = plain(here="hazel", n="oak", ne="granite", e="pool", s="plumcap", sw="bramble", w="reed")
    game.debug("spawn", "dun ox", 11, 11)
    game.debug("spawn", "goblin", 15, 10)
    for thing, count in (("oak", 2), ("plumcap", 3), ("deathcap", 1), ("bramble", 1), ("loam", 1)):
        game.debug("give", ITEMS[thing], count)
    game.step(("drop", ITEMS["oak"], 1))
    legal = game.legal_actions()
    assert len(set(legal)) == len(legal)
    everything = [("take",), ("wait",), ("enter",), ("respawn",)]
    everything += [(verb, name) for verb in ("gather", "move", "attack") for name in ("here", *DIRECTIONS)]
    for item, count in game.character.pack.items():
        everything += [("eat", item), ("drop", item, count), ("drop", item, count + 1)]
    spots = {(10 + dx, 10 + dy) for dx in range(-1, 2) for dy in range(-1, 2)}
    spots |= {(c.x, c.y) for c in game._active_creatures()}
    everything += [("study", *spot) for spot in spots]
    accepted = []
    for action in everything:
        try:
            copy(game).step(action)
            accepted.append(action)
        except IllegalAction:
            pass
    assert sorted(accepted) == sorted(legal)
    assert {a[0] for a in legal} >= {"gather", "take", "drop", "eat", "study", "move", "attack"}


# ---- progress ----------------------------------------------------------------


def begun(game: Game) -> int:
    return game.character.work[3] if game.character.work else 0


def test_progress_is_kept_while_nothing_else_is_gathered():
    game = plain(e="ironwood", s="granite")
    for _ in range(3):
        game.step(("gather", "e"))
    assert begun(game) == 9
    for action in (("wait",), ("move", "w"), ("move", "e"), ("study", 11, 10)):
        game.step(action)
    game.debug("world", 3)  # not even by leaving the world
    assert observe(game)["character"]["work"] is None  # but nothing is said of it there
    game.debug("world", PLACE)
    game = copy(game)
    assert begun(game) == 9 and observe(game)["character"]["work"]["done"] == 9
    game.step(("gather", "e"))
    assert begun(game) == 12


@pytest.mark.parametrize("other", ["s", "here"])
def test_progress_is_lost_by_another_long_job_but_not_by_picking_in_passing(other):
    game = plain(e="ironwood", s="granite", here="loam")
    game.step(("gather", "e"))
    game.step(("gather", other))
    assert game.character.work == ((PLACE, 10, 11, 3) if other == "s" else (PLACE, 11, 10, 3))
    game.step(("gather", "e"))
    assert begun(game) == (3 if other == "s" else 6)


def test_a_wall_drawn_anew_has_not_been_worked_on():
    game = plain(e="granite")
    game.step(("gather", "e"))
    game.debug("tiles", 11, 10, ".")
    assert game.character.work is None and check(game, thorough=True) == []


# ---- piles and packs -----------------------------------------------------------


def test_dropping_and_taking():
    game = plain()
    game.debug("give", ITEMS["oak"], 5)
    game.debug("give", ITEMS["reed"], 2)
    assert names(game.step(("drop", ITEMS["oak"], 2)))[0] == "drop"
    game.step(("drop", ITEMS["reed"], 2))
    game.step(("drop", ITEMS["oak"], 1))
    assert game.character.pack == {ITEMS["oak"]: 2}
    pile = observe(game)["piles"]
    assert pile == [{"x": 10, "y": 10, "items": [
        {"item": ITEMS["reed"], "name": "reed", "count": 2, "form": "tall grass", "colour": _ANY, "accent": None},
        {"item": ITEMS["oak"], "name": "oak", "count": 3, "form": "broadleaf", "colour": _ANY, "accent": None},
    ]}]
    assert examine(observe(game), 10, 10)["pile"] == pile[0]["items"]
    game.step(("move", "e"))
    refused(game, ("take",), "nothing lies here")
    game.step(("move", "w"))
    assert [e["count"] for e in game.step(("take",))] == [2, 3]
    assert game.character.pack == {ITEMS["oak"]: 5, ITEMS["reed"]: 2} and not game.chunks[0, 0].piles
    assert check(game, thorough=True) == []


def test_at_the_edge_of_a_chunk_the_tile_and_the_pile_belong_to_different_chunks():
    game = plain(at=(31, 10), e="granite")
    checker = Checker(game, thorough_every=1)
    assert checker() == []
    game.debug("stat", "strength", 20)
    game.debug("give", ITEMS["granite"], 1150 // 27)  # no room left with ease
    while game.tile(32, 10) == CODES["granite"]:
        game.step(("gather", "e"))
        assert checker() == []
    assert game.tile(32, 10) == FLOOR and game.chunks[1, 0].piles == {}
    assert game.chunks[0, 0].piles == {cell_index(31, 10): {ITEMS["granite"]: 2}}
    refused(game, ("gather", "up"), "not an action")


def test_piles_wait_in_frozen_chunks_and_in_other_worlds():
    game = plain()
    game.debug("give", ITEMS["oak"], 3)
    game.step(("drop", ITEMS["oak"], 3))
    game.debug("teleport", 10 + 8 * CHUNK, 10)
    assert game.chunks[0, 0].frozen_at and observe(game)["piles"] == []
    game.step(("wait",))
    game.debug("world", 2)
    game.step(("wait",))
    assert check(game, thorough=True) == []
    game = copy(game)
    game.debug("world", PLACE)
    game.debug("teleport", 11, 10)
    assert [p["items"][0]["count"] for p in observe(game)["piles"]] == [3]
    game.step(("move", "w"))
    game.step(("take",))
    assert game.character.pack == {ITEMS["oak"]: 3}


def test_a_pile_out_of_sight_is_not_shown_nor_does_it_change_the_view():
    game = plain(at=(10, 10))
    game.debug("give", ITEMS["oak"], 1)
    game.step(("drop", ITEMS["oak"], 1))
    assert len(observe(game)["piles"]) == 1
    game.debug("teleport", 14, 10)
    assert len(observe(game)["piles"]) == 1  # seen from afar
    put(game, 13, 10, "granite")
    view = observe(game)
    assert not game.sees(10, 10) and view["piles"] == [] and examine(view, 10, 10)["pile"] == []
    del game.chunks[0, 0].piles[cell_index(10, 10)]
    assert observe(game) == view


def test_things_of_another_world_keep_what_they_are():
    game = plain()
    game.debug("give", ITEMS["plumcap"], 3)
    game.debug("world", 4)
    game.step(("drop", ITEMS["plumcap"], 1))
    assert observe(game)["piles"][0]["items"][0]["name"] == "plumcap"
    item = observe(game)["pack"][0]
    assert (item["name"], item["world"], item["count"], item["weight"]) == ("plumcap", PLACE, 2, 2)
    game.step(("eat", ITEMS["plumcap"]))
    assert game.character.felt[f"{PLACE}:plumcap"] and not any(k.startswith("4:plum") for k in game.character.met)
    assert check(game, thorough=True) == []


def test_a_full_pack():
    game = plain(e="oak")
    limit = game.character.capacity()
    assert limit == 400  # 150, and 50 for each point of strength
    game.debug("give", ITEMS["oak"], 24)  # 384, so there is room for one more with ease
    while game.tile(11, 10) == CODES["oak"]:
        events = game.step(("gather", "e"))
    gathered = next(e for e in events if e["type"] == "gather")
    assert (gathered["count"], gathered["left"]) == (3, 2) and game.character.pack[ITEMS["oak"]] == 25
    assert doing.load(game) == limit  # gathering never burdens
    game.debug("give", ITEMS["oak"], 24)  # 784 of at most 800
    game.step(("take",))
    assert game.character.pack[ITEMS["oak"]] == 50 and doing.load(game) == 800
    assert doing.pile_here(game) == {ITEMS["oak"]: 1}
    assert ("take",) not in game.legal_actions()
    refused(game, ("take",), "cannot carry any more")
    assert check(game) == []


def test_lighter_things_are_taken_when_the_heavy_ones_no_longer_fit():
    game = plain()
    game.debug("give", ITEMS["granite"], 1)
    game.debug("give", ITEMS["reed"], 5)
    game.step(("drop", ITEMS["granite"], 1))
    game.step(("drop", ITEMS["reed"], 5))
    game.debug("give", ITEMS["loam"], 53)  # 795 of 800
    assert [(e["name"], e["count"]) for e in game.step(("take",))] == [("reed", 5)]


@pytest.mark.parametrize("extra, turns", [(0, 1), (1, 2)])
def test_a_burden_slows_every_step(extra, turns):
    game = plain()
    game.debug("give", ITEMS["oak"], 25)  # just what can be carried with ease
    if extra:
        game.debug("give", ITEMS["reed"], 1)
    before = game.turn
    game.step(("move", "e"))
    assert game.turn - before == turns
    assert game.character.practice.get("athletics", 0) == extra  # and that is exercise
    game.step(("wait",))
    assert game.turn - before == turns + 1


@pytest.mark.parametrize("level, share", [(0, 0), (5, 30), (12, 72), (30, 75)])
def test_athletics_makes_slow_steps_rarer(level, share):
    game = plain()
    game.debug("give", ITEMS["granite"], 20)
    quick = 0
    for i in range(1000):
        game.debug("skill", "athletics", level)
        before = game.turn
        game.step(("move", "we"[i % 2]))
        quick += game.turn == before + 1
        assert game.turn - before in (1, 2)
    assert abs(quick / 10 - share) < 5


# ---- eating -------------------------------------------------------------------


@pytest.mark.parametrize("thing, change", [
    ("plumcap", 3), ("healfern", 5), ("deathcap", -3), ("reed", 0), ("hazel", 0),
])
def test_what_eating_does(thing, change):
    game = plain()
    game.debug("hp", 10)
    game.debug("give", ITEMS[thing], 2)
    assert observe(game)["pack"][0]["effect"] is None and observe(game)["pack"][0]["edible"]
    event = game.step(("eat", ITEMS[thing]))[0]
    assert (event["type"], event["healing"], event["damage"]) == ("eat", max(0, change), max(0, -change))
    assert game.player.hp == 10 + min(0, change) and game.character.mending == max(0, change)
    assert game.character.pack == {ITEMS[thing]: 1}
    effect = {"healfern": "mends", "deathcap": "harms (spores)", "hazel": "slows"}.get(thing, "")
    assert observe(game)["pack"][0]["effect"] == effect  # one bite tells
    put(game, 11, 10, thing)
    assert examine(observe(game), 11, 10)["material"]["effect"] == effect  # also of what grows


def test_eating_heals_no_further_than_full_health():
    game = plain()
    game.debug("hp", 19)
    game.debug("give", ITEMS["healfern"], 2)
    for _ in range(2):
        game.step(("eat", ITEMS["healfern"]))
    for _ in range(30):
        game.step(("wait",))
    assert game.player.hp == 20 and game.character.pack == {} and game.character.mending == 0


def test_food_does_its_good_slowly_and_more_at_once_is_no_better():
    game = plain()
    game.debug("hp", 5)
    game.debug("give", ITEMS["healfern"], 3)
    for _ in range(3):
        game.step(("eat", ITEMS["healfern"]))
    hp, turns = [game.player.hp], 0
    while game.character.mending:
        game.step(("wait",))
        hp.append(game.player.hp)
        turns += 1
    assert set(b - a for a, b in zip(hp, hp[1:], strict=False)) == {0, 1}
    assert game.player.hp <= 5 + 6 + 3 and turns >= 4 * MENDING  # one bite's worth, and what was digested meanwhile
    assert copy(game).fingerprint() == game.fingerprint()


def test_a_last_meal(tmp_path):
    game = plain()
    game.debug("hp", 3)
    game.debug("give", ITEMS["deathcap"], 1)
    events = game.step(("eat", ITEMS["deathcap"]))
    assert names(events) == ["eat", "death"] and events[1]["killer"] == "deathcap"
    assert not game.player.alive and game.legal_actions() == [("respawn",)]
    assert check(game, thorough=True) == [] and copy(game).fingerprint() == game.fingerprint()
    game.step(("respawn",))
    assert game.player.hp == 20 and game.character.felt[f"{PLACE}:deathcap"]  # and one remembers


def test_eating_the_same_weed_for_ever_teaches_nothing_more():
    game = plain()
    game.debug("give", ITEMS["reed"], 60)
    for _ in range(60):
        game.step(("eat", ITEMS["reed"]))
    # Five meals give 30 experience, and with 25 it has nothing left to teach.
    assert game.character.practice == {"botany": 5 * 3} and game.character.effort["wits"] == 15


# ---- studying -------------------------------------------------------------------


@pytest.mark.parametrize("perception, reach", [(5, 10), (1, 2), (8, 16)])
def test_how_far_one_can_study(perception, reach):
    game = plain(at=(2, 10))
    game.debug("stat", "perception", perception)
    assert observe(game)["character"]["study_reach"] == reach
    refused(game, ("study", 2 + reach + 1, 10), "too far")
    game.step(("study", 2 + reach, 10))
    assert game.character.practice == {"soil lore": 4} and game.character.met == {"cave floor": 4}


def test_studying_wears_out():
    game = plain(e="oak")
    told = []
    while ("study", 11, 10) in game.legal_actions():
        told.append(the(game.step(("study", 11, 10)), "study")["now"])
    assert told == ["new to you"] * 2 + ["familiar"] * 5  # not enough to tell what it does
    assert game.character.met == {f"{PLACE}:oak": 28} and game.character.practice == {"forestry": 28}
    refused(game, ("study", 11, 10), "watching oak teaches you nothing more")
    assert STUDIED_OUT == 25


def test_studying_a_creature_from_where_it_does_not_notice():
    game = plain()
    game.debug("spawn", "dun ox", 18, 10)
    ox = game.creature_at(18, 10)
    assert ("study", 18, 10) in game.legal_actions()
    event = game.step(("study", 18, 10))[0]
    assert (event["type"], event["name"]) == ("study", "dun ox") and ox.alert == 0
    assert game.character.practice == {"beast lore": 4} and game.character.met == {f"{PLACE}:dun ox": 4}


# ---- knowledge -------------------------------------------------------------------


@pytest.mark.parametrize("level, met, wits, understanding", [
    (0, 0, 5, 0), (1, 0, 5, 2), (3, 0, 5, 6), (0, 3, 5, 1), (0, 4, 5, 2), (0, 25, 5, 5), (2, 9, 9, 9),
    (0, 0, 4, -1), (0, 0, 7, 1), (0, 0, 6, 0),
])
def test_understanding_comes_from_the_field_the_thing_itself_and_ones_wits(level, met, wits, understanding):
    character = Character()
    character.practice["botany"] = 10 * level * level
    character.met["7:fern"] = met
    character.stats["wits"] = wits
    assert character.understanding("7:fern", "botany") == understanding


def told_of(game: Game, thing: str) -> dict:
    view = observe(game)
    ground = next(m for m in view["materials"].values() if m["name"] == thing)
    assert all(ground[k] == item[k] for item in view["pack"] for k in ground)  # the pack tells just the same
    return ground


@pytest.mark.parametrize("by", ["met", "field"])
def test_facts_and_effects_come_at_the_right_understanding_and_never_earlier(by):
    game = plain(e="deathcap", w="healfern", n="oak", s="obsidian")
    facts = {
        "deathcap": ("mycology", ["0.1 kg a piece", "good to eat"], "harms (spores)"),
        "healfern": ("botany", ["0.1 kg a piece"], "mends"),
        "oak": ("forestry", ["very soft", "1.6 kg a piece", "burns well"], ""),
        "obsidian": ("mineralogy", ["firm", "2.4 kg a piece", "takes a very fine edge"], ""),
    }
    words = {0: "strange to you", 1: "new to you", 2: "new to you", 3: "familiar", 4: "familiar", 8: "familiar",
             9: "well known to you", 10: "well known to you", 11: "something you know inside out",
             12: "something you know inside out"}
    for thing, (field, expected, effect) in facts.items():
        game.character.pack = {ITEMS[thing]: 1}
        thing_key = game.nature.keys[CODES[thing]]
        for understanding, word in words.items():
            if by == "field":
                if understanding % 2:
                    continue
                game.character.met, game.character.practice = {}, {field: 10 * (understanding // 2) ** 2}
            else:
                game.character.met, game.character.practice = {thing_key: understanding**2}, {}
            ground = told_of(game, thing)
            assert ground["known"] == word, (thing, understanding)
            assert ground["facts"] == (expected if understanding >= TELLS_MAKE else []), (thing, understanding)
            assert ground["effect"] == (effect if understanding >= TELLS_EFFECT else None), (thing, understanding)
        # Knowing another field or another thing helps nothing.
        game.character.met, game.character.practice = {"granite": 100}, {"soil lore": 9999}
        assert told_of(game, thing)["facts"] == [] and told_of(game, thing)["effect"] is None


def test_what_a_creature_tells():
    game = plain()
    game.debug("spawn", "dun ox", 18, 10)
    expected = []
    for understanding in range(13):
        game.character.met = {f"{PLACE}:dun ox": understanding**2}
        if understanding == TELLS_MAKE:
            expected = ["minds its own business until it is hurt"]
        if understanding == TELLS_EFFECT:
            expected += ["hits for up to 6 from a distance", "hunts by scent", "heals by what it takes"]
        if understanding == TELLS_ALL:
            expected += ["not hurt by cold, heat", "preys on the goblin"]
        assert observe(game)["creatures"][0]["facts"] == expected, understanding


def test_a_plant_of_one_world_is_not_that_of_another_but_a_rock_is():
    game = plain(e="oak", w="granite")
    for spot in ((11, 10), (9, 10)):
        game.step(("study", *spot))
        game.step(("study", *spot))
    oak, granite = game.nature.materials[CODES["oak"]], game.nature.materials[CODES["granite"]]
    number = next(n for n in range(1, 60) if any(m.name == "granite" for m in nature(1, n).materials))
    game.debug("world", number)
    assert doing.knows_effect(game, granite, "granite") is False
    code = next(i for i, m in enumerate(game.nature.materials) if m.name == "granite")
    assert game.nature.keys[code] == "granite" and game.character.understanding("granite", "mineralogy") == 2
    # An oak that grew here would have to be learned anew.
    game.nature = _finish(replace(game.nature, materials=(*game.nature.materials, oak)))
    assert game.nature.keys[-1] == f"{number}:oak"
    assert game.character.understanding(game.nature.keys[-1], "forestry") == 0
    assert game.character.understanding(f"{PLACE}:oak", "forestry") == 2


def test_learned_things_show_only_what_there_is_to_know():
    """Whoever knows nothing is told of no property, in any world, by any part of the view."""
    for number in range(1, 25):
        game = Game(3)
        game.debug("world", number)
        for code, m in enumerate(game.nature.materials[3:], 3):
            if craft_of(m.form):
                game.debug("give", f"{number}:{code}", 1)
        view = observe(game)
        assert view["pack"]
        for thing in (*view["materials"].values(), *view["pack"], *view["creatures"]):
            assert thing["facts"] == [] and not thing.get("effect"), thing


# ---- growing ---------------------------------------------------------------------


def test_the_curve_of_a_skill():
    character = Character()
    reached = {}
    for practice in range(1, 1001):
        for what, name, level in character.practise("botany", 1):
            assert (what, name) == ("skill", "botany")
            reached[level] = practice
    assert reached == {level: 10 * level * level for level in range(1, 11)}


def test_base_stats_grow_slowly_and_no_further_than_their_limit():
    character = Character()
    assert next_point(5) == 1500 and next_point(6) == 2160
    raised = [i for i in range(1, 3661) if ("stat", "wits", 5 + (i > 1500) + 1) in character.practise("botany", 1)]
    assert raised == [1500, 3660] and character.effort["wits"] == 0
    character.stats["wits"] = MOST - 1
    for _ in range(3):
        character.practise("mycology", next_point(MOST - 1))
    assert character.stats["wits"] == MOST and character.effort["wits"] == 0
    assert character.level("mycology") >= 80  # the skill goes on


def test_a_sharper_eye_sees_further_and_a_loaded_game_agrees():
    game = plain(e="reed")
    seen = {}
    for perception in (1, 5, 10, 20):
        game.debug("stat", "perception", perception)
        seen[perception] = game.sight
    assert seen == {1: 30 * 76 // 100, 5: 30, 10: 39, 20: 57}
    # It may also happen in the middle of a turn, by gathering.
    game.debug("stat", "perception", 5)
    game.character.effort["perception"] = 1499
    events = game.step(("gather", "e"))
    assert {"type": "stat", "name": "perception", "value": 6, "seen": True} in events
    assert game.sight == 31 and game.sees(10, 10 + 30)
    assert check(game, thorough=True) == [] and observe(copy(game)) == observe(game)


def test_sight_has_its_limits():
    game = plain()
    for sight, perception, expected in ((3, 5, 4), (SIGHT, 5, SIGHT), (SIGHT, 20, SIGHT), (SIGHT, 1, 45)):
        game.nature = replace(game.nature, sight=sight)
        game.debug("stat", "perception", perception)
        assert game.sight == expected and check(game) == []


def test_endurance_gives_health():
    game = plain()
    game.character.effort["endurance"] = 1499
    game.debug("give", ITEMS["granite"], 20)
    game.step(("move", "e"))
    assert game.character.stats["endurance"] == 6 and (game.player.max_hp, game.player.hp) == (22, 20)
    game.debug("stat", "endurance", 2)
    assert (game.player.max_hp, game.player.hp) == (14, 14) and check(game) == []


def test_fighting_evasion_and_strength_tell(monkeypatch):
    def fought(**given):
        game = plain()
        game.debug("spawn", "dun ox", 11, 10)
        for name, value in given.items():
            game.debug("stat" if name in STATS else "skill", name, value)
        dealt, taken = [], []
        game.step(("attack", "e"))
        for _ in range(600):
            game.creature_at(11, 10).hp = 40
            game.player.hp = game.player.max_hp
            for skill in ("fighting", "evasion"):
                game.character.practice[skill] = 10 * given.get(skill, 0) ** 2
            for event in game.step(("attack", "e")):
                if event["type"] == "attack":
                    (taken if event["target"] == 0 else dealt).append(event["damage"])
        return sum(map(bool, dealt)) / 6, sum(map(bool, taken)) / 6, max(dealt)

    hits, struck, most = fought()
    assert abs(hits - 75) < 6 and abs(struck - 75) < 6 and most == 5
    hits, struck, _ = fought(fighting=5, evasion=20)
    assert abs(hits - 85) < 6 and abs(struck - 35) < 6
    hits, struck, most = fought(fighting=50, evasion=50, strength=9)  # neither is ever certain
    assert abs(hits - 95) < 4 and abs(struck - 25) < 6 and most == 7
    hits, struck, _ = fought(agility=10)
    assert abs(hits - 85) < 6 and abs(struck - 65) < 6


# ---- backgrounds ----------------------------------------------------------------------


@pytest.mark.parametrize("background", BACKGROUNDS)
def test_who_the_player_was(background, tmp_path):
    game = Game(4)
    events = game.begin(background)
    assert events == [{"type": "begin", "background": background, "seen": True}]
    _, stats, skills = BACKGROUNDS[background]
    view = observe(game)["character"]
    assert view["stats"] == {name: 5 + stats.get(name, 0) for name in STATS} and view["skills"] == skills
    assert view["background"] == background and game.turn == 0 and game.log == [("begin", background)]
    assert game.player.hp == game.player.max_hp == 20 + 2 * stats.get("endurance", 0)
    assert abs(sum(stats.values())) <= 1 and sum(skills.values()) <= 6  # modest
    assert game.sight == 40 * (100 + 6 * stats.get("perception", 0)) // 100
    assert check(game, thorough=True) == []
    game.step(("wait",))
    save(game, tmp_path / "run.json")
    twins = load(tmp_path / "run.json"), copy(game), replay(4, json.loads(json.dumps(game.log)))
    assert {twin.fingerprint() for twin in twins} == {game.fingerprint()}


def test_one_can_only_begin_once_and_first():
    game = Game(4)
    for nobody in ("king", "", None, ["hunter"], 3):
        with pytest.raises(IllegalAction, match="no such background"):
            game.begin(nobody)
    assert game.log == []
    game.begin("hunter")
    after = Game(4)
    after.step(("wait",))
    drawn = Game(4)
    drawn.debug("hp", 5)
    for started in (game, after, drawn):
        before = started.fingerprint(), len(started.log)
        with pytest.raises(IllegalAction, match="before the first turn"):
            started.begin("scholar")
        assert (started.fingerprint(), len(started.log)) == before


# ---- all of it together ------------------------------------------------------------------


@pytest.mark.parametrize("seed, bot, world", [(1, "forager", 0), (2, "forager", 8), (3, "random", 5), (4, "random", 0)])
def test_saves_copies_and_replays_are_exact_through_all_of_it(seed, bot, world, tmp_path):
    game, choose = Game(seed), BOTS[bot](seed)
    game.begin("herbalist")
    if world:
        game.debug("world", world)
    checker = Checker(game, thorough_every=20)
    done = set()
    for _ in range(300):
        done |= set(names(game.step(choose(observe(game)))))
        assert checker() == []
    assert done >= {"gather", "study", "work", "skill"} | ({"drop"} if bot == "random" else {"eat"} if world else set())
    save(game, tmp_path / "run.json")
    twins = load(tmp_path / "run.json"), copy(game), replay(seed, json.loads(json.dumps(game.log)))
    for twin in twins:
        assert twin.fingerprint() == game.fingerprint() and observe(twin) == observe(game)
    for _ in range(40):
        action = choose(observe(game))
        assert len({json.dumps(g.step(action)) for g in (game, *twins)}) == 1
        assert len({g.fingerprint() for g in (game, *twins)}) == 1

    def numbers(value):
        if isinstance(value, (list, tuple)):
            for part in value:
                yield from numbers(part)
        elif not isinstance(value, (str, type(None))):
            yield value

    held = game.character.as_list(), [chunk.piles_in_order() for chunk in game.chunks.values()]
    assert {type(number) for number in numbers(held)} == {int}


def test_asking_what_is_possible_changes_nothing():
    game = plain(here="hazel", n="oak", s="plumcap")
    game.debug("give", ITEMS["plumcap"], 3)
    game.step(("gather", "n"))
    before = game.fingerprint()
    observe(game)
    doing.possible(game)
    assert game.fingerprint() == before
    view = observe(game)
    view["character"]["stats"].clear()
    view["pack"][0]["facts"].append("x")
    view["materials"].popitem()[1]["facts"].append("x")
    assert game.fingerprint() == before and observe(game) != view
    assert "x" not in json.dumps([m["facts"] for m in observe(game)["materials"].values()])


def test_a_skill_belongs_to_a_stat_and_every_material_to_a_craft_or_none():
    assert {stat for stat, _ in SKILLS.values()} == set(STATS)
    for number in range(40):
        for m in nature(3, number).materials:
            craft = craft_of(m.form)
            assert craft is None or craft in SKILLS
            assert (craft is None) == (m.form in ("portal", "shallow", "deep"))
            assert craft is None or (m.heavy > 0 and toughness(m) >= 1)


# ---- seeing past thin cover ------------------------------------------------------------------


def shown(drawing: str, at: tuple[int, int]) -> str:
    """What is seen of a drawing: T oak, " reed, # granite, + the lit cells of bare ground."""
    rows = drawing.split()
    game = plain(at=(at[0] + 5, at[1] + 5))
    things = {"T": "oak", '"': "reed", "#": "granite"}
    for y, row in enumerate(rows, 5):
        for x, glyph in enumerate(row, 5):
            if glyph in things:
                game.chunks[0, 0].tiles[cell_index(x, y)] = CODES[things[glyph]]
    game._look()
    return ["".join("+" if game.sees(x, y) else "." for x in range(5, 5 + len(rows[0])))
            for y in range(5, 5 + len(rows))]


def test_one_sees_past_a_lone_tree_and_a_thin_edge_but_not_through_a_thicket_or_a_rock():
    assert shown(".......\n...T...\n.......", (0, 1)) == ["+" * 7] * 3
    assert shown(".......\n..TTT..\n.......", (0, 1)) == ["+" * 7] * 3  # each has two others beside it at most
    assert shown(".......\n...#...\n.......", (0, 1))[1] == "++++..."
    assert shown("...TT..\n...TT..\n...TT..", (0, 1))[1] == "++++..."
    assert shown('..."""...\n..."""...\n..."""...', (0, 1))[1] == "++++....."
    # Rock counts as cover beside a tree.
    assert shown("...#...\n...T...\n...#...", (0, 1))[1] == "+" * 7
    assert shown("...#...\n...T...\n..##...", (0, 1))[1] == "++++..."


def test_what_hides_a_thing_does_not_depend_on_where_the_window_ends():
    game = plain(at=(10, 10))
    for x in range(20, 30):
        for y in range(5, 16):
            game.chunks[0, 0].tiles[cell_index(x, y)] = CODES["oak"]
    whole = game._clear(0, 0, 32)
    assert (game._clear(24, 8, 5) == whole[8:13, 24:29]).all() and not whole[6:15, 21:29].any()
    assert set(game.nature.cover[:15]) == {0, THIN, SOLID}
