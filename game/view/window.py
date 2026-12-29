"""The window and its loop. Decisions are left to session, playback, keys and layout."""

from time import monotonic

import pygame as pg

from game.agent.view import describe_all
from game.core import observe
from game.core.state import PLAYER_ID

from . import draw, keys
from .keys import Held
from .layout import SMALLEST, ZOOMS, arrange
from .look import Cursor, describe
from .playback import Playback, full_view
from .session import Session, new_seed
from .tiles import MARGIN

LOOK_HINT = ["Move the eye; shift for 5 cells", "Tab: next creature or thing", "x or Esc: stop looking"]
POLL = 0.5  # seconds between looks at the run's file, which another program may write


class Screen:
    """What playing and playing back have in common. A subclass handles commands and makes scenes."""

    title = ""
    help_lines: list[tuple[str, str]] = []
    replay = False

    def __init__(self):
        self.done = False
        self.help = False
        self.zoom = 0
        self.scroll = 0
        self.held = Held()
        self.cursor: Cursor | None = None  # while looking around with the keyboard
        self.mouse: tuple[int, int] | None = None  # where it points, until a key is pressed
        self.layout = arrange(*SMALLEST)

    def key_down(self, key: int, text: str, mod: int, now: float) -> None:
        self.held.release()
        self.mouse = None
        command = keys.look_command(key, text, mod) if self.cursor else self.read_key(key, text, mod)
        if self.help and command != ("quit",):
            self.help = False  # any key closes it, and does nothing else
            return
        if command is None:
            return
        match command:
            case ("quit",):
                self.done = True
            case ("help",):
                self.help = True
            case ("close",):
                pass
            case ("zoom", by):
                self.zoom = max(ZOOMS[0], min(ZOOMS[-1], self.zoom + by))
            case ("scroll", by):
                self.scroll_by(by)
            case _ if self.do(command):
                self.held.press(key, command, now)

    def do(self, command: tuple, repeated: bool = False) -> bool:
        """Carry a command out. True if it may go on repeating while the key is held."""
        match command:
            case ("look",):
                self.cursor = None if self.cursor else Cursor(self.view(1, 1))
                return False
            case ("eye", name, steps):
                self.cursor.move(self.view(1, 1), name, steps, self.layout.reach)
                return True
            case ("sight", by):
                self.cursor.jump(self.view(self.layout.columns, self.layout.rows), by, self.layout.reach)
                return True
        return self.command(command, repeated)

    def point(self, position: tuple[int, int] | None) -> bool:
        """The mouse has moved there, or away. True if it points at another cell now."""
        before = self.mouse and self.layout.cell_under(*self.mouse)
        self.mouse = position
        return before != (position and self.layout.cell_under(*position))

    def looked_at(self, view: dict) -> dict | None:
        """What is known of the cell under the mouse, or else under the cursor."""
        under = self.mouse and self.layout.cell_under(*self.mouse)
        if under:
            x, y = (view["x"] + under[0] - self.layout.columns // 2, view["y"] + under[1] - self.layout.rows // 2)
        elif self.cursor:
            self.cursor.keep(view, self.layout.reach)
            x, y = self.cursor.x, self.cursor.y
        else:
            return None
        return describe(view, x, y) | {"eye": not under}

    def help_shown(self) -> list[tuple[str, str]] | None:
        return None if not self.help else keys.LOOK_HELP if self.cursor else self.help_lines

    def scroll_by(self, lines: int) -> None:
        self.scroll = max(0, min(self.scroll + lines, self.message_count()))

    def paint(self, surface: pg.Surface) -> None:
        self.layout = arrange(*surface.get_size(), self.zoom, self.replay)
        draw.paint(surface, self.layout, self.scene(self.layout.columns, self.layout.rows))

    # For subclasses.

    def view(self, columns: int, rows: int) -> dict:
        """What is known now, on a map of this size."""
        raise NotImplementedError

    def read_key(self, key: int, text: str, mod: int) -> tuple | None:
        raise NotImplementedError

    def command(self, command: tuple, repeated: bool = False) -> bool:
        """The same for the commands of this screen alone."""
        raise NotImplementedError

    def click(self, position: tuple[int, int]) -> None:
        pass

    def tick(self, now: float) -> bool:
        """Do what is due. True if the picture changed."""
        raise NotImplementedError

    def wait(self, now: float) -> float:
        """Seconds the loop may sleep if no event comes."""
        raise NotImplementedError

    def message_count(self) -> int:
        raise NotImplementedError

    def scene(self, columns: int, rows: int) -> draw.Scene:
        raise NotImplementedError

    def close(self) -> None:
        pass


class PlayScreen(Screen):
    title = "Countless"
    help_lines = keys.PLAY_HELP

    def __init__(self, session: Session):
        super().__init__()
        self.banner: tuple[str, str] | None = None  # up from arriving in a world until the next key
        self.session = session
        self.next_seed = new_seed()  # chosen now, so that the death screen can show it

    def read_key(self, key, text, mod):
        self.banner = None
        return keys.play_command(key, text, mod)

    def command(self, command, repeated=False):
        before = self.session.view
        going_on = self._carry_out(command, repeated)
        return not self._look_up(before) and going_on

    def _look_up(self, before: dict) -> bool:
        """Announce the world if it is another one than before."""
        world = self.session.view["world"]
        if world["number"] == before["world"]["number"]:
            return False
        self.banner = _arrival(world)
        return True

    def _carry_out(self, command: tuple, repeated: bool) -> bool:
        session = self.session
        before = session.view
        if command == ("new",):
            if not before["alive"]:
                session.restart(self.next_seed)
                self.next_seed = new_seed()
                self.scroll = 0
            return False
        if command[0] == "jump":
            number = before["world"]["number"] + command[1]
            if before["alive"] and number >= 0:  # home is the first
                self.scroll = 0
                session.debug("world", number)
            return False
        action = keys.intent(command, before["legal_actions"])
        # A held key never starts an attack, so running into a creature is safe.
        if action is None or (repeated and action[0] == "attack"):
            return False
        self.scroll = 0
        played = session.step(action)
        return played and action[0] in ("move", "wait", "attack") and not keys.danger(before, session.view)

    def tick(self, now):
        changed = False
        command = self.held.due(now)
        if command:
            if not self.do(command, repeated=True):
                self.held.release()
            changed = True
        session = self.session
        told, before = (session.problem, len(session.messages)), session.view
        session.save_if_due()
        followed = session.sync()
        self._look_up(before)
        return followed or changed or told != (session.problem, len(session.messages))

    def wait(self, now):
        waits = (POLL, self.held.wait(now), self.session.save_wait())
        return min(wait for wait in waits if wait is not None)

    def message_count(self):
        return len(self.session.messages)

    def view(self, columns, rows):
        return observe(self.session.game, columns, rows)

    def scene(self, columns, rows):
        session = self.session
        view = self.view(columns + 2 * MARGIN, rows + 2 * MARGIN)
        return draw.Scene(
            view=view,
            look=self.looked_at(view),
            looking=self.cursor is not None,
            messages=session.messages,
            scroll=self.scroll,
            hint=LOOK_HINT if self.cursor else
                 ["x or mouse: look around", "< and >: playtest, other worlds", f"Seed {session.game.seed}",
                  "?: help, q: quit"],
            compass=True,
            warning=session.problem,
            help=self.help_shown(),
            prompt="Enter: step into the portal" if ("enter",) in view["legal_actions"] else None,
            banner=self.banner,
            ending=[] if view["alive"] else self._ending(view),
        )

    def _ending(self, view: dict) -> list[str]:
        deaths = [e for e in view["events"] if e["type"] == "death" and e["id"] == PLAYER_ID]
        lines = ["You died", *describe_all(deaths)]
        if ("respawn",) in view["legal_actions"]:
            lines.append("R: wake up at this world's gate")
        return [*lines, f"Shift+N: new run, with seed {self.next_seed}", "Q: quit"]

    def close(self):
        self.session.save()


class ReplayScreen(Screen):
    title = "Countless: replay"
    help_lines = keys.REPLAY_HELP
    replay = True

    def __init__(self, playback: Playback, name: str):
        super().__init__()
        self.playback = playback
        self.name = name
        self.full = False
        self._last: float | None = None  # when the last tick was

    def read_key(self, key, text, mod):
        command = keys.replay_command(key, text, mod)
        if command == ("look",):
            self.playback.playing = False  # hold still while one looks
        return command

    def command(self, command, repeated=False):
        playback = self.playback
        match command:
            case ("toggle",):
                playback.toggle()
            case ("full",):
                self.full = not self.full
            case ("faster", by):
                playback.faster(by)
            case ("start",):
                playback.skip(-playback.goal)
            case ("end",):
                playback.skip(playback.end - playback.goal)
            case ("skip", count):
                # While a held key's last jump is still being worked out, wait for it.
                if not repeated or playback.goal == playback.position:
                    playback.skip(count)
                return True
        return False

    def click(self, position):
        x, y, width, height = draw.bar_track(self.layout)
        if x <= position[0] < x + width and y <= position[1] < y + height:
            self.playback.jump(round(self.playback.end * (position[0] - x) / max(1, width - 1)))

    def tick(self, now):
        elapsed = 0.0 if self._last is None else min(0.25, now - self._last)
        self._last = now
        command = self.held.due(now)
        if command:
            self.do(command, repeated=True)
        was_playing = self.playback.playing
        moved = self.playback.tick(elapsed)
        return moved or bool(command) or self.playback.playing != was_playing

    def wait(self, now):
        if self.playback.goal != self.playback.position:
            return 0.0
        if self.playback.playing:
            return 1 / 60
        held = self.held.wait(now)
        return POLL if held is None else held

    def message_count(self):
        return len(self.playback.messages)

    def view(self, columns, rows):
        return (full_view if self.full else observe)(self.playback.game, columns, rows)

    def scene(self, columns, rows):
        p = self.playback
        view = self.view(columns + 2 * MARGIN, rows + 2 * MARGIN)
        return draw.Scene(
            view=view,
            look=self.looked_at(view),
            looking=self.cursor is not None,
            # The panel holds far fewer than 50 lines, and a long run has thousands.
            messages=[(turn, text) for _, turn, text in p.messages[-(self.scroll + 50) :]],
            scroll=self.scroll,
            hint=LOOK_HINT if self.cursor else
                 [self.name, f"Seed {p.game.seed}", "space: play, f: full state", "x or mouse: look around",
                  "?: help, q: quit"],
            full=self.full,
            banner=_arrival(p.arrived()) if p.arrived() else None,
            progress={
                "position": p.position, "end": p.end, "playing": p.playing, "speed": p.speed,
                "expected": p.expected, "matches": p.matches, "verdict": p.verdict(),
            },
            help=self.help_shown(),
        )


def _arrival(world: dict) -> tuple[str, str]:
    return world["name"], f"World {world['number']}"


def run(screen: Screen, size: tuple[int, int] | None = None) -> None:
    """Show a screen until it is done. Whatever happens, the screen is closed, which saves the run."""
    try:
        # Only the parts needed: pygame.init() would also open a sound device.
        pg.display.init()
        pg.font.init()
        pg.display.set_caption(screen.title)
        pg.display.set_mode(size or _first_size(), pg.RESIZABLE)
        _loop(screen)
    except KeyboardInterrupt:
        pass  # Ctrl+C in the terminal is one more way to leave
    finally:
        try:
            screen.close()
        finally:
            draw.forget()
            pg.quit()


def _first_size() -> tuple[int, int]:
    """Most of the desktop, so that text starts out larger on a screen with more pixels."""
    width, height = pg.display.get_desktop_sizes()[0]
    return max(SMALLEST[0], width * 5 // 6), max(SMALLEST[1], height * 5 // 6)


def _loop(screen: Screen) -> None:
    stale = True
    while not screen.done:
        if stale:
            screen.paint(pg.display.get_surface())
            pg.display.flip()
        # Sleep until something happens. 0 would mean no limit, so wait 1 ms at least.
        first = pg.event.wait(max(1, round(1000 * screen.wait(monotonic()))))
        stale = False
        for event in [first, *pg.event.get()]:
            stale |= _handle(screen, event)
            if screen.done:
                return
        stale |= screen.tick(monotonic())


def _handle(screen: Screen, event: pg.event.Event) -> bool:
    """Pass one event on. True if the picture may have changed."""
    if event.type == pg.QUIT:
        screen.done = True
    elif event.type == pg.KEYDOWN:
        screen.key_down(event.key, event.unicode, event.mod, monotonic())
    elif event.type == pg.KEYUP:
        screen.held.release(event.key)
        return False
    elif event.type == pg.WINDOWFOCUSLOST:
        screen.held.release()  # its release will go to another window
        return False
    elif event.type == pg.MOUSEWHEEL:
        screen.scroll_by(event.y)
    elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
        screen.click(event.pos)
    elif event.type == pg.MOUSEMOTION:
        return screen.point(event.pos)
    elif event.type == pg.WINDOWLEAVE:
        return screen.point(None)
    else:
        return event.type in (pg.VIDEORESIZE, pg.WINDOWSIZECHANGED, pg.WINDOWEXPOSED)
    return True
