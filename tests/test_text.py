import json

import pytest

from game.agent.cli import main, play_plan
from game.agent.view import describe_all, describe_cell, look, offset, parse_action, render
from game.core import Game, IllegalAction, examine, observe
from game.core.rules import SIGHT
from game.testkit.bots import WalkerBot


@pytest.mark.parametrize("world", [0, 1, 2, 3, 4])
def test_the_view_holds_only_what_the_player_knows(world):
    game, choose = Game(11), WalkerBot(11)
    if world:
        game.debug("world", world)
    for _ in range(200):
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
    view = observe(game)
    before = json.dumps(view)
    known = set()
    for y in range(game.player.y - 25, game.player.y + 26):
        for x in range(game.player.x - 25, game.player.x + 26):
            found = examine(view, x, y)
            assert (found["x"], found["y"], found["you"]) == (x, y, (x, y) == (game.player.x, game.player.y))
            known.add(found["known"])
            seen = game.window("seen", x, y, 1, 1)[0, 0]
            if found["known"] == "unknown":  # or outside the view, which covers all that is in sight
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
    assert json.dumps(observe(game)) == before


def test_the_view_covers_all_that_is_in_sight_and_a_smaller_one_is_cut_from_it():
    for world in range(1, 12):
        game = Game(11)
        game.debug("world", world)
        view, small = observe(game), observe(game, 7, 5)
        reach = game.nature.sight - 1
        assert reach < SIGHT
        assert len(view["map"]["rows"]) >= 2 * reach + 1 and len(view["map"]["rows"][0]) >= 2 * reach + 1
        dx, dy = small["map"]["left"] - view["map"]["left"], small["map"]["top"] - view["map"]["top"]
        for layer in ("rows", "tiles"):
            assert small["map"][layer] == [row[dx : dx + 7] for row in view["map"][layer][dy : dy + 5]]
        assert small["materials"].items() <= view["materials"].items()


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
        "creatures": list(creatures), "events": [],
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
    assert lines[2].index("10") + 1 == column - 6  # the player is at x = 16
    assert lines[2].index("20") + 1 == column + 4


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
              "look": "a tall tree with grey bark"}
    found = {"x": 3, "y": 4, "known": "in sight", "material": ground, "creature": None, "you": False}
    return {**found, "material": {**ground, **{k: v for k, v in more.items() if k in ground}},
            **{k: v for k, v in more.items() if k not in ground}}


def test_a_closer_look_in_words():
    assert describe_cell(seen_cell()) == "Nightoak: a tall tree with grey bark. It is in the way."
    assert describe_cell(seen_cell(see=True)).endswith("It is in the way, but one can see past it.")
    assert describe_cell(seen_cell(walk=True)).endswith("One can walk into it, but not see through it.")
    assert describe_cell(seen_cell(known="remembered")).endswith("You remember this; it is out of sight now.")
    turf = {"name": "turf", "look": "turf with daisies", "walk": True, "see": True}
    assert describe_cell(seen_cell(**turf, you=True)) == "You are standing here. Turf with daisies."
    assert describe_cell(seen_cell(**turf, effect="mends")) == "Turf with daisies. You know that it mends."
    assert describe_cell(seen_cell(**turf, effect="")) == "Turf with daisies."  # nothing learned worth telling
    assert describe_cell(seen_cell(name="mud", look="", walk=True, see=True)) == "Mud."
    wolf = {"look": "a grey wolf. It walks quickly", "hp": 3, "max_hp": 9, "mood": "hunting"}
    told = describe_cell(seen_cell(**turf, creature=wolf))
    assert told == "A grey wolf. It walks quickly. HP 3/9. It is hunting you. Turf with daisies."
    assert "It is afraid of you." in describe_cell(seen_cell(creature={**wolf, "mood": "fleeing"}))
    assert "It has not noticed you." in describe_cell(seen_cell(creature={**wolf, "mood": "unaware"}))


def test_looking_by_position_and_by_direction():
    game = Game(7)
    game.debug("world", 3)
    seen = observe(game)
    assert look(seen, ["16", "16"]).startswith("x=16 y=16 (here): You are standing here. ")
    assert look(seen, ["north-east", "2"]) == look(seen, ["18", "14"]) == look(seen, ["NE", "2"])
    assert look(seen, ["500", "-500"]).endswith("You have not seen that place.")
    assert "(3 west)" in look(seen, ["w", "3"])
    for words in ([], ["3"], ["up", "3"], ["n", "x"], ["1", "2", "3"], ["a", "b"]):
        with pytest.raises(IllegalAction, match="to look at a place"):
            look(seen, words)


def test_every_cell_of_many_worlds_can_be_told_in_sound_sentences():
    told = set()
    for world in range(1, 40):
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
