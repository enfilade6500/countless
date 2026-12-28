import json

import pytest

from game.agent.cli import main
from game.agent.view import offset, parse_action, render
from game.core import Game, observe
from game.core.state import WALL

from .bots import WalkerBot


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
    assert parse_action("Move North-East") == ("move", "ne")
    assert parse_action(" wait ") == ("wait",)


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
    code, out, err = cli("act", "wait", "wait", "move nowhere", "wait")
    assert code == 1 and out.startswith("Turn 2") and "Played 2 of 4" in err
    assert cli("view")[1].startswith("Turn 2")


def test_debug_from_the_command_line_takes_negative_numbers(cli):
    cli("new", "--seed", "7")
    code, out, err = cli("debug", "teleport", "-16", "-16")
    assert code == 0, err
    assert "Position -16,-16" in out
