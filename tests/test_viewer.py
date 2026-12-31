"""The viewer. Most tests need no window; the rest use SDL's dummy driver, which shows nothing."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ["SDL_VIDEODRIVER"] = "dummy"
pg = pytest.importorskip("pygame")

from game.agent.cli import main as text_cli  # noqa: E402
from game.core import BACKGROUNDS, Game, IllegalAction, load, observe, replay, save  # noqa: E402
from game.core.kinds import FORMS, craft_of  # noqa: E402
from game.core.lands import GROUNDS, ROCKS, ROUGH, STRANGE_ROCKS  # noqa: E402
from game.core.rules import SIGHT  # noqa: E402
from game.core.save import FORMAT  # noqa: E402
from game.core.state import DIRECTIONS  # noqa: E402
from game.core.worlds import nature  # noqa: E402
from game.testkit.bots import WalkerBot  # noqa: E402
from game.view import canvas, draw, figures, grounds, heaps, keys, look, pages, panels, plants, sheets, tiles, window  # noqa: E402
from game.view.__main__ import main  # noqa: E402
from game.view.keys import CLOSE, Held, danger, intent, look_command, play_command, replay_command  # noqa: E402
from game.view.layout import ZOOMS, arrange, wrap  # noqa: E402
from game.view.look import Cursor, describe, sights  # noqa: E402
from game.view.playback import SNAPSHOTS, WORK, BadRecording, Playback, full_view, read  # noqa: E402
from game.view.session import RETRY, SPACING, Session, set_aside  # noqa: E402
from game.view.window import PlayScreen, ReplayScreen, run  # noqa: E402

ROOT = Path(__file__).parent.parent
REPLAYS = sorted((ROOT / "tests" / "replays").glob("*.json"))
WALKER = ROOT / "tests" / "replays" / "walker.json"


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "run.json"


@pytest.fixture
def pygame_ready():
    pg.display.init()
    pg.font.init()
    yield
    draw.forget()
    pg.quit()


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def step_into(session: Session, name: str = "e") -> None:
    session.step(next(a for a in session.view["legal_actions"] if a[0] == "move" and a[1] == name))


def kill(session: Session) -> None:
    game = session.game
    x, y = next((game.player.x + dx, game.player.y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                if game.is_free(game.player.x + dx, game.player.y + dy))
    game.debug("spawn", "goblin", x, y)
    game.debug("hp", 1)
    while game.player.alive:
        session.step(("wait",))


# ---- without pygame --------------------------------------------------------


def python(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)


def test_only_the_window_itself_loads_pygame():
    modules = "game.core, game.agent.cli, game.view.session, game.view.playback, game.view.layout, game.view.look"
    out = python(f"import {modules}, sys; print('pygame' in sys.modules)")
    assert out.stdout.strip() == "False", out.stderr


def test_a_missing_pygame_is_explained():
    out = python("import sys; sys.modules['pygame'] = None\n"
                 "from game.view.__main__ import main; sys.exit(main(['replay', 'x.json']))")
    assert out.returncode == 1
    assert "pip install" in out.stderr and out.stderr.count("\n") == 1


# ---- keys ------------------------------------------------------------------


@pytest.mark.parametrize("name, letters", [
    ("n", "UP k KP8"), ("s", "DOWN j KP2"), ("w", "LEFT h KP4"), ("e", "RIGHT l KP6"),
    ("nw", "y KP7 HOME"), ("ne", "u KP9 PAGEUP"), ("sw", "b KP1 END"), ("se", "n KP3 PAGEDOWN"),
])
def test_every_way_to_move(name, letters):
    for letter in letters.split():
        assert play_command(getattr(pg, f"K_{letter}")) == ("go", name)


def test_other_keys():
    for wait in (play_command(pg.K_PERIOD, "."), play_command(pg.K_SPACE, " "), play_command(pg.K_KP5)):
        assert wait == ("wait",)
    for command in (play_command, replay_command):
        assert command(pg.K_F1) == command(pg.K_SLASH, "?", pg.KMOD_LSHIFT) == ("help",)
        assert command(pg.K_q, "q") == ("quit",)
        assert command(pg.K_x, "x") == command(pg.K_SEMICOLON, ";") == ("look",)
        assert command(pg.K_LSHIFT) is None
    assert play_command(pg.K_l, "", pg.KMOD_LCTRL) is None
    assert play_command(pg.K_RETURN, "\r") == play_command(pg.K_KP_ENTER) == ("enter",)
    assert play_command(pg.K_r, "r") == ("wake",)
    assert play_command(pg.K_n, "N", pg.KMOD_LSHIFT) == ("new",)


def test_the_playtest_keys():
    shift = pg.KMOD_LSHIFT
    # On some keyboards "<" has a key of its own, and ">" is that key with shift.
    for forward in ((pg.K_PERIOD, ">", shift), (pg.K_PERIOD, "", shift), (pg.K_LESS, ">", shift), (pg.K_TAB, "\t")):
        assert play_command(*forward) == ("jump", 1)
    for back in ((pg.K_COMMA, "<", shift), (pg.K_COMMA, "", shift), (pg.K_LESS, "<"), (pg.K_TAB, "", shift)):
        assert play_command(*back) == ("jump", -1)
    assert play_command(pg.K_TAB, "", pg.KMOD_LALT) is None
    assert replay_command(pg.K_RIGHT) == ("skip", 1)
    assert replay_command(pg.K_LEFT, "", pg.KMOD_LSHIFT) == ("skip", -100)


def test_moving_into_a_creature_attacks_it():
    legal = [("wait",), ("move", "n"), ("attack", "e")]
    assert intent(("go", "n"), legal) == ("move", "n")
    assert intent(("go", "e"), legal) == ("attack", "e")
    assert intent(("go", "s"), legal) is None
    assert intent(("wait",), legal) == ("wait",)
    assert intent(("wait",), []) is None
    assert intent(("enter",), legal) is None and intent(("wake",), legal) is None
    assert intent(("enter",), [("enter",)]) == ("enter",)
    assert intent(("wake",), [("respawn",)]) == ("respawn",)


def test_a_held_key_repeats_until_released():
    held = Held()
    assert held.wait(0) is None and held.due(0) is None
    held.press(pg.K_l, ("go", "e"), 10)
    assert held.due(10.1) is None
    assert held.due(10.5) == ("go", "e")
    assert held.due(10.5) is None  # one at a time, however late the loop is
    held.release(pg.K_h)
    assert held.due(11) == ("go", "e")
    held.release(pg.K_l)
    assert held.due(12) is None


def test_danger_is_a_wound_or_a_creature_that_matters():
    def after(hp, *creatures, events=()):
        found = [{"id": i, "x": x, "y": 0, "mood": mood} for i, (x, mood) in enumerate(creatures)]
        return {"x": 0, "y": 0, "hp": hp, "creatures": found, "events": events}

    far, near = (CLOSE + 1, "unaware"), (CLOSE, "unaware")
    calm = after(5, near)
    assert not danger(calm, after(6, near)) and not danger(calm, after(5))
    assert danger(calm, after(4, near))
    assert danger(calm, after(5, near, events=[{"type": "harm"}]))  # healed again in the same turn
    assert not danger(calm, after(5, near, far))  # only come into view
    assert danger(calm, after(5, near, near)) and danger(after(5, far), after(5, near))
    assert danger(after(5, far), after(5, (CLOSE + 9, "hunting")))
    assert danger(calm, after(5, (CLOSE, "hunting")))
    assert not danger(after(5, (3, "hunting")), after(5, (2, "hunting")))  # known already


def test_a_held_key_never_starts_an_attack(path):
    screen = PlayScreen(Session.start(7, path))
    game = screen.session.game
    game.debug("spawn", "goblin", 17, 16)
    screen.session.view = observe(game)
    assert screen.command(("go", "e"), repeated=True) is False
    assert game.turn == 0
    screen.command(("go", "e"))
    assert game.log[-1] == ("attack", "e")


# ---- layout ----------------------------------------------------------------


@pytest.mark.parametrize("replaying", [False, True])
@pytest.mark.parametrize("size", [(1, 1), (480, 360), (640, 480), (900, 1400), (1920, 1080), (3840, 2160)])
def test_the_parts_fill_the_window_without_overlap(size, replaying):
    width, height = max(size[0], 480), max(size[1], 360)
    for zoom in ZOOMS:
        plan = arrange(*size, zoom, replaying)
        parts = [plan.map, plan.side, plan.log, plan.bar]
        assert all(w > 0 for _, _, w, _ in parts) and plan.map[3] > 5 * plan.text
        assert sum(w * h for _, _, w, h in parts) == width * height
        assert plan.columns % 2 == plan.rows % 2 == 1
        x, y = plan.cell_at(plan.columns // 2, plan.rows // 2)
        assert abs(x + plan.cell / 2 - plan.map[2] / 2) <= 1 and abs(y + plan.cell / 2 - plan.map[3] / 2) <= 1
        first, last = plan.cell_at(0, 0), plan.cell_at(plan.columns, plan.rows)
        assert max(first) <= 0 and last[0] >= plan.map[2] and last[1] >= plan.map[3]


def test_zoomed_out_a_large_window_shows_all_that_can_be_seen():
    for size in ((1920, 1080), (2560, 1440), (3840, 2160)):
        plan = arrange(*size, ZOOMS[0])
        assert min(plan.map[2], plan.map[3]) >= (2 * SIGHT - 1) * plan.cell
        assert plan.text == arrange(*size).text  # and the words stay as they were


def test_text_is_larger_in_a_larger_window():
    assert arrange(640, 480).text < arrange(1920, 1080).text < arrange(3840, 2160).text


def test_wrapping():
    assert wrap("one two three", 7, len) == ["one two", "three"]
    assert wrap("abcdefgh i", 3, len) == ["abc", "def", "gh", "i"]
    assert wrap("", 5, len) == [""]


# ---- the run's file --------------------------------------------------------


def test_every_turn_is_saved_and_slow_saves_are_spaced(path, monkeypatch):
    clock = Clock()
    session = Session.start(7, path, clock)
    assert session.save_wait() is None
    step_into(session)
    session.save_if_due()
    assert load(path).turn == 1

    def slow_save(game, to):
        clock.now += 0.5
        save(game, to)

    monkeypatch.setattr("game.view.session.save", slow_save)
    step_into(session)
    session.save_if_due()
    step_into(session, "w")
    assert session.save_wait() == pytest.approx(0.5 * SPACING)
    session.save_if_due()
    assert load(path).turn == 2
    session.save()  # on leaving
    assert load(path).turn == 3


def test_a_failed_save_is_shown_and_tried_again(path, monkeypatch):
    clock = Clock()
    session = Session.start(7, path, clock)
    step_into(session)

    def fail(game, to):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("game.view.session.save", fail)
        session.save_if_due()
    assert "disk full" in session.problem and session.unsaved
    clock.now += RETRY
    session.save_if_due()
    assert session.problem is None and load(path).turn == 1


def test_turns_played_elsewhere_are_taken_over(path, capsys):
    session = Session.start(7, path)
    assert not session.sync()
    session.game.debug("spawn", "goblin", 18, 16)
    session.unsaved = True
    session.save()
    text_cli(["act", "--save", str(path), "wait"])
    text_cli(["act", "--save", str(path), "wait"])
    # A key pressed before the window has noticed is dropped: it was meant for the old picture.
    assert session.step(("wait",)) is False
    assert session.game.turn == 2 and session.game.fingerprint() == load(path).fingerprint()
    assert any(turn == 1 and "notices you" in text for turn, text in session.messages)
    assert session.step(("wait",)) is True


def test_a_run_changed_on_both_sides_is_never_overwritten(path):
    session = Session.start(7, path)
    step_into(session)
    theirs = Game(8)
    save(theirs, path)
    session.save()
    assert load(path).seed == 8
    assert session.path != path and load(session.path).turn == 1
    assert "changed elsewhere" in session.messages[-1][1]


def test_a_file_that_is_no_longer_a_run_is_left_alone(path):
    session = Session.start(7, path)
    path.write_text("notes")
    session.sync()
    session.save()
    assert path.read_text() == "notes" and load(session.path).seed == 7


def test_a_new_run_keeps_the_old_one(path):
    session = Session.start(7, path)
    for seed in (8, 7, 9):
        old = session.game.fingerprint()
        session.restart(seed)
        assert load(path).seed == seed and load(path).turn == 0
        assert old in {load(p).fingerprint() for p in path.parent.glob("run-*.json")}
    assert len(list(path.parent.glob("run*.json"))) == 4
    path.unlink()
    session.restart(1)
    assert load(path).seed == 1


# ---- playback --------------------------------------------------------------


def settle(playback: Playback) -> Playback:
    while playback.position != playback.goal:
        playback.tick(0)
    return playback


@pytest.mark.parametrize("file", REPLAYS, ids=lambda p: p.stem)
def test_a_stored_replay_plays_to_its_end_and_matches(file):
    playback = Playback(*read(file))
    playback.jump(playback.end)
    settle(playback)
    assert playback.position == playback.end == len(playback.log)
    good, words = playback.verdict()
    assert good is True and words.startswith("Matches the recording"), words


def test_a_save_is_a_recording_too(path):
    game, bot = Game(5), WalkerBot(5)
    for _ in range(150):
        game.step(bot(observe(game)))
    save(game, path)
    playback = Playback(*read(path))
    assert playback.verdict()[0] is None
    playback.jump(playback.end)
    assert settle(playback).verdict() == (True, "Matches the recording (1 checkpoint)")
    assert playback.game.fingerprint() == game.fingerprint()


def test_going_back_gives_the_same_state_and_messages():
    seed, log, _ = read(WALKER)
    playback = Playback(seed, log)
    playback.jump(800)
    settle(playback)
    for target in (799, 798, 250, 251, 0, 640):
        playback.jump(target)
        settle(playback)
        fresh = Playback(seed, log)
        fresh.jump(target)
        settle(fresh)
        assert playback.game.fingerprint() == replay(seed, log[:target]).fingerprint()
        assert playback.messages == fresh.messages


def test_going_back_is_quick_and_copies_are_few_in_a_long_log():
    playback = Playback(1, [None] * 8000)
    playback.jump(7990)
    settle(playback)
    assert len(playback._snapshots) <= SNAPSHOTS
    playback.skip(-1)
    settle(playback)
    for _ in range(20):  # from now on a step back fits in one frame
        playback.skip(-1)
        playback.tick(0)
        assert playback.position == playback.goal
    assert playback.position == 7969


def test_playing_pausing_and_speed():
    playback = Playback(1, [None] * 50)
    assert not playback.tick(1)
    playback.toggle()
    assert playback.speed == 5
    for _ in range(4):
        playback.tick(0.1)  # parts of an entry add up
    assert playback.position == 2
    playback.faster()
    assert playback.speed == 10
    playback.toggle()
    assert not playback.tick(1) and playback.position == 2
    playback.skip(3)
    settle(playback)
    assert playback.position == 5
    playback.toggle()
    playback.tick(100)
    assert playback.position == 50 and not playback.playing
    playback.toggle()  # at the end: from the start again
    assert playback.position == 0 and playback.playing
    for _ in range(20):
        playback.faster()
    assert playback.speed == 300


def test_a_long_jump_is_spread_over_frames():
    playback = Playback(1, [None] * 1000)
    playback.jump(1000)
    playback.tick(0)
    assert playback.position == WORK


def test_a_run_that_differs_or_breaks_is_reported():
    seed, log, checks = read(WALKER)
    checks[2] = (checks[2][0], "0" * 32)
    playback = Playback(seed, log, checks)
    playback.jump(500)
    good, words = settle(playback).verdict()
    assert good is False and "between entries 200 and 300" in words

    playback = Playback(seed, [["wait"], ["attack", "n"], ["wait"]])
    playback.jump(3)
    settle(playback)
    assert playback.position == playback.end == 1
    assert "Cannot be played past entry 1: nothing to attack" in playback.verdict()[1]


@pytest.mark.parametrize("text", [
    "x", "[]", "{}", '{"seed": 1}', '{"seed": "1", "log": []}', '{"seed": 1, "log": [[]]}',
    '{"seed": 1, "log": [], "checkpoints": [3]}', '{"seed": 1, "log": [], "format": 1}',
])
def test_files_that_are_not_recordings_are_refused(path, text):
    path.write_text(text)
    with pytest.raises(BadRecording):
        read(path)


@pytest.mark.parametrize("number", [0, 2, 6, 10])
def test_the_full_view_adds_only_what_is_hidden(number):
    game = settle_at(700)
    if number:
        game.debug("world", number)
    seen, full = observe(game, 61, 61), full_view(game, 61, 61)
    left, top = full["map"]["left"], full["map"]["top"]
    hidden = full["map"].pop("hidden")
    assert full["map"] == seen["map"]
    count = 0
    for y, (known, more) in enumerate(zip(seen["map"]["tiles"], hidden, strict=True), top):
        for x, (k, m) in enumerate(zip(known, more, strict=True), left):
            code = game.tile(x, y)
            assert m == (chr(65 + code) if k == " " and code is not None else " ")
            assert m == " " or full["materials"][m]["glyph"] == game.nature.materials[code].glyph
            count += m != " "
    assert count > 500
    assert [c for c in full["creatures"] if not c.get("hidden")] == seen["creatures"]
    assert any(c.get("hidden") for c in full["creatures"])


def test_playback_announces_each_world():
    playback = Playback(7, [("wait",), ("enter",), ("wait",), ("enter",), ("wait",)])
    shown = {}
    for place in (1, 2, 3, 4, 5, 2, 1, 4):
        playback.jump(place)
        world = settle(playback).arrived()
        assert shown.setdefault(place, world) == world  # going back tells the same
    assert [shown[place] is not None for place in (1, 2, 3, 4, 5)] == [False, True, False, True, False]
    assert shown[4] == {"number": 0, "name": "Home"}
    playback.playing = True
    playback.goal = 5
    playback.tick(0)
    playback.playing = True  # long enough to read it while playing
    assert playback.arrived() == shown[4]


def settle_at(place: int) -> Game:
    playback = Playback(*read(WALKER))
    playback.jump(place)
    return settle(playback).game


# ---- the window ------------------------------------------------------------


def press(key: int, text: str = "", mod: int = 0) -> None:
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=key, unicode=text, mod=mod))
    pg.event.post(pg.event.Event(pg.KEYUP, key=key, mod=mod))


def post_when_open(screen, post) -> None:
    """Events can only be posted once the window is there, so do it at the first frame."""
    paint = screen.paint

    def first(surface):
        screen.paint = paint
        paint(surface)
        post()

    screen.paint = first


def pixels(screen, size=(640, 480)) -> bytes:
    surface = pg.Surface(size)
    screen.paint(surface)
    return pg.image.tobytes(surface, "RGB")


def test_real_key_events_play_the_game(path):
    screen = PlayScreen(Session.start(7, path))

    def post():
        press(pg.K_RIGHT)
        press(pg.K_n, "n")
        press(pg.K_KP7, "7")
        press(pg.K_PERIOD, ".")
        press(pg.K_SLASH, "?", pg.KMOD_LSHIFT)
        press(pg.K_RIGHT)  # only closes the help
        pg.event.post(pg.event.Event(pg.WINDOWFOCUSLOST))
        press(pg.K_q, "q")
        press(pg.K_RIGHT)  # too late

    post_when_open(screen, post)
    run(screen, (640, 480))
    assert load(path).log == [("move", "e"), ("move", "se"), ("move", "nw"), ("wait",)]
    assert not pg.display.get_init()


def test_closing_the_window_or_a_crash_saves_the_run(path, monkeypatch):
    monkeypatch.setattr(Session, "save_if_due", lambda self: None)
    screen = PlayScreen(Session.start(7, path))

    def leave():
        press(pg.K_RIGHT)
        pg.event.post(pg.event.Event(pg.QUIT))

    post_when_open(screen, leave)
    run(screen, (640, 480))
    assert load(path).turn == 1

    screen = PlayScreen(Session(path))
    post_when_open(screen, lambda: press(pg.K_RIGHT))
    monkeypatch.setattr(screen, "tick", lambda now: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run(screen, (640, 480))
    assert load(path).turn == 2


def test_a_held_key_stops_when_a_creature_appears(path):
    screen = PlayScreen(Session.start(7, path))
    game = screen.session.game
    screen.key_down(pg.K_SPACE, " ", 0, 0.0)
    now = 1.0
    for _ in range(5):
        now += 1
        screen.tick(now)
    assert game.turn == 6
    game.debug("spawn", "goblin", 19, 16)  # not yet in the session's last view
    for _ in range(5):
        now += 1
        screen.tick(now)
    assert game.turn == 7


def test_waking_up_after_death(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    screen.key_down(pg.K_r, "r", 0, 0.0)
    assert screen.session.game.turn == 0  # R does nothing while alive
    step_into(screen.session)
    kill(screen.session)
    game = screen.session.game
    words = screen.scene(9, 9).ending
    assert words[0] == "You died" and "goblin" in words[1] and any(w.startswith("R: wake up") for w in words)
    screen.key_down(pg.K_GREATER, ">", 0, 0.0)  # the dead do not travel
    assert game.world.number == 0
    screen.key_down(pg.K_r, "r", 0, 0.0)
    assert game.log[-1] == ("respawn",) and game.player.alive and screen.held.key is None
    assert screen.scene(9, 9).ending == []
    screen.close()
    assert load(path).fingerprint() == game.fingerprint()


def test_enter_steps_into_a_portal_once(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    game = screen.session.game
    assert "Enter" in screen.scene(9, 9).prompt
    without = pixels(screen)
    screen.key_down(pg.K_RETURN, "\r", 0, 0.0)
    assert game.log == [("enter",)] and game.world.number > 0
    screen.tick(9.0)  # still held, and standing on a portal again
    assert game.turn == 1
    name, below = screen.scene(9, 9).banner
    assert name == game.nature.name and str(game.world.number) in below
    with_banner = pixels(screen)
    screen.banner = None
    assert with_banner != pixels(screen) != without
    screen.banner = name, below
    screen.key_down(pg.K_RIGHT, "", 0, 9.0)  # the banner goes, and the key still counts
    assert screen.banner is None and game.log[-1] == ("move", "e")
    assert screen.scene(9, 9).prompt is None
    screen.key_down(pg.K_RETURN, "\r", 0, 9.0)
    assert len(game.log) == 2


def test_jumping_between_worlds_for_playtests(path):
    screen = PlayScreen(Session.start(7, path))
    game = screen.session.game
    screen.key_down(pg.K_COMMA, "<", pg.KMOD_LSHIFT, 0.0)  # there is none before home
    assert game.log == []
    for key, text, mod, number in (
        (pg.K_PERIOD, ">", pg.KMOD_LSHIFT, 1), (pg.K_TAB, "\t", 0, 2),
        (pg.K_COMMA, "<", pg.KMOD_LSHIFT, 1), (pg.K_TAB, "", pg.KMOD_LSHIFT, 0),
    ):
        screen.key_down(key, text, mod, 0.0)
        screen.tick(9.0)  # held down, it does not repeat
        assert game.world.number == number and game.log[-1] == ("debug", "world", number)
        assert screen.banner[0] == game.nature.name
    screen.session.save()
    assert load(path).fingerprint() == game.fingerprint() == replay(7, game.log).fingerprint()


def test_a_world_change_made_elsewhere_is_announced(path):
    screen = PlayScreen(Session.start(7, path))
    theirs = load(path)
    theirs.debug("world", 3)
    save(theirs, path)
    assert screen.tick(0.0) and screen.banner[0] == theirs.nature.name


def test_death_and_a_new_run(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    screen.key_down(pg.K_n, "N", pg.KMOD_LSHIFT, 0.0)
    assert screen.session.game.seed == 7 and screen.session.game.turn == 0  # nothing while alive
    kill(screen.session)
    assert screen.scene(9, 9).ending[0] == "You died"
    seed = screen.next_seed
    assert str(seed) in " ".join(screen.scene(9, 9).ending)
    turn = screen.session.game.turn
    screen.key_down(pg.K_RIGHT, "", 0, 0.0)
    assert screen.session.game.turn == turn
    pixels(screen)
    screen.key_down(pg.K_n, "N", pg.KMOD_LSHIFT, 0.0)
    assert load(path).seed == seed and load(path).turn == 0
    assert screen.sheet == "start"  # who this one was is asked anew
    assert not load(next(path.parent.glob("run-seed7-turn*.json"))).player.alive
    assert screen.sheet == "start"  # who this one was is asked anew


def test_real_events_play_a_stored_replay_to_the_end():
    screen = ReplayScreen(Playback(*read(WALKER)), WALKER.name)

    def post():
        for _ in range(10):
            press(pg.K_UP)
        press(pg.K_f, "f")
        for _ in range(9):
            press(pg.K_PAGEDOWN)
        press(pg.K_SPACE, " ")

    post_when_open(screen, post)
    tick = screen.tick

    def tick_and_leave(now):
        moved = tick(now)
        if screen.playback.position == screen.playback.end:
            pg.event.post(pg.event.Event(pg.QUIT))
        return moved

    screen.tick = tick_and_leave
    run(screen, (640, 480))
    assert screen.full and screen.playback.position == 1000
    assert screen.playback.verdict()[0] is True


def test_a_click_on_the_bar_jumps(pygame_ready):
    screen = ReplayScreen(Playback(1, [None] * 100), "x")
    pixels(screen)
    x, y, width, height = panels.bar_track(screen.layout)
    screen.click((x + width // 2, y + height // 2))
    assert screen.playback.goal == 50
    screen.click((x + width // 2, y - 40))
    assert screen.playback.goal == 50


@pytest.mark.parametrize("number", [0, 1, 4, 10])
def test_nothing_hidden_changes_the_picture(number, path, pygame_ready):
    # Two games alike to the player: the second has other walls and creatures out of sight.
    screen = PlayScreen(Session.start(1, path))
    game = screen.session.game
    if number:
        game.debug("world", number)
        game.last_events.clear()
    before = pixels(screen)
    hidden = [(x, y) for y in range(-10, 43) for x in range(-10, 43)
              if game.is_free(x, y) and not game.window("seen", x, y, 1, 1)[0, 0]]
    assert len(hidden) > 5
    lair = next(place for place in hidden if game.is_free(*place, game.nature.species["goblin"]))
    game.debug("spawn", "goblin", *lair)
    game.last_events.clear()
    hidden.remove(lair)
    for x, y in hidden:
        if not game.creature_at(x, y):
            game.chunks[x // 32, y // 32].tiles_grid[y % 32, x % 32] = 0
    assert pixels(screen) == before
    replaying = ReplayScreen(Playback(1, []), "x")
    without = pixels(replaying)
    replaying.command(("full",))
    assert pixels(replaying) != without  # the test would notice, and the switch works


def test_what_a_material_does_is_shown_only_once_known(path, pygame_ready):
    view = observe(PlayScreen(Session.start(7, path)).session.game)
    ground = view["materials"]["B"]
    assert panels._effect(ground) == "?" and panels._effect({**ground, "effect": "harms (heat)"}) == "harms (heat)"
    assert panels._effect({**ground, "effect": ""}) == "harmless"


def test_every_world_is_legible():
    """Ground stays darker than rock of the same colour, and a creature's letter is lighter than any ground."""
    letters, soils = [], []
    for number in range(300):
        for m in nature(7, number).materials:
            light = canvas.brightness(grounds.tone(m.form, m.name, m.colour))
            if m.form in ("ground", "rough"):
                soils.append(light)
                assert light < canvas.brightness(canvas.rock_tone(m.colour)) - 20
        letters += [canvas.brightness(figures.ink_of(s.colour)) for s in nature(7, number).species.values()]
    assert min(letters) > max(soils) + 10
    # And darker stays darker: snow is not made to look like peat.
    assert canvas.brightness(canvas.ground_tone((210, 215, 222))) > 2 * canvas.brightness(
        canvas.ground_tone((58, 46, 38)))


