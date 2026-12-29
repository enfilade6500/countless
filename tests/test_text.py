import json

import pytest

from game.agent.cli import _near, main, play_plan
from game.agent.view import (
    character_sheet,
    describe_all,
    describe_cell,
    look,
    offset,
    pack_list,
    parse_action,
    place,
    render,
    resolve,
)
from game.core import Game, IllegalAction, examine, load, observe
from game.core.generate import generate
from game.core.rules import SIGHT
from game.core.state import DIRECTIONS
from game.core.worlds import nature
from game.testkit import build
from game.testkit.bots import WalkerBot


@pytest.mark.parametrize("world", [0, 1, 2, 3, 4])
def test_the_view_holds_only_what_the_player_knows(world):
    game, choose = Game(11), WalkerBot(11)
    if world:
        game.debug("world", world)
    for _ in range(100):
        view = observe(game)
        for c in view["creatures"]:
            assert game.sees(c["x"], c["y"])
        for event in view["events"]:
            assert "seen" not in event
            if event["type"] == "move" and event["id"] != 0:
                ends = [e for e in (event["start"], event["end"]) if e]
                assert ends and all(game.sees(*e) for e in ends)
        left, top = view["map"]["left"], view["map"]["top"]
        for row, line in enumerate(view["map"]["rows"]):
            for column, glyph in enumerate(line):
                x, y = left + column, top + row
                chunk = game.chunks.get((x // 32, y // 32))
                seen = chunk is not None and chunk.seen[(y % 32) * 32 + x % 32]
                assert (glyph != " ") == bool(seen)
                letter = view["map"]["tiles"][row][column]
                if not seen:
                    assert letter == " "
                    continue
                assert letter.isupper() == game.sees(x, y)
                material = game.nature.materials[ord(letter.upper()) - 65]
                assert game.tile(x, y) == ord(letter.upper()) - 65
                assert glyph == ("," if material.glyph == "." and letter.islower() else material.glyph)
        json.dumps(view)
        game.step(choose(view))


@pytest.mark.parametrize("world", [0, 2, 3, 4])
def test_examining_a_cell_tells_only_what_the_player_knows(world):
    game, choose = Game(11), WalkerBot(11)
    if world:
        game.debug("world", world)
    for _ in range(60):
        game.step(choose(observe(game)))
    side = 2 * game.sight - 1  # so that it holds all that is in sight
    view = observe(game, side, side)
    before = json.dumps(view)
    known = set()
    for y in range(game.player.y - 25, game.player.y + 26):
        for x in range(game.player.x - 25, game.player.x + 26):
            found = examine(view, x, y)
            assert (found["x"], found["y"], found["you"]) == (x, y, (x, y) == (game.player.x, game.player.y))
            known.add(found["known"])
            seen = game.window("seen", x, y, 1, 1)[0, 0]
            if found["known"] == "unknown":  # or outside the view
                assert found["material"] is found["creature"] is None and not game.sees(x, y)
                assert describe_cell(found) == "You have not seen that place."
                continue
            assert seen and (found["known"] == "in sight") == game.sees(x, y)
            assert found["material"]["name"] == game.nature.materials[game.tile(x, y)].name
            there = game.creature_at(x, y) if game.sees(x, y) else None
            assert (found["creature"] and found["creature"]["id"]) == (there and there.id)
    assert known == {"unknown", "in sight", "remembered"} and json.dumps(view) == before
    # What lies hidden makes no difference.
    for chunk in game.chunks.values():
        chunk.tiles_grid[chunk.seen_grid == 0] = 0
    for c in game._active_creatures():
        if not game.sees(c.x, c.y):
            c.hp = 1
    assert json.dumps(observe(game, side, side)) == before


def test_a_view_is_cut_from_all_that_is_known_wherever_it_is_centred():
    for world in range(1, 12):
        game = Game(11)
        game.debug("world", world)
        reach = game.sight - 1
        assert reach < SIGHT
        whole, usual = observe(game, 2 * reach + 1, 2 * reach + 1), observe(game)
        assert (len(usual["map"]["rows"][0]), len(usual["map"]["rows"])) == (
            max(33, min(61, 2 * reach + 1)), max(17, min(41, 2 * reach + 1)))
        away = observe(game, 9, 7, at=(16 + reach - 6, 16 - reach + 5))  # far from the player
        for part in (usual, observe(game, 7, 5), away):
            dx, dy = part["map"]["left"] - whole["map"]["left"], part["map"]["top"] - whole["map"]["top"]
            if dx < 0 or dy < 0:
                continue  # a short sight, and a window wider than that
            width = len(part["map"]["rows"][0])
            for layer in ("rows", "tiles"):
                assert part["map"][layer] == [
                    row[dx : dx + width] for row in whole["map"][layer][dy : dy + len(part["map"]["rows"])]]
            assert part["materials"].items() <= whole["materials"].items()
            rest = {k: v for k, v in part.items() if k not in ("map", "materials")}
            assert rest == {k: v for k, v in whole.items() if k not in ("map", "materials")}
        nowhere = observe(game, 5, 5, at=(5000, -5000))
        assert nowhere["map"]["rows"] == [" " * 5] * 5 and nowhere["materials"] == {}


def test_hidden_creatures_do_not_change_the_text():
    game = Game(1)
    before = render(observe(game))
    hidden = next((x, y) for y in range(-20, 50) for x in range(-20, 50)
                  if game.is_free(x, y) and not game.sees(x, y))
    game.debug("spawn", "goblin", *hidden)
    game.last_events = []
    assert render(observe(game)) == before


def test_words():
    assert offset(3, -1) == "3 east, 1 north"
    assert offset(0, 2) == "2 south"
    assert parse_action("Move North-East") == (("move", "ne"), 1)
    assert parse_action(" wait ") == (("wait",), 1)
    assert parse_action("move e 12") == (("move", "e"), 12)


@pytest.mark.parametrize("text", [
    "", "mvoe n", "move", "move up", "wait n", "move e 0", "move e -1", "attack e x",
])
def test_unknown_actions_are_explained(text):
    with pytest.raises(IllegalAction, match="use .*wait.*move DIR"):
        parse_action(text)


def scene(creatures=(), alive=True) -> dict:
    return {
        "turn": 3, "alive": alive, "x": 10, "y": -1, "hp": 5, "max_hp": 20,
        "world": {"number": 9, "name": "Ulbon"}, "place": "Quiet Mire",
        "map": {"left": 8, "top": -3, "rows": ["     ", " #.. ", "#...#", "#,:- ", "     "]},
        "materials": {
            "A": {"name": "wax", "glyph": "#", "walk": False, "effect": None},
            "B": {"name": "peat", "glyph": ".", "walk": True, "effect": ""},
            "C": {"name": "moss", "glyph": ":", "walk": True, "effect": "harms (acid)"},
            "D": {"name": "shallow ink", "glyph": "-", "walk": True, "effect": None},
        },
        "creatures": list(creatures), "events": [], "piles": [],
        "legal_actions": [("wait",), ("move", "n"), ("move", "s")],
    }


def test_the_whole_view():
    goblin = {"id": 4, "kind": "goblin", "x": 11, "y": -2, "hp": 6, "max_hp": 6, "alert": True,
              "mood": "hunting", "glyph": "g", "look": "a wiry goblin"}
    assert render(scene([goblin])) == """\
Turn 3   HP 5/20   Position x=10 y=-1
World 9, Ulbon: Quiet Mire
  x  10
 -2| #.g |
 -1|#.@.#|
  0|#,:- |
@ you   . open ground in sight   , the same, remembered   blank unknown   # wax   : moss, which harms (acid)   - shallow ink   g goblin
x grows east, y grows south
Nearby: goblin #4 HP 6/6, hunting you (1 east, 1 north)
  You see a wiry goblin.
Clear steps: n 1+, ne 0, e 1, se 1+, s 1+, sw 1+, w 1, nw 0
Actions: wait; move n|s"""  # noqa: E501


def test_the_view_after_death():
    text = render(scene(alive=False))
    assert "% your body" in text and "@" not in text
    assert "You are dead. Actions: respawn" in text and "wait" not in text


def test_the_ruler_stands_over_the_right_column():
    game = Game(7)
    lines = render(observe(game)).splitlines()
    column = next(line for line in lines if "@" in line).index("@")
    assert lines[2].index(" 10") + 2 == column - 6  # the player is at x = 16
    assert lines[2].index(" 20") + 2 == column + 4


def test_a_plan_stops_when_something_happens():
    game = Game(7)
    game.debug("spawn", "goblin", 17, 18)
    told, stop = play_plan(game, [("wait",)] * 10)
    assert game.turn == 1 and "noticed you" in stop and told[0].startswith("Turn 1: ")
    before = game.turn
    _, stop = play_plan(game, [("wait",)] * 10)
    assert game.turn < before + 10 and "attacked you" in stop


def test_a_plan_of_attacks_ends_with_the_kill():
    game = Game(7)
    game.debug("spawn", "goblin", 17, 16)
    game.step(("wait",))
    told, stop = play_plan(game, [("attack", "e")] * 50)
    assert "died" in stop and "dies" in " ".join(told)


@pytest.fixture
def cli(tmp_path, capsys):
    def run(*words):
        command, *rest = words
        code = main([command, "--save", str(tmp_path / "run.json"), *rest])
        out = capsys.readouterr()
        return code, out.out, out.err

    return run


def test_playing_from_the_command_line(cli):
    assert cli("view")[0] == 1
    code, out, _ = cli("new", "--seed", "7")
    assert code == 0 and out.startswith("Turn 0") and "Actions: wait" in out
    code, _, err = cli("new", "--seed", "8")
    assert code == 1 and "--force" in err
    code, out, err = cli("act", "wait", "move nowhere")
    assert code == 1 and out == "" and "unknown action" in err
    code, out, _ = cli("act", "wait 2", "attack n", "wait")
    assert code == 0 and "Stopped after 2 of 4: nothing to attack" in out
    code, out, err = cli("act", "attack n")
    assert code == 1 and out == "" and "nothing to attack" in err
    assert cli("view")[1].startswith("Turn 2")


def test_debug_from_the_command_line_takes_negative_numbers(cli):
    cli("new", "--seed", "7")
    code, out, err = cli("debug", "teleport", "-16", "-16")
    assert code == 0, err
    assert "x=-16 y=-16" in out


def seen_cell(**more) -> dict:
    ground = {"name": "nightoak", "glyph": "&", "walk": False, "see": False, "effect": None,
              "look": "a tall tree with grey bark", "facts": [], "known": ""}
    if "familiar" in more:
        ground["known"] = more.pop("familiar")
    found = {"x": 3, "y": 4, "known": "in sight", "material": ground, "creature": None, "you": False, "pile": []}
    return {**found, "material": {**ground, **{k: v for k, v in more.items() if k in ground and k != "known"}},
            **{k: v for k, v in more.items() if k not in ground or k == "known"}}


def test_a_closer_look_in_words():
    assert describe_cell(seen_cell()) == "Nightoak: a tall tree with grey bark. It is in the way."
    assert describe_cell(seen_cell(see=True)).endswith("It is in the way, but one can see past it.")
    assert describe_cell(seen_cell(walk=True)).endswith("One can walk into it, but thick stands hide what is behind.")
    assert describe_cell(seen_cell(known="remembered")).endswith("You remember this; it is out of sight now.")
    turf = {"name": "turf", "look": "turf with daisies", "walk": True, "see": True}
    assert describe_cell(seen_cell(**turf, you=True)) == "You are standing here. Turf with daisies."
    assert describe_cell(seen_cell(**turf, effect="mends")) == "Turf with daisies. You know that it mends."
    assert describe_cell(seen_cell(**turf, effect="")) == "Turf with daisies."  # nothing learned worth telling
    assert describe_cell(seen_cell(name="mud", look="", walk=True, see=True)) == "Mud."
    told = describe_cell(seen_cell(**turf, facts=["firm", "1.5 kg a piece"], familiar="familiar"))
    assert told == "Turf with daisies. What you know of it: firm, 1.5 kg a piece. It is familiar."
    pile = [{"name": "slate", "count": 2}, {"name": "duskfern", "count": 1}]
    assert describe_cell(seen_cell(**turf, pile=pile)) == "Turf with daisies. On it lies 2 x slate, 1 x duskfern."
    wolf = {"look": "a grey wolf. It walks quickly", "hp": 3, "max_hp": 9, "mood": "hunting", "facts": [],
            "known": "strange to you"}
    told = describe_cell(seen_cell(**turf, creature=wolf))
    assert told == ("A grey wolf. It walks quickly. HP 3/9. It is hunting you. It is strange to you. "
                    "Turf with daisies.")
    assert "What you know of it: attacks on sight. It is" in describe_cell(
        seen_cell(**turf, creature={**wolf, "facts": ["attacks on sight"]}))
    assert "It is afraid of you." in describe_cell(seen_cell(creature={**wolf, "mood": "fleeing"}))
    assert "It has not noticed you." in describe_cell(seen_cell(creature={**wolf, "mood": "unaware"}))


def test_looking_by_position_and_by_direction():
    game = Game(7)
    game.debug("world", 3)
    seen = observe(game)
    assert look(seen, 16, 16).startswith("x=16 y=16 (here): You are standing here. ")
    assert place(seen, ["north-east", "2"]) == place(seen, ["18", "14"]) == place(seen, ["NE", "2"]) == (18, 14)
    assert look(seen, 500, -500).endswith("You have not seen that place.")
    assert "(3 west)" in look(seen, *place(seen, ["w", "3"]))
    for words in ([], ["3"], ["up", "3"], ["n", "x"], ["1", "2", "3"], ["a", "b"]):
        with pytest.raises(IllegalAction, match="to look at a place"):
            place(seen, words)


def test_every_cell_of_many_worlds_can_be_told_in_sound_sentences():
    told = set()
    for world in range(1, 25):
        game = Game(5)
        game.debug("world", world)
        view = observe(game)
        for row in range(len(view["map"]["rows"])):
            for column in range(len(view["map"]["rows"][0])):
                told.add(describe_cell(examine(view, view["map"]["left"] + column, view["map"]["top"] + row)))
    assert len(told) > 200
    for text in told:
        assert text[0].isupper() and text.endswith(".") and ".." not in text and "None" not in text, text


def test_what_worlds_do_in_words():
    told = describe_all([
        {"type": "harm", "material": "moss", "element": "acid", "damage": 2},
        {"type": "mend", "material": "ash"},
        {"type": "travel", "world": 9, "name": "Ulbon"},
        {"type": "respawn"},
        {"type": "notice", "id": 4, "kind": "wax moth", "flees": True},
        {"type": "attack", "id": 4, "kind": "ink spitter", "target": 0, "damage": 3, "far": True},
        {"type": "attack", "id": 4, "kind": "ink worm", "target": 5, "target_kind": "dust ox", "damage": 3},
        {"type": "death", "id": 5, "kind": "dust ox", "killer": "ink worm"},
        {"type": "death", "id": 6, "kind": "dust ox", "killer": "something unseen"},
        {"type": "death", "id": 0, "killer": "moss"},
    ])
    assert told == [
        "The moss hurts you for 2 (acid).",
        "The ash mends you.",
        "You step through, into Ulbon.",
        "You wake at the gate.",
        "The wax moth #4 notices you and takes fright.",
        "The ink spitter #4 hits you from afar for 3.",
        "The ink worm #4 hits the dust ox #5 for 3.",
        "The dust ox #5 is killed by the ink worm.",
        "The dust ox #6 is killed by something unseen.",
        "You die, killed by the moss.",
    ]


def test_looking_from_the_command_line_takes_no_turn(cli, tmp_path):
    cli("new", "--seed", "7")
    cli("next")
    before = (tmp_path / "run.json").read_text()
    code, out, _ = cli("look", "16", "16")
    assert code == 0 and out.startswith("x=16 y=16 (here): You are standing here.")
    assert cli("look", "e", "1")[1].startswith("x=17 y=16 (1 east)")
    assert cli("look", "-3", "-4")[0] == 0  # negative numbers are positions, not options
    code, out, err = cli("look", "somewhere")
    assert code == 1 and out == "" and "to look at a place" in err
    assert (tmp_path / "run.json").read_text() == before


@pytest.mark.parametrize("after", [["--save", "FILE"], ["--save=FILE"]])
def test_the_save_may_be_named_after_the_words(after, tmp_path, monkeypatch):
    """It was once ignored there, and the command went to the default run instead."""
    monkeypatch.chdir(tmp_path)
    named = tmp_path / "named.json"
    after = [word.replace("FILE", str(named)) for word in after]
    assert main(["new", "--seed", "7"]) == 0
    assert main(["new", "--seed", "8", "--save", str(named)]) == 0
    default = (tmp_path / "saves/run.json").read_bytes()
    assert main(["debug", "teleport", "-40", "12", *after]) == 0
    assert (load(named).player.x, load(named).player.y) == (-40, 12)
    assert (tmp_path / "saves/run.json").read_bytes() == default
    (tmp_path / "saves/run.json").unlink()
    assert main(["look", "-300", "40", *after]) == 0


def test_jumping_between_worlds_and_waking_up(cli):
    cli("new", "--seed", "7")
    assert "World 1," in cli("next")[1]
    assert "World 2," in cli("next")[1]
    assert "World 1," in cli("prev")[1]
    out = cli("act", "enter", "wait", "wait")[1]
    assert "World 1," not in out and "Stopped after 1 of 3: you are in another world" in out
    assert "World 1," in cli("act", "enter")[1]  # the gate leads back
    assert cli("debug", "die")[0] == 0
    code, _, err = cli("act", "wait")
    assert code == 1 and "dead" in err
    assert "You wake at the gate." in cli("act", "respawn")[1]


def test_an_old_save_is_explained(cli, tmp_path):
    (tmp_path / "run.json").write_text('{"format": 1}')
    code, _, err = cli("view")
    assert code == 1 and "older version" in err and "--force" in err


# ---- things ------------------------------------------------------------------


@pytest.mark.parametrize("text, action, count", [
    ("gather n", ("gather", "n"), 1), ("Gather North-East 20", ("gather", "ne"), 20),
    ("gather here", ("gather", "here"), 1), ("gather here 5", ("gather", "here"), 5), ("take", ("take",), 1),
    ("drop granite", ("drop", "granite"), 1), ("drop king's broom 3", ("drop", "king's broom", 3), 1),
    ("drop 5:12 2", ("drop", "5:12", 2), 1), ("eat Star Cap", ("eat", "star cap"), 1),
    ("study here", ("study", "here"), 1), ("study w", ("study", "w", 1), 1), ("study south 7", ("study", "s", 7), 1),
    ("study -4 12", ("study", -4, 12), 1),
])
def test_reading_what_to_do_with_things(text, action, count):
    assert parse_action(text) == (action, count)


@pytest.mark.parametrize("text", [
    "gather", "gather up", "gather n 0", "gather n x", "take all", "drop", "eat", "study", "study up", "study n x",
    "study 1 2 3", "study 1.5 2",
])
def test_unknown_things_to_do_are_explained(text):
    with pytest.raises(IllegalAction, match="gather DIR.*study DIR STEPS.*drop ITEM.*eat ITEM"):
        parse_action(text)


def holding(**counts) -> Game:
    """At home, with things in the pack."""
    game = Game(7)
    for item, count in counts.items():
        game.debug("give", {"rock": "0:0", "soil": "0:1"}[item], count)
    return game


def test_names_become_items_and_steps_become_places():
    seen = observe(holding(rock=5, soil=2))
    assert resolve(("drop", "cave rock"), seen) == ("drop", "0:0", 5)  # all, if not told how many
    assert resolve(("drop", "0:0", 2), seen) == ("drop", "0:0", 2)
    assert resolve(("eat", "cave floor"), seen) == ("eat", "0:1")
    assert resolve(("study", "ne", 4), seen) == ("study", 20, 12)
    assert resolve(("study", "here"), seen) == ("study", 16, 16)
    assert resolve(("study", 3, 4), seen) == ("study", 3, 4) and resolve(("move", "n"), seen) == ("move", "n")
    for verb in ("eat", "drop"):
        with pytest.raises(IllegalAction, match="you have no granite"):
            resolve((verb, "granite"), seen)


def test_things_in_words():
    told = describe_all([
        {"type": "begin", "background": "wanderer"}, {"type": "begin", "background": "scholar"},
        {"type": "work", "name": "granite", "at": (1, 2), "done": 9, "needed": 84},
        {"type": "gather", "item": "0:0", "name": "granite", "at": (1, 2), "count": 3, "left": 0},
        {"type": "gather", "item": "0:0", "name": "granite", "at": (1, 2), "count": 3, "left": 2},
        {"type": "take", "item": "0:0", "name": "granite", "count": 3},
        {"type": "drop", "item": "0:0", "name": "granite", "count": 1},
        {"type": "eat", "item": "1:8", "name": "duskcap", "healing": 3, "damage": 0},
        {"type": "eat", "item": "1:8", "name": "duskcap", "healing": 0, "damage": 0},
        {"type": "eat", "item": "1:8", "name": "duskcap", "healing": 0, "damage": 3},
        {"type": "study", "name": "grey ox", "at": (1, 2), "now": "familiar"},
        {"type": "skill", "name": "botany", "value": 3}, {"type": "stat", "name": "wits", "value": 6},
    ])
    assert told == [
        "You spent years on the road.",
        "You read about the world before seeing it.",
        "You work at the granite (9 of 84).",
        "You gather 3 x granite.",
        "You gather 3 x granite; 2 would not fit in your pack and lie at your feet.",
        "You take 3 x granite.",
        "You drop 1 x granite.",
        "You eat some duskcap. You feel it doing you good.",
        "You eat some duskcap. Nothing much happens.",
        "You eat some duskcap. It makes you ill: you lose 3.",
        "You study the grey ox. It is familiar.",
        "You are getting better at this: botany is now 3.",
        "You feel a lasting change: your wits is now 6.",
    ]


def test_the_character_and_the_pack_in_words():
    game = Game(7)
    assert character_sheet(observe(game)) == """\
You have not said who you were before.
Base stats: strength 5, agility 5, endurance 5, perception 5, wits 5
You have no skills to speak of yet.
You see 39 cells far, and can study things up to 10 away.
You carry 0 kg of the 40 kg you can carry with ease."""
    assert pack_list(observe(game)) == "Your pack is empty."
    game.begin("herbalist")
    game.debug("give", "0:0", 14)
    game.debug("give", "0:1", 1)
    assert character_sheet(observe(game)) == """\
You are a herbalist.
Base stats: strength 4, agility 5, endurance 5, perception 6, wits 5
Skills:
  botany 3: knowing shrubs, herbs and grasses
  foraging 2: gathering plants whole
  mycology 1: knowing fungi
You see 41 cells far, and can study things up to 12 away.
You carry 36.5 kg of the 35 kg you can carry with ease; the load slows you down."""
    game.character.met["cave rock"] = 9
    assert pack_list(observe(game)) == """\
You carry 36.5 kg of the 35 kg you can carry with ease; the load slows you down.
  14 x cave rock, 35 kg (soft, 2.5 kg a piece)
  1 x cave floor, 1.5 kg"""


def test_plants_that_share_a_name_are_told_apart():
    herb = next(f"{n}:{i}" for n in range(1, 99) for i, m in enumerate(nature(7, n).materials) if m.form == "fungus")
    game = holding(rock=1)
    game.debug("give", herb, 2)
    seen = observe(game)
    plant = next(i for i in seen["pack"] if i["item"] == herb)
    assert f"  2 x {plant['name']}, 0.2 kg; can be tried as food" in pack_list(seen)
    seen["pack"].append({**plant, "item": "500:9", "count": 1, "weight": 1})
    assert f"2 x {plant['name']} [{herb}]" in pack_list(seen) and f"1 x {plant['name']} [500:9]" in pack_list(seen)
    assert resolve(("eat", "500:9"), seen) == ("eat", "500:9")


def rock_beside(game: Game) -> str:
    for name in ("n", "e", "s", "w"):
        dx, dy = DIRECTIONS[name]
        if game.creature_at(16 + dx, 16 + dy) is None:
            game.debug("tiles", 16 + dx, 16 + dy, "#")
            return name
    raise AssertionError


def test_a_plan_of_gathering_ends_when_it_is_done():
    game = holding()
    name = rock_beside(game)
    told, stop = play_plan(game, [("gather", name)] * 40)
    assert "you have gathered the cave rock" in stop and told[-1].endswith("You gather 2 x cave rock.")
    assert 5 < game.turn < 13 and game.character.pack == {"0:0": 2}


def test_a_plan_of_scooping_goes_on_until_the_pack_is_full():
    game = holding(rock=15)  # 37.5 of 40 kg: room for one scoop more
    game.debug("tiles", 17, 16, ".")
    game.step(("move", "e"))
    _, stop = play_plan(game, [("gather", "here")] * 3)
    assert game.character.pack["0:1"] == 1 and "Stopped after 2 of 3: your pack is full" in stop


def test_a_plan_of_eating_stops_at_what_makes_one_ill_and_when_nothing_is_left():
    item, name = next((f"{n}:{i}", m.name) for n in range(1, 99) for i, m in enumerate(nature(7, n).materials)
                      if m.harm and m.form == "fungus")
    game = Game(7)
    game.debug("give", item, 3)
    _, stop = play_plan(game, [("eat", name)] * 3)
    assert stop == f"Stopped after 1 of 3: the {name} made you ill."
    game = holding(soil=1)
    _, stop = play_plan(game, [("drop", "cave floor", 1), ("drop", "cave floor", 1), ("wait",)])
    assert stop == "Stopped after 1 of 3: you have no cave floor."
    assert game.turn == 1


def test_a_plan_does_not_stop_for_what_is_far_away():
    row = "." * 40
    for distance, stops in ((13, True), (20, False)):
        game = build("\n".join([row, "@" + "." * 39, row]))
        plan = [("wait",)] * 3
        game.debug("spawn", "goblin", distance, 1)
        assert observe(game)["creatures"]
        game.step(("wait",))
        near = observe(game)["creatures"][0]
        met = _near(observe(game))
        assert bool(met) == stops, near
        assert play_plan(game, plan)[1] is None  # it was in view when the plan began


def test_things_on_the_command_line(cli):
    code, out, _ = cli("new", "--seed", "7", "--background", "quarrier")
    assert code == 0 and "You cut stone from a hillside." in out
    assert cli("character")[1].startswith("You are a quarrier.")
    assert cli("pack")[1] == "Your pack is empty.\n"
    assert cli("debug", "give", "0:0", "3")[0] == 0
    assert "3 x cave rock, 7.5 kg" in cli("pack")[1]
    code, out, _ = cli("act", "drop cave rock 2", "take")
    assert code == 0 and "You drop 2 x cave rock." in out and "You take 2 x cave rock." in out
    out = cli("act", "drop cave rock 1")[1]
    assert "On the ground (here): 1 x cave rock" in out and "take" in out
    assert "On it lies 1 x cave rock." in cli("look", "16", "16")[1]
    code, out, err = cli("act", "eat cave rock")
    assert code == 1 and "cave rock cannot be eaten" in err
    code, out, err = cli("act", "drop slate")
    assert code == 1 and "you have no slate" in err
    assert cli("debug", "stat", "wits", "12")[0] == 0 and cli("debug", "skill", "botany", "3")[0] == 0
    assert "wits 12" in cli("character")[1] and "botany 3" in cli("character")[1]
    assert cli("debug", "skill", "botany", "300")[0] == 1


def test_things_in_the_loop(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "run.json")
    main(["new", "--save", path, "--seed", "7"])
    main(["debug", "--save", path, "give", "0:0", "2"])
    before = load(path).fingerprint()
    capsys.readouterr()
    lines = iter(["character", "pack", "look e 300", "eat cave rock", "look nowhere", "quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    assert main(["play", "--save", path]) == 0
    out = capsys.readouterr().out
    assert "Base stats:" in out and "2 x cave rock" in out and "x=316 y=16 (300 east): You have not seen" in out
    assert "Not possible: cave rock cannot be eaten" in out and "Not possible: to look at a place" in out
    assert load(path).fingerprint() == before


def test_looking_works_at_any_distance_from_memory():
    game = Game(7)
    game.debug("world", 1)
    seen = {}
    for x in (20, 48, 16 + 90):  # inside the usual map, outside it, and much further than one can see
        spot = next((x + i, 16) for i in range(40) if game.nature.walk[game.tile(x + i, 16) or 0]
                    or game.tile(x + i, 16) is None)
        seen[x] = spot
    game.debug("reveal")
    for x, y in list(seen.values())[:2]:
        name = game.nature.materials[game.tile(x, y)].name
        told = look(observe(game, 1, 1, at=(x, y)), x, y)
        assert told.startswith(f"x={x} y={y} (") and name in told.lower()
    tiles, _ = next(made for cx in range(20, 99) if not (made := generate(7, cx, 0, 1))[1])
    far = next(cx for cx in range(20, 99) if generate(7, cx, 0, 1)[0] == tiles)
    at = next(i for i, code in enumerate(tiles) if nature(7, 1).walk[code])
    game.debug("teleport", far * 32 + at % 32, at // 32)
    x, y = seen[20]
    assert look(observe(game, 1, 1, at=(x, y)), x, y).endswith("You remember this; it is out of sight now.")
