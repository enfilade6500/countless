import json

import pytest

from game.agent.cli import main, play_plan
from game.agent.view import describe_all, offset, parse_action, render
from game.core import Game, IllegalAction, observe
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