def test_every_ground_and_rock_has_marks_of_its_own():
    for name in (*GROUNDS, *ROUGH):
        assert any(word in name for word, _ in grounds.MARKS), name
    assert set(grounds.ROCKS) == {*ROCKS, *STRANGE_ROCKS}


def picture(rows: list[str], materials: dict, size: int = 24):
    """What `tiles` paints for a map drawn as letters."""
    surface = pg.Surface((len(rows[0]) * size, len(rows) * size))
    tiles.draw(surface, {"left": 0, "top": 0, "tiles": rows}, materials, size, surface.get_rect(), (0, 0))
    return surface


def cell(surface, x: int, y: int, size: int = 24) -> bytes:
    return pg.image.tobytes(surface.subsurface((x * size, y * size, size, size)), "RGB")


def material(name="thing", form="ground", colour=(120, 120, 120), accent=None, look="") -> dict:
    return {"name": name, "form": form, "glyph": FORMS[form], "colour": colour, "accent": accent, "look": look}


def test_every_form_can_be_drawn_and_told_apart(pygame_ready):
    assert {m.form for n in range(300) for m in nature(7, n).materials} == set(FORMS)
    seen = set()
    for form in FORMS:  # all of one grey, so only shape and brightness differ
        things = {"A": material("soil"), "B": material("thing", form)}
        for rows in (["AAA", "ABA", "AAA"], ["aaa", "aba", "aaa"]):
            seen.add(pg.image.tobytes(picture(rows, things), "RGB"))
        assert tiles.sample(things["B"], 20).get_size() == (20, 20)
    assert len(seen) == 2 * len(FORMS)


