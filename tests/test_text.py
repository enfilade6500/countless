import json

import pytest

from game.agent.cli import main, play_plan
from game.agent.view import offset, parse_action, render
from game.core import Game, IllegalAction, observe
from game.core.state import WALL
from game.testkit.bots import WalkerBot


def test_the_view_holds_only_what_the_player_knows():
    game, choose = Game(11), WalkerBot(11)
    for _ in range(300):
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
                assert (glyph == ".") == (game.sees(x, y) and game.tile(x, y) != WALL)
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
        "map": {"left": 8, "top": -3, "rows": ["     ", " #.. ", "#...#", "#,.. ", "     "]},
        "creatures": list(creatures), "events": [],
        "legal_actions": [("wait",), ("move", "n"), ("move", "s")],
    }


def test_the_whole_view():
    goblin = {"id": 4, "kind": "goblin", "x": 11, "y": -2, "hp": 6, "max_hp": 6, "alert": True}
    assert render(scene([goblin])) == """\
Turn 3   HP 5/20   Position x=10 y=-1
  x  10
 -2| #.g |
 -1|#.@.#|
  0|#,.. |
@ you   # wall   . floor in sight   , floor remembered   blank unknown   g goblin
x grows east, y grows south
Nearby: goblin #4 HP 6/6, hunting you (1 east, 1 north)
Clear steps: n 1+, ne 0, e 1, se 1+, s 1+, sw 1+, w 1, nw 0
Actions: wait; move n|s"""


def test_the_view_after_death():
    text = render(scene(alive=False))
    assert "% your body" in text and "@" not in text
    assert "You are dead" in text and "Actions" not in text


def test_the_ruler_stands_over_the_right_column():
    game = Game(7)
    lines = render(observe(game)).splitlines()
    column = next(line for line in lines if "@" in line).index("@")
    assert lines[1].index("10") + 1 == column - 6  # the player is at x = 16
    assert lines[1].index("20") + 1 == column + 4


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
