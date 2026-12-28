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
from game.core import Game, IllegalAction, load, observe, replay, save  # noqa: E402
from game.testkit.bots import WalkerBot  # noqa: E402
from game.view import keys, window  # noqa: E402
from game.view.__main__ import main  # noqa: E402
from game.view.keys import Held, danger, intent, play_command, replay_command  # noqa: E402
from game.view.layout import ZOOMS, arrange, wrap  # noqa: E402
from game.view.playback import SNAPSHOTS, WORK, BadRecording, Playback, full_view, read  # noqa: E402
from game.view.session import RETRY, SPACING, Session  # noqa: E402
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
    window.draw.forget_fonts()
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
    modules = "game.core, game.agent.cli, game.view.session, game.view.playback, game.view.layout"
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
        assert command(pg.K_LSHIFT) is None
    assert play_command(pg.K_l, "", pg.KMOD_LCTRL) is None
    assert replay_command(pg.K_RIGHT) == ("skip", 1)
    assert replay_command(pg.K_LEFT, "", pg.KMOD_LSHIFT) == ("skip", -100)


def test_moving_into_a_creature_attacks_it():
    legal = [("wait",), ("move", "n"), ("attack", "e")]
    assert intent(("go", "n"), legal) == ("move", "n")
    assert intent(("go", "e"), legal) == ("attack", "e")
    assert intent(("go", "s"), legal) is None
    assert intent(("wait",), legal) == ("wait",)
    assert intent(("wait",), []) is None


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


def test_danger_is_a_new_creature_or_a_wound():
    calm = {"hp": 5, "creatures": [{"id": 1}]}
    assert not danger(calm, {"hp": 6, "creatures": [{"id": 1}]})
    assert not danger(calm, {"hp": 5, "creatures": []})
    assert danger(calm, {"hp": 4, "creatures": []})
    assert danger(calm, {"hp": 5, "creatures": [{"id": 1}, {"id": 2}]})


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
    '{"seed": 1, "log": [], "checkpoints": [3]}',
])
def test_files_that_are_not_recordings_are_refused(path, text):
    path.write_text(text)
    with pytest.raises(BadRecording):
        read(path)


def test_the_full_view_adds_only_what_is_hidden():
    game = settle_at(640)
    seen, full = observe(game, 41, 31), full_view(game, 41, 31)
    for known, all_ in zip(seen["map"]["rows"], full["map"]["rows"], strict=True):
        assert all(a == k or (k == " " and a in "%'") for k, a in zip(known, all_, strict=True))
    assert [c for c in full["creatures"] if not c.get("hidden")] == seen["creatures"]
    assert any(c.get("hidden") for c in full["creatures"])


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


def test_death_and_a_new_run(path, pygame_ready):
    screen = PlayScreen(Session.start(7, path))
    screen.key_down(pg.K_r, "r", 0, 0.0)
    assert screen.session.game.seed == 7  # R does nothing while alive
    kill(screen.session)
    assert screen.scene(9, 9).ending[0] == "You died"
    seed = screen.next_seed
    assert str(seed) in " ".join(screen.scene(9, 9).ending)
    turn = screen.session.game.turn
    screen.key_down(pg.K_RIGHT, "", 0, 0.0)
    assert screen.session.game.turn == turn
    pixels(screen)
    screen.key_down(pg.K_r, "r", 0, 0.0)
    assert load(path).seed == seed and load(path).turn == 0
    assert not load(next(path.parent.glob("run-seed7-turn*.json"))).player.alive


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
    x, y, width, height = window.draw.bar_track(screen.layout)
    screen.click((x + width // 2, y + height // 2))
    assert screen.playback.goal == 50
    screen.click((x + width // 2, y - 40))
    assert screen.playback.goal == 50


def test_nothing_hidden_changes_the_picture(path, pygame_ready):
    # Two games alike to the player: the second has other walls and creatures out of sight.
    screen = PlayScreen(Session.start(1, path))
    before = pixels(screen)
    game = screen.session.game
    hidden = [(x, y) for y in range(8, 25) for x in range(4, 29)
              if game.is_free(x, y) and not game.window("seen", x, y, 1, 1)[0, 0]]
    assert len(hidden) > 5
    game.debug("spawn", "goblin", *hidden[0])
    game.last_events.clear()
    for x, y in hidden[1:]:
        game.chunks[x // 32, y // 32].tiles_grid[y % 32, x % 32] = 0
    assert pixels(screen) == before
    replaying = ReplayScreen(Playback(1, []), "x")
    without = pixels(replaying)
    replaying.command(("full",))
    assert pixels(replaying) != without  # the test would notice, and the switch works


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
    for screen in (play, back):
        for zoom in (ZOOMS[0], 0, ZOOMS[-1]):
            screen.zoom = zoom
            for screen.help in (True, False):
                pixels(screen, size)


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


def test_a_refused_step_is_not_hidden(path):
    # The screen asks only for legal actions, so a refusal is a bug and must be loud.
    with pytest.raises(IllegalAction):
        Session.start(7, path).step(("attack", "n"))


def test_the_help_names_every_command():
    words = " ".join(f"{name} {text}" for name, text in keys.PLAY_HELP)
    assert "y u b n" in words and "Quit" in words and "Attack" in words