@pytest.mark.parametrize("form", sorted(plants.STANDING - {"portal", "crystal"}))
def test_species_of_one_form_differ_in_shape(form, pygame_ready):
    looks = {tiles.picture(tiles.key_of(material(f"kind {i}", form, accent=(90, 90, 90))), 40).tobytes()
             for i in range(8)}
    assert len(looks) >= 4


@pytest.mark.parametrize("size", [7, 24, 28])
def test_a_thing_looks_the_same_wherever_it_is(size, pygame_ready):
    """No variants, and nothing taken from the neighbours: the first rule of these pictures."""
    things = {chr(65 + i): material(form, form, accent=(200, 90, 90)) for i, form in enumerate(FORMS)}
    letters = "".join(things)
    rows = ["".join((letters + letters.lower() + " ")[canvas.seed_of(x, y) % (2 * len(letters) + 1)]
                    for x in range(40)) for y in range(30)]
    surface, looks = picture(rows, things, size), {}
    for y, row in enumerate(rows):
        for x, letter in enumerate(row):
            looks.setdefault(letter, set()).add(cell(surface, x, y, size))
    assert len(looks) == 2 * len(letters) + 1
    assert all(len(seen) == 1 for seen in looks.values())
    for letter, thing in things.items():
        assert looks[letter] == {pg.image.tobytes(tiles.sample(thing, size), "RGB")}  # and in lists too


@pytest.mark.parametrize("number, zoom", [(0, 0), (2, 0), (14, 0), (2, ZOOMS[0])])
def test_the_map_is_a_plain_grid_in_real_worlds(number, zoom, path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    if number:
        screen.session.debug("world", number)
    screen.zoom = zoom
    bot = WalkerBot(3)
    for _ in range(25):
        screen.session.step(bot(screen.session.view))
    pixels(screen)
    layout, looks = screen.layout, {}
    known, size = screen.scene(layout.columns, layout.rows).view, layout.cell
    surface = pg.Surface(layout.map[2:])
    tiles.draw(surface, known["map"], known["materials"], size, surface.get_rect(), layout.cell_at(0, 0))
    for y, row in enumerate(known["map"]["tiles"]):
        for x, letter in enumerate(row):
            rect = pg.Rect(layout.cell_at(x, y), (size, size))
            if surface.get_rect().contains(rect):
                looks.setdefault(letter, set()).add(pg.image.tobytes(surface.subsurface(rect), "RGB"))
    assert len(looks) > 4 and all(len(seen) == 1 for seen in looks.values())


def test_things_of_one_world_can_be_told_apart(pygame_ready):
    """Only two species of one form may, rarely, come out nearly alike."""
    twins = []
    for number in range(100):
        looks = [(m, tiles.picture(tiles.key_of(vars_of(m)), 28).astype(int)) for m in nature(7, number).materials]
        for i, (m, one) in enumerate(looks):
            for n, other in looks[:i]:
                if abs(one - other).mean() < 3:
                    assert m.form == n.form and m.form in plants.STANDING, (number, m.name, n.name)
                    twins.append((number, m.name, n.name))
    assert len(twins) <= 2, twins


def vars_of(m) -> dict:
    return {"name": m.name, "form": m.form, "colour": m.colour, "accent": m.accent, "look": m.look}


def test_a_creature_and_a_heap_look_the_same_on_any_ground(pygame_ready):
    creature = {"mood": "hunting", "colour": (120, 120, 120), "glyph": "r", "hp": 1, "max_hp": 2}
    log = {"form": "conifer", "colour": (60, 90, 60), "accent": (100, 80, 60), "count": 1}
    for size in (7, 28):
        looks = [set(), set(), set(), set()]
        for ground in ((0, 0, 0), (90, 140, 60), (250, 250, 250)):
            for i, paint in enumerate((
                lambda surface, rect: figures.creature(surface, rect, creature | {"mood": "unaware"}),
                lambda surface, rect: figures.player(surface, rect, True),
                lambda surface, rect: figures.pile(surface, rect, [log]),
                lambda surface, rect: figures.pile(surface, rect, [log | {"count": 50}]),
            )):
                surface = pg.Surface((60, 60))
                surface.fill(ground)
                rect = pg.Rect(20, 20, size, size)
                paint(surface, rect)
                looks[i].add(pg.image.tobytes(surface.subsurface(rect), "RGB"))
        assert [len(seen) for seen in looks] == [1, 1, 1, 1]
        assert looks[2] == looks[3]  # however many there are


def test_what_is_remembered_is_darker_but_readable(pygame_ready):
    things = {"A": material("clay", colour=(150, 120, 90)), "B": material("x", "rock", (190, 180, 160))}
    seen, kept = picture(["AABB"] * 4, things), picture(["aabb"] * 4, things)

    def light(surface, cell):
        return canvas.brightness(pg.transform.average_color(surface, (cell * 24, 24, 24, 24)))

    for cell in (0, 3):
        assert light(kept, cell) < 0.75 * light(seen, cell)
    assert light(kept, 3) > 1.3 * light(kept, 0)


def test_a_part_of_the_map_shows_the_same_as_the_whole(pygame_ready):
    things = {"A": material("clay", colour=(150, 120, 90)), "B": material("x", "rock", (190, 180, 160))}
    rows = ["aAbb", "aabB", "AAaa", " aab"]
    whole, known = picture(rows, things), {"left": 0, "top": 0, "tiles": rows}
    window_ = pg.Surface((150, 130))
    window_.fill((1, 2, 3))
    area = pg.Rect(7, 11, 61, 52)
    tiles.draw(window_, known, things, 24, area, (7 - 30, 11 - 25))
    assert (pg.image.tobytes(window_.subsurface(area), "RGB")
            == pg.image.tobytes(whole.subsurface((30, 25, 61, 52)), "RGB"))
    assert window_.get_at((6, 20))[:3] == window_.get_at((68, 20))[:3] == window_.get_at((30, 63))[:3] == (1, 2, 3)


def test_moods_look_different(pygame_ready):
    seen = set()
    for mood in ("hunting", "fleeing", "unaware"):
        surface = pg.Surface((24, 24))
        creature = {"mood": mood, "colour": (120, 120, 120), "glyph": "r", "hp": 1, "max_hp": 1}
        figures.creature(surface, surface.get_rect(), creature)
        seen.add(pg.image.tobytes(pg.transform.grayscale(surface), "RGB"))  # told apart without colour
    assert len(seen) == 3


# ---- looking around --------------------------------------------------------


def look_keys(screen, *presses) -> None:
    for key, text, mod in presses:
        screen.key_down(key, text, mod, 0.0)


def test_the_keys_for_looking():
    shift = pg.KMOD_LSHIFT
    assert look_command(pg.K_l) == look_command(pg.K_RIGHT) == ("eye", "e", 1)
    assert look_command(pg.K_l, "L", shift) == ("eye", "e", 5) and look_command(pg.K_y) == ("eye", "nw", 1)
    assert look_command(pg.K_TAB, "\t") == ("sight", 1) and look_command(pg.K_TAB, "", shift) == ("sight", -1)
    assert look_command(pg.K_a, "a") == look_command(pg.K_SPACE, " ") == ("stride",)
    assert look_command(pg.K_HOME) == ("home",) and look_command(pg.K_s, "s") == ("study",)
    assert look_command(pg.K_ESCAPE) == look_command(pg.K_x, "x") == look_command(pg.K_SEMICOLON, ";") == ("look",)
    for key, text in ((pg.K_g, "g"), (pg.K_PERIOD, "."), (pg.K_RETURN, "\r"), (pg.K_PERIOD, ">"), (pg.K_r, "r")):
        assert look_command(key, text) is None  # nothing that plays a turn, but for studying


def test_looking_takes_no_turn_and_leaves_the_save_alone(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    game, file = screen.session.game, path.read_bytes()
    before = pixels(screen)
    state = game.fingerprint()
    screen.key_down(pg.K_x, "x", 0, 0.0)
    looking = pixels(screen)
    assert looking != before and "standing here" in screen.scene(9, 9).look["text"]
    look_keys(screen, (pg.K_l, "l", 0), (pg.K_RIGHT, "", pg.KMOD_LSHIFT), (pg.K_k, "k", 0), (pg.K_SPACE, " ", 0),
              (pg.K_RETURN, "\r", 0), (pg.K_PERIOD, ">", pg.KMOD_LSHIFT), (pg.K_TAB, "\t", 0), (pg.K_TAB, "", 1))
    screen.tick(9.0)  # a held key goes on moving the eye, and nothing else
    pixels(screen)
    assert screen.mouse is None and screen.cursor
    screen.key_down(pg.K_ESCAPE, "", 0, 9.0)
    assert screen.cursor is None and pixels(screen) == before
    screen.session.save()
    assert (game.log, game.turn, game.fingerprint()) == ([], 0, state) and path.read_bytes() == file
    screen.key_down(pg.K_l, "l", 0, 9.0)  # and now it moves again
    assert game.log == [("move", "e")]


def test_the_eye_goes_anywhere_and_the_map_follows(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    pixels(screen)
    screen.key_down(pg.K_x, "x", 0, 0.0)
    columns, rows = screen.layout.columns, screen.layout.rows
    for _ in range(3):
        screen.key_down(pg.K_n, "N", pg.KMOD_LSHIFT, 0.0)
    screen.key_down(pg.K_a, "a", 0, 0.0)
    assert screen.cursor.stride == 5 and "Steps of 5" in screen.scene(columns, rows).hint[0]
    screen.key_down(pg.K_a, "a", 0, 0.0)
    for _ in range(20):
        screen.key_down(pg.K_l, "L", pg.KMOD_LSHIFT, 0.0)
        scene = screen.scene(columns, rows)
        across = scene.look["x"] - scene.view["map"]["left"]
        assert 0 < across < columns - 1  # always on the map
    assert (screen.cursor.x, screen.cursor.y) == (16 + 15 + 2500, 16 + 15)
    assert scene.look["where"] == "2515 steps away: 2515 east, 15 south"
    assert scene.look["text"] == "You have not seen that place."
    pixels(screen)
    screen.key_down(pg.K_HOME, "", 0, 0.0)
    scene = screen.scene(columns, rows)
    assert scene.look["where"] == "Here" and scene.view["map"]["left"] == 16 - columns // 2
    screen.key_down(pg.K_a, "a", 0, 0.0)
    assert screen.cursor.stride == 1


def test_a_held_key_moves_the_eye_faster_and_faster(path):
    screen = PlayScreen(Session.start(7, path))
    screen.key_down(pg.K_x, "x", 0, 0.0)
    screen.key_down(pg.K_l, "l", 0, 0.0)
    steps, at = [], screen.cursor.x
    for now in range(1, 40):
        screen.tick(float(now))
        steps.append(screen.cursor.x - at)
        at = screen.cursor.x
    assert steps[0] == 1 and steps == sorted(steps) and steps[-1] == 4


def test_a_click_moves_the_eye(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    pixels(screen)
    x, y = screen.layout.cell_at(screen.layout.columns // 2 + 3, screen.layout.rows // 2 - 2)
    screen.click((x + 1, y + 1))
    assert screen.cursor is None
    screen.key_down(pg.K_x, "x", 0, 0.0)
    screen.click((x + 1, y + 1))
    assert (screen.cursor.x, screen.cursor.y) == (19, 14)


def test_what_is_remembered_far_away_can_be_described(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    session = screen.session
    here = describe(session.view, 16, 16)["text"]
    assert here.startswith("You are standing here.")
    x = next(x for x in range(300, 400) if _can(lambda x=x: session.debug("teleport", x, 16)))
    screen.key_down(pg.K_x, "x", 0, 0.0)
    screen.cursor.x, screen.cursor.y = 16, 16
    seen = screen.scene(21, 21).look
    assert seen["where"] == f"{x - 16} steps away: {x - 16} west"
    assert "portal" in seen["text"].lower() and "You remember this" in seen["text"]


def _can(change) -> bool:
    try:
        change()
    except IllegalAction:
        return False
    return True


def test_looking_tells_where_and_what(path):
    session = Session.start(7, path)
    session.debug("spawn", "goblin", 18, 15)
    view = session.view
    found = describe(view, 18, 15)
    assert found["where"] == "2 steps away: 2 east, 1 north" and "goblin" in found["text"]
    assert describe(view, 17, 16)["where"] == "1 step away: 1 east"
    assert describe(view, 16, 16)["where"] == "Here"
    assert describe(view, 500, 500)["text"] == "You have not seen that place."
    assert [look.bearing(view, 16 + dx, 16 + dy) for dx, dy in ((9, 0), (9, 2), (5, 5), (-3, 8), (0, -4))] == [
        "E", "E", "SE", "S", "N"]


def test_studying_from_afar_or_being_told_why_not(path):
    screen = PlayScreen(Session.start(7, path))
    session = screen.session
    session.debug("spawn", "goblin", 18, 15)
    screen.key_down(pg.K_x, "x", 0, 0.0)
    screen.key_down(pg.K_TAB, "\t", 0, 0.0)
    screen.key_down(pg.K_s, "s", 0, 0.0)
    assert session.game.log[-1] == ("study", 18, 15) and screen.cursor
    assert any("study the goblin" in text for _, text in session.messages)
    turn = session.game.turn
    screen.cursor.x = 900
    for _ in range(3):
        screen.key_down(pg.K_s, "s", 0, 0.0)
    assert session.game.turn == turn and screen.held.key is None
    assert [text for _, text in session.messages].count("You cannot see that place.") == 1


def test_tab_goes_round_what_is_worth_a_look(path):
    session = Session.start(7, path)
    session.debug("world", 16)
    session.debug("spawn", "goblin", 18, 16)
    session.debug("teleport", 15, 16)  # off the portal, which then is worth a look itself
    view = session.view
    stops = sights(view)
    left, top, tiles = view["map"]["left"], view["map"]["top"], view["map"]["tiles"]
    creatures = [(c["x"], c["y"]) for c in view["creatures"]  # those further off are not on this map
                 if 0 <= c["x"] - left < len(tiles[0]) and 0 <= c["y"] - top < len(tiles)]
    assert stops[: len(creatures)] == creatures and stops[len(creatures)] == (16, 16)
    assert len(stops) == len(set(stops)) > len(creatures) + 2
    cursor = Cursor(view)
    around = []
    for _ in stops:
        cursor.jump(view, 1)
        around.append((cursor.x, cursor.y))
    assert around == stops
    cursor.jump(view, 1)
    assert (cursor.x, cursor.y) == stops[0]
    cursor.jump(view, -1)
    assert (cursor.x, cursor.y) == stops[-1]


@pytest.mark.parametrize("number", [0, 3, 14])
def test_looking_tells_nothing_unknown(number, path):
    """Every word about a cell comes from `observe`, and none about a cell it leaves blank."""
    session = Session.start(7, path)
    if number:
        session.debug("world", number)
    view = observe(session.game, 41, 41)
    left, top, rows = view["map"]["left"], view["map"]["top"], view["map"]["tiles"]
    blank = 0
    for y, row in enumerate(rows, top):
        for x, letter in enumerate(row, left):
            if letter == " ":
                blank += 1
                assert describe(view, x, y)["text"] == "You have not seen that place."
    assert blank > 100
    assert all(rows[y - top][x - left] != " " for x, y in sights(view))
    assert "hidden" not in json.dumps(view)


def test_the_mouse_shows_a_cell_until_a_key_is_pressed(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    before = pixels(screen)
    x, y = screen.layout.cell_at(screen.layout.columns // 2 + 2, screen.layout.rows // 2 - 1)
    assert screen.point((x + 3, y + 3)) and not screen.point((x + 4, y + 5))  # the same cell
    look = screen.scene(screen.layout.columns, screen.layout.rows).look
    assert (look["x"], look["y"], look["eye"]) == (18, 15, False)
    assert pixels(screen) != before
    side = screen.layout.side
    assert screen.point((side[0] + 5, 5)) and pixels(screen) == before  # beside the map there is nothing to look at
    screen.point((x + 3, y + 3))
    screen.key_down(pg.K_LEFT, "", 0, 0.0)
    assert screen.mouse is None and screen.scene(9, 9).look is None
    assert screen.session.game.log == [("move", "w")]


def test_looking_during_a_playback(pygame_ready):
    screen = ReplayScreen(Playback(*read(WALKER)), WALKER.name)
    screen.playback.jump(300)
    settle(screen.playback)
    pixels(screen)
    screen.key_down(pg.K_SPACE, " ", 0, 0.0)
    screen.key_down(pg.K_x, "x", 0, 0.0)
    assert not screen.playback.playing  # it holds still while one looks
    screen.key_down(pg.K_RIGHT, "", 0, 0.0)
    assert screen.playback.goal == 300 and screen.scene(9, 9).look["where"] == "1 step away: 1 east"
    p = screen.playback.game.player
    full = full_view(screen.playback.game, 61, 61)
    hidden = next((x, y) for y, row in enumerate(full["map"]["hidden"], full["map"]["top"])
                  for x, letter in enumerate(row, full["map"]["left"])
                  if letter != " " and abs(x - p.x) <= 9 and abs(y - p.y) <= 9)
    screen.cursor.x, screen.cursor.y = hidden
    assert screen.scene(21, 21).look["text"] == "You have not seen that place."
    screen.full = True
    assert screen.scene(21, 21).look["text"].endswith("The player does not know this place.")


# ---- the start, the pack, and work -----------------------------------------


def test_the_first_question(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path), ask=True)
    game = screen.session.game
    asked = pixels(screen)
    screen.key_down(pg.K_RIGHT, "", 0, 0.0)  # nothing moves behind it
    screen.key_down(pg.K_ESCAPE, "", 0, 0.0)
    assert game.log == [] and screen.sheet == "start"
    screen.key_down(pg.K_DOWN, "", 0, 0.0)
    assert pixels(screen) != asked
    screen.key_down(pg.K_RETURN, "\r", 0, 0.0)
    name = list(BACKGROUNDS)[1]
    assert game.log == [("begin", name)] and screen.sheet is None
    assert BACKGROUNDS[name][0] in screen.session.messages[-1][1]
    screen.session.save()
    assert load(path).character.background == name


def test_a_past_can_be_left_out(path):
    screen = PlayScreen(Session.start(7, path), ask=True)
    screen.key_down(getattr(pg, f"K_{len(pages.CHOICES)}"), str(len(pages.CHOICES)), 0, 0.0)
    assert pages.CHOICES[screen.row] == pages.NOBODY
    screen.key_down(pg.K_RETURN, "\r", 0, 0.0)
    assert screen.session.game.log == [] and screen.sheet is None


def test_the_question_goes_when_the_run_is_begun_elsewhere(path):
    screen = PlayScreen(Session.start(7, path), ask=True)
    text_cli(["act", "--save", str(path), "wait"])
    screen.tick(0.0)
    assert screen.sheet is None and screen.session.game.turn == 1


def test_every_background_is_told(path):
    for name in pages.CHOICES:
        assert len(pages.about_background(name)) >= 2
    character = observe(Game(1), 1, 1)["character"]
    assert pages.who(character) and pages.skill_rows(character) == []
    assert [name for name, _, _ in pages.stat_rows(character)] == list(character["stats"])


def beside(session: Session, forms: tuple) -> str:
    """Put the player beside a thing of such a form, and tell in which direction it is."""
    game = session.game
    p = game.player
    for far in range(1, 60):
        for x in range(p.x - far, p.x + far + 1):
            for y in range(p.y - far, p.y + far + 1):
                code = game.tile(x, y)
                if code is None or game.nature.materials[code].form not in forms:
                    continue
                for name, (dx, dy) in DIRECTIONS.items():
                    ground = game.tile(x - dx, y - dy)
                    if game.is_free(x - dx, y - dy) and game.nature.materials[ground].form == "ground":
                        if (x - dx, y - dy) != (p.x, p.y):
                            session.debug("teleport", x - dx, y - dy)
                        return name
    raise AssertionError("none near")


def calm(session: Session) -> None:
    """No creature near enough to disturb the player."""
    for c in list(session.game.creatures_within(60)):
        session.debug("remove", c.x, c.y)


def test_holding_a_key_fells_a_tree_and_stops(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    session, game = screen.session, screen.session.game
    session.debug("world", 2)
    name = beside(session, ("broadleaf", "conifer"))
    calm(session)
    key = next(k for k, direction in keys.DIRECTION_KEYS.items() if direction == name)
    told = len(session.messages)
    screen.key_down(pg.K_g, "g", 0, 0.0)
    assert game.turn == 0 and "Gather" in screen.scene(9, 9).prompt
    screen.key_down(key, "", 0, 0.0)
    working = screen.scene(9, 9).working
    assert game.log[-1] == ("gather", name) and 0 < working["share"] < 1
    begun = pixels(screen)
    screen.key_down(pg.K_PERIOD, ".", 0, 0.0)  # leave it for a turn, then go on
    assert screen.scene(9, 9).working["share"] is None and pixels(screen) != begun
    screen.key_down(pg.K_g, "G", pg.KMOD_LSHIFT, 0.0)
    now = 0.0
    while screen.held.key is not None:
        now += 1
        screen.tick(now)
    assert sum(game.character.pack.values()) >= 3 and screen.scene(9, 9).working is None
    assert {entry for entry in game.log if entry[0] == "gather"} == {("gather", name)}
    assert now < 60 and "You gather" in " ".join(text for _, text in session.messages[-3:])
    # The work is one line that counts up, not one a turn; the wait and any new skill begin another.
    assert sum("You work at" in text for _, text in session.messages[told:]) < 5 < now


def test_digging_goes_on_until_the_pack_is_full(path):
    screen = PlayScreen(Session.start(7, path))
    session, game = screen.session, screen.session.game
    session.debug("world", 2)
    beside(session, ("broadleaf",))
    calm(session)
    screen.key_down(pg.K_g, "g", 0, 0.0)
    screen.key_down(pg.K_SPACE, " ", 0, 0.0)
    now = 0.0
    while screen.held.key is not None:
        now += 1
        screen.tick(now)
    assert game.log[-1] == ("gather", "here") and session.view["piles"]
    assert "would not fit" in " ".join(text for _, text in session.messages[-2:])
    assert "t: take 1" in screen.scene(9, 9).prompt
    screen.key_down(pg.K_t, "t", 0, now)
    assert session.view["piles"] == [] and pages.slowed(session.view["character"])


def test_what_cannot_be_done_is_explained(path):
    screen = PlayScreen(Session.start(7, path))
    game = screen.session.game
    screen.key_down(pg.K_t, "t", 0, 0.0)
    assert screen.session.messages[-1][1] == "Nothing lies here to take."
    screen.key_down(pg.K_g, "g", 0, 0.0)
    screen.key_down(pg.K_g, "g", 0, 0.0)  # here, which is the portal
    assert "cannot be gathered" in screen.session.messages[-1][1] and game.log == []
    screen.key_down(pg.K_g, "g", 0, 0.0)
    screen.key_down(pg.K_ESCAPE, "", 0, 0.0)  # called off
    screen.key_down(pg.K_l, "l", 0, 0.0)
    assert game.log == [("move", "e")]


def filled(path) -> PlayScreen:
    """With twenty things in the pack, some to eat, some from another world."""
    screen = PlayScreen(Session.start(7, path))
    screen.session.debug("world", 2)
    for number in (1, 2):
        for code, m in enumerate(nature(7, number).materials):
            if craft_of(m.form) and m.name not in ("wall", "floor"):
                screen.session.debug("give", f"{number}:{code}", 2 + code % 3)
    calm(screen.session)
    return screen


def test_the_pack(path, pygame_ready):
    screen = filled(path)
    session, game = screen.session, screen.session.game
    screen.key_down(pg.K_i, "i", 0, 0.0)
    first = pixels(screen)
    items = session.view["pack"]
    assert len(items) > 15
    for _ in range(len(items) + 3):
        screen.key_down(pg.K_DOWN, "", 0, 0.0)
    assert screen.row == len(items) - 1 and pixels(screen) != first and game.turn == 0
    last = items[-1]
    screen.key_down(pg.K_d, "d", 0, 0.0)
    assert game.log[-1] == ("drop", last["item"], 1)
    screen.key_down(pg.K_d, "D", pg.KMOD_LSHIFT, 0.0)
    assert game.log[-1] == ("drop", last["item"], last["count"] - 1)
    assert screen.row == len(items) - 2 == len(session.view["pack"]) - 1  # and the choice moves up
    screen.row = next(i for i, item in enumerate(session.view["pack"]) if item["edible"])
    food = session.view["pack"][screen.row]["item"]
    screen.key_down(pg.K_e, "e", 0, 0.0)
    assert ("eat", food) in game.log
    screen.key_down(pg.K_ESCAPE, "", 0, 0.0)
    assert screen.sheet is None and not screen.done
    assert replay(7, game.log).fingerprint() == game.fingerprint()


def test_what_the_pack_tells(path):
    items = filled(path).session.view["pack"]
    for item in items:
        words = " ".join(pages.about_item(item, 2))
        assert ("another world" in words) == (item["world"] != 2)
        assert ("cannot tell" in words) == (not item["facts"])
        if item["edible"] and item["effect"] is None:
            assert "do not know what it does" in words


def test_danger_closes_the_pack(path):
    screen = filled(path)
    game = screen.session.game
    screen.key_down(pg.K_i, "i", 0, 0.0)
    kind = next(iter(game.nature.species))
    x, y = next((x, y) for x in range(12, 21) for y in range(12, 21) if game.is_free(x, y, game.nature.species[kind]))
    game.debug("spawn", kind, x, y)  # not yet in the session's last view
    screen.key_down(pg.K_d, "d", 0, 0.0)
    assert screen.sheet is None


def test_things_on_the_ground_can_be_told_apart(pygame_ready):
    seen = {pg.image.tobytes(heaps.picture(form, (120, 120, 120), None, 28), "RGB")
            for form in ("broadleaf", "rock", "crystal", "ground", "rough", "shrub", "fungus")}
    assert len(seen) == 7
    alone, more = (pg.image.tobytes(heaps.picture("rock", (120, 120, 120), None, 28, more), "RGB")
                   for more in (False, True))
    assert alone != more  # a folded corner tells of other things beneath


def test_the_pack_and_the_character_during_a_playback(path, pygame_ready):
    game = filled(path).session.game
    screen = ReplayScreen(Playback(7, [("begin", "herbalist"), *game.log, ("wait",)]), "x")
    screen.playback.jump(1)
    settle(screen.playback)
    assert "remedies" in screen.playback.messages[0][2]
    plain = pixels(screen)
    screen.key_down(pg.K_c, "c", 0, 0.0)
    character = pixels(screen)
    screen.key_down(pg.K_i, "i", 0, 0.0)
    empty = pixels(screen)
    screen.key_down(pg.K_RIGHT, "", 0, 0.0)  # the run can go on meanwhile
    assert screen.playback.goal == 2
    screen.playback.jump(screen.playback.end)
    settle(screen.playback)
    screen.key_down(pg.K_DOWN, "", 0, 0.0)
    screen.key_down(pg.K_d, "d", 0, 0.0)  # changes nothing
    assert screen.row == 1 and len({plain, character, empty, pixels(screen)}) == 4
    assert screen.playback.position == screen.playback.end
    screen.key_down(pg.K_ESCAPE, "", 0, 0.0)
    assert screen.sheet is None


def test_the_help_fits_a_small_window_on_a_few_pages(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    pixels(screen)
    for lines, compass in ((keys.PLAY_HELP, True), (keys.LOOK_HELP, False), (keys.REPLAY_HELP, False)):
        parts = sheets.help_pages(screen.layout, 480, lines, compass)
        assert [line for part in parts for line in part] == lines and len(parts) <= 2
        for name, text in lines:
            assert sum(map(draw.measure(screen.layout.text), (name, text))) < 520
    screen.key_down(pg.K_SLASH, "?", pg.KMOD_LSHIFT, 0.0)
    shown = {pixels(screen)}
    screen.key_down(pg.K_SPACE, " ", 0, 0.0)
    shown.add(pixels(screen))
    assert screen.help and len(shown) == 2
    screen.key_down(pg.K_SPACE, " ", 0, 0.0)
    assert not screen.help and screen.session.game.turn == 0


def test_drawing_is_given_no_game(path):
    view = PlayScreen(Session.start(1, path)).scene(21, 21).view
    json.dumps(view)  # plain data all the way down
    assert (len(view["map"]["rows"][0]), len(view["map"]["rows"])) == (21, 21)


@pytest.mark.parametrize("size", [(1, 1), (300, 200), (640, 480), (1920, 1080)])
def test_every_scene_can_be_painted(size, path, pygame_ready):
    play = PlayScreen(Session.start(7, path))
    back = ReplayScreen(Playback(*read(REPLAYS[0])), "a rather long file name.json")
    back.playback.jump(200)
    settle(back.playback)
    back.full = True
    play.session.game.debug("spawn", "goblin", 17, 16)
    play.session.view = observe(play.session.game)
    play.session.step(("attack", "e"))
    play.session.problem = "Cannot save: disk full"
    away = PlayScreen(Session.start(9, path.with_name("away.json")))
    away.command(("jump", 1))
    away.key_down(pg.K_x, "x", 0, 0.0)
    play.point((60, 60))
    for screen in (play, back, away):
        for zoom in (ZOOMS[0], 0, ZOOMS[-1]):
            screen.zoom = zoom
            for screen.help in (True, False):
                pixels(screen, size)
    full = filled(path.with_name("full.json"))
    for full.sheet in ("start", "pack", "character"):
        for full.row in (0, 5):
            pixels(full, size)


# ---- the command line ------------------------------------------------------


def test_the_command_line(path, capsys, monkeypatch):
    shown = []
    monkeypatch.setattr(window, "run", lambda screen: shown.append(screen))
    save_to = ["--save", str(path)]
    assert main(["play", "--seed", "7", *save_to]) == 0
    assert main(["play", "--seed", "8", *save_to]) == 1
    assert "--force" in capsys.readouterr().err and load(path).seed == 7
    assert main(["play", *save_to]) == 0 and shown[-1].session.game.seed == 7
    assert main(["play", "--seed", "8", "--force", *save_to]) == 0 and load(path).seed == 8
    assert main(["replay", str(path)]) == 0 and shown[-1].playback.game.seed == 8
    path.unlink()
    assert main(["replay", str(path)]) == 1
    assert main(["play", *save_to]) == 0
    assert str(load(path).seed) in capsys.readouterr().out


def test_a_background_on_the_command_line(path, capsys, monkeypatch):
    shown = []
    monkeypatch.setattr(window, "run", shown.append)
    save_to = ["--save", str(path)]
    assert main(["play", "--seed", "7", "--background", "hunter", *save_to]) == 0
    assert shown[-1].sheet is None and load(path).seed == 7
    assert shown[-1].session.game.log == [("begin", "hunter")]
    shown[-1].close()
    assert main(["play", *save_to]) == 0 and shown[-1].sheet is None  # it goes on without asking
    assert main(["play", "--background", "scholar", *save_to]) == 1 and "too late" in capsys.readouterr().err
    assert main(["play", "--seed", "8", "--force", *save_to]) == 0 and shown[-1].sheet == "start"


@pytest.mark.parametrize("version", range(1, FORMAT))
def test_a_run_from_an_earlier_version_is_kept_and_a_new_one_begun(version, path, capsys, monkeypatch):
    shown = []
    monkeypatch.setattr(window, "run", shown.append)
    old = json.dumps({"format": version, "seed": 7, "log": [["wait"]]})
    for name in (f"run-format{version}.json", f"run-format{version}-2.json"):
        path.write_text(old)
        assert main(["play", "--save", str(path)]) == 0
        assert (path.parent / name).read_text() == old  # neither changed nor lost
        assert load(path).turn == 0
        out = capsys.readouterr().out
        assert "earlier version" in out and name in out and "new one starts" in out
        assert name in shown[-1].session.messages[-1][1]  # said in the window too
    path.write_text(old)
    assert main(["play", "--seed", "5", "--save", str(path)]) == 0 and load(path).seed == 5
    assert main(["play", "--save", str(path)]) == 0 and load(path).seed == 5  # the new one goes on


@pytest.mark.parametrize("text", [
    "notes", "[]", "",
    f'{{"format": {FORMAT}, "seed": 1, "log": []}}',
    '{"format": 99, "seed": 1, "log": []}', '{"format": 1}',
])
def test_a_damaged_or_unknown_file_is_not_touched(path, text, capsys):
    path.write_text(text)
    assert set_aside(path) is None
    assert main(["play", "--save", str(path)]) == 1
    assert capsys.readouterr().err.count("\n") == 1
    assert path.read_text() == text and list(path.parent.iterdir()) == [path]


def test_a_refused_step_is_not_hidden(path):
    # The screen asks only for legal actions, so a refusal is a bug and must be loud.
    with pytest.raises(IllegalAction):
        Session.start(7, path).step(("attack", "n"))


def test_the_help_names_every_command():
    words = " ".join(f"{name} {text}" for name, text in keys.PLAY_HELP)
    for part in ("y u b n", "Look around", "mouse", "Quit", "Attack", "Enter", "PLAYTEST", "wakes you up", "Shift+N",
                 "Gather", "pack", "Study"):
        assert part in words
