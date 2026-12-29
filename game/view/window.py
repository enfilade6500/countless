"""The window and its loop. Decisions are left to session, playback, keys and layout."""

from time import monotonic

import pygame as pg

from game.agent.view import describe_all
from game.core import observe
from game.core.observe import examine
from game.core.state import DIRECTIONS, PLAYER_ID

from . import draw, keys, panels, sheets
from .keys import Held
from .layout import SMALLEST, ZOOMS, arrange
from .look import LEAP, STRIDES, Cursor, describe
from .pages import CHOICES, NOBODY, sentence
from .playback import Playback, full_view, with_looks
from .session import Session, new_seed
from .tiles import MARGIN

POLL = 0.5  # seconds between looks at the run's file, which another program may write


class Screen:
    """What playing and playing back have in common. A subclass handles commands and makes scenes."""

    title = ""
    help_lines: list[tuple[str, str]] = []
    replay = False

    def __init__(self):
        self.done = False
        self.help = False
        self.page = 0  # of the help
        self.zoom = 0
        self.scroll = 0
        self.held = Held()
        self.cursor: Cursor | None = None  # while looking around with the keyboard
        self.mouse: tuple[int, int] | None = None  # where it points, until a key is pressed
        self.sheet: str | None = None  # "pack", "character" or "start", while it covers the map
        self.row = 0  # the line chosen in it
        self.layout = arrange(*SMALLEST)
        self.size = SMALLEST

    def key_down(self, key: int, text: str, mod: int, now: float) -> None:
        self.held.release()
        self.mouse = None
        command = self.read(key, text, mod)
        if self.help and command != ("quit",):
            self._turn_page(command)  # any key turns to the next page or closes it, and does nothing else
            return
        if command is None:
            return
        match command:
            case ("quit",):
                self.done = True
            case ("help",):
                self.help, self.page = True, 0
            case ("close",) if self.sheet != "start":
                self.sheet = None
            case ("zoom", by):
                self.zoom = max(ZOOMS[0], min(ZOOMS[-1], self.zoom + by))
            case ("scroll", by):
                self.scroll_by(by)
            case _ if self.do(command):
                self.held.press(key, command, now)

    def read(self, key: int, text: str, mod: int) -> tuple | None:
        """The command for a key, by what is on show."""
        if self.sheet:
            return keys.sheet_command(key, text, mod)
        return keys.look_command(key, text, mod) if self.cursor else self.read_key(key, text, mod)

    def _turn_page(self, command: tuple | None) -> None:
        pages = sheets.help_pages(self.layout, self.size[1], self.help_shown(), self.has_compass())
        self.page += 1
        if command == ("close",) or self.page >= len(pages):
            self.help = False

    def do(self, command: tuple, repeated: bool = False) -> bool:
        """Carry a command out. True if it may go on repeating while the key is held."""
        match command:
            case ("look",):
                self.cursor = None if self.cursor else Cursor(self.view(1, 1))
                return False
            case ("eye", name, steps):
                self.cursor.move(name, steps, self.held.repeats if repeated else 0)
                return True
            case ("sight", by):
                view = self.view(1, 1)
                across = 2 * view["sight"] + 1  # everything in sight, whatever the window shows
                self.cursor.jump(self.view(across, across), by)
                return True
            case ("stride",):
                self.cursor.change_stride()
                return False
            case ("home",):
                self.cursor.home(self.view(1, 1))
                return False
            case ("sheet", name):
                self.sheet, self.row = None if self.sheet == name else name, 0
                return False
            case ("choose", by):
                self.row = max(0, min(self.rows() - 1, self.row + by))
                return True
        return self.command(command, repeated)

    def rows(self) -> int:
        """How many lines there are to choose from in the sheet on show."""
        return {"pack": len(self.view(1, 1)["pack"]), "start": len(CHOICES)}.get(self.sheet, 0)

    def point(self, position: tuple[int, int] | None) -> bool:
        """The mouse has moved there, or away. True if it points at another cell now."""
        before = self.mouse and self.layout.cell_under(*self.mouse)
        self.mouse = position
        return before != (position and self.layout.cell_under(*position)) and not self.sheet

    def click(self, position: tuple[int, int]) -> None:
        """While looking around, the eye goes to where the mouse clicks."""
        under = self.layout.cell_under(*position)
        if self.cursor and under and not self.sheet and not self.help:
            middle = self.cursor.middle
            self.cursor.x = middle[0] + under[0] - self.layout.columns // 2
            self.cursor.y = middle[1] + under[1] - self.layout.rows // 2
            self.mouse = None

    def looked_at(self, view: dict) -> dict | None:
        """What is known of the cell under the mouse, or else under the cursor."""
        under = self.mouse and not self.sheet and self.layout.cell_under(*self.mouse)
        if under:
            x, y = view["map"]["left"] + MARGIN + under[0], view["map"]["top"] + MARGIN + under[1]
        elif self.cursor:
            x, y = self.cursor.x, self.cursor.y
        else:
            return None
        return describe(view, x, y) | {"eye": not under}

    def help_shown(self) -> list[tuple[str, str]] | None:
        if not self.help:
            return None
        return keys.SHEET_HELP if self.sheet else keys.LOOK_HELP if self.cursor else self.help_lines

    def has_compass(self) -> bool:
        """Whether the help shows the keys that move the player."""
        return not self.replay and not self.sheet and not self.cursor

    def scroll_by(self, lines: int) -> None:
        self.scroll = max(0, min(self.scroll + lines, self.message_count()))

    def paint(self, surface: pg.Surface) -> None:
        self.size = surface.get_size()
        self.layout = arrange(*self.size, self.zoom, self.replay)
        draw.paint(surface, self.layout, self.scene(self.layout.columns, self.layout.rows))

    def shown(self, columns: int, rows: int) -> dict:
        """The view for a map of this size: around the player, or wherever the eye has gone."""
        at = self.cursor.follow((max(0, columns // 2 - 1), max(0, rows // 2 - 1))) if self.cursor else None
        return self.view(columns + 2 * MARGIN, rows + 2 * MARGIN, at)

    def look_hint(self) -> list[str]:
        stride = self.cursor.stride
        return [f"Steps of {stride}; a: change to {STRIDES[(STRIDES.index(stride) + 1) % len(STRIDES)]}",
                f"Shift: {LEAP} times as far", "Tab: next thing, Home: back"]

    # For subclasses.

    def view(self, columns: int, rows: int, at: tuple[int, int] | None = None) -> dict:
        """What is known now, on a map of this size around this place, or around the player."""
        raise NotImplementedError

    def read_key(self, key: int, text: str, mod: int) -> tuple | None:
        raise NotImplementedError

    def command(self, command: tuple, repeated: bool = False) -> bool:
        """The same for the commands of this screen alone."""
        raise NotImplementedError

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

    def __init__(self, session: Session, ask: bool = False):
        """`ask` who the player was. That is for a run in which nothing has happened yet."""
        super().__init__()
        self.sheet = "start" if ask else None
        self.asking = False  # where to gather
        self.banner: tuple[str, str] | None = None  # up from arriving in a world until the next key
        self.session = session
        self.next_seed = new_seed()  # chosen now, so that the death screen can show it

    def read_key(self, key, text, mod):
        self.banner = None
        if self.asking:
            self.asking = False
            return keys.gather_command(key, text, mod)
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
        match command:
            case ("new",):
                if not before["alive"]:
                    session.restart(self.next_seed)
                    self.next_seed = new_seed()
                    self.scroll = 0
                    self.cursor = None
                    self.sheet, self.row = "start" if not session.game.log else None, 0
                return False
            case ("pick", row):
                if self.sheet == "start" and row < len(CHOICES):
                    self.row = row
                return False
            case ("accept",):
                if self.sheet == "start":
                    if CHOICES[self.row] != NOBODY and not session.game.log:
                        session.begin(CHOICES[self.row])
                    self.sheet = None
                return False
            case ("drop", every):
                if self.sheet == "pack" and before["pack"]:
                    item = before["pack"][self.row]
                    self._try(("drop", item["item"], item["count"] if every else 1))
                return False
            case ("eat",):
                if self.sheet == "pack" and before["pack"]:
                    self._try(("eat", before["pack"][self.row]["item"]))
                return False
            case ("take",):
                self._try(command)
                return False
            case ("study",):
                return self._try(("study", self.cursor.x, self.cursor.y))
            case ("gather",):
                self.asking = before["alive"]
                return False
            case ("again",):
                return self._gather(_unfinished(before))
            case ("gather", name):
                return self._gather(name)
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

    def _try(self, action: tuple) -> bool:
        """Do something that may not be possible, and then say why. True if it was done, and may be done again."""
        session = self.session
        before = session.view
        if not before["alive"]:
            return False
        self.scroll = 0
        reason = session.attempt(action)
        if reason:
            session.note(sentence(reason))
        after = session.view
        self.row = max(0, min(self.row, self.rows() - 1))
        alarmed = keys.danger(before, after)
        if alarmed:
            self.sheet = None  # something the player should see
        return not reason and not alarmed

    def _gather(self, name: str) -> bool:
        """One turn of gathering. True if there is more to do: the job is unfinished, or there is more of the same."""
        view = self.session.view
        dx, dy = DIRECTIONS.get(name, (0, 0))
        x, y = view["x"] + dx, view["y"] + dy
        was = examine(view, x, y)["material"]
        if not self._try(("gather", name)):
            return False
        view = self.session.view
        full = any(event["type"] == "gather" and event["left"] for event in view["events"])
        return not full and examine(view, x, y)["material"]["name"] == was["name"]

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
        if followed:
            self.row = max(0, min(self.row, self.rows() - 1))
            if self.sheet == "start" and session.game.log:
                self.sheet = None  # someone else has begun this run
        self._look_up(before)
        return followed or changed or told != (session.problem, len(session.messages))

    def wait(self, now):
        waits = (POLL, self.held.wait(now), self.session.save_wait())
        return min(wait for wait in waits if wait is not None)

    def message_count(self):
        return len(self.session.messages)

    def view(self, columns, rows, at=None):
        game = self.session.game
        return with_looks(game, observe(game, columns, rows, at))

    def scene(self, columns, rows):
        session = self.session
        view = self.shown(columns, rows)
        return draw.Scene(
            view=view,
            look=self.looked_at(view),
            looking=self.cursor is not None,
            messages=session.messages,
            scroll=self.scroll,
            hint=[*self.look_hint(), "s: study it, x: stop looking"] if self.cursor else
                 ["x or mouse: look around", "g: gather, i: pack, c: you", "< and >: playtest, other worlds",
                  f"Seed {session.game.seed}", "?: help, q: quit"],
            compass=True,
            warning=session.problem,
            help=self.help_shown(),
            page=self.page,
            sheet=self.sheet,
            row=self.row,
            working=_working(view),
            prompt=None if self.cursor else self._prompt(view),
            banner=None if self.sheet else self.banner,
            ending=[] if view["alive"] else self._ending(view),
        )

    def _prompt(self, view: dict) -> str | None:
        """What can be done right here."""
        if self.asking:
            work = view["character"]["work"]
            begun = work and max(abs(work["x"] - view["x"]), abs(work["y"] - view["y"])) <= 1
            return "Gather where? A direction, or . for here" + (", or g to go on" if begun else "")
        offers = []
        pile = next((p["items"] for p in view["piles"] if (p["x"], p["y"]) == (view["x"], view["y"])), None)
        if pile:
            more = f" and {len(pile) - 2} more" if len(pile) > 2 else ""
            offers.append("t: take " + ", ".join(f"{i['count']} {i['name']}" for i in pile[:2]) + more)
        if ("enter",) in view["legal_actions"]:
            offers.append("Enter: step into the portal")
        return "   ".join(offers) or None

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

    def read(self, key, text, mod):
        # The pack can be leafed through while the run plays on.
        if self.sheet and not self.help and keys.sheet_command(key, text, mod) is None:
            return keys.replay_command(key, text, mod)
        return super().read(key, text, mod)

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
        x, y, width, height = panels.bar_track(self.layout)
        if x <= position[0] < x + width and y <= position[1] < y + height:
            self.playback.jump(round(self.playback.end * (position[0] - x) / max(1, width - 1)))
        else:
            super().click(position)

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

    def view(self, columns, rows, at=None):
        game = self.playback.game
        return with_looks(game, (full_view if self.full else observe)(game, columns, rows, at))

    def scene(self, columns, rows):
        p = self.playback
        view = self.shown(columns, rows)
        self.row = max(0, min(self.row, len(view["pack"]) - 1))
        return draw.Scene(
            view=view,
            look=self.looked_at(view),
            looking=self.cursor is not None,
            # The panel holds far fewer than 50 lines, and a long run has thousands.
            messages=[(turn, text) for _, turn, text in p.messages[-(self.scroll + 50) :]],
            scroll=self.scroll,
            hint=[*self.look_hint(), "x: stop looking"] if self.cursor else
                 [self.name, f"Seed {p.game.seed}", "space: play, f: full state", "x or mouse: look around",
                  "i: pack, c: character", "?: help, q: quit"],
            full=self.full,
            sheet=self.sheet,
            row=self.row,
            working=_working(view),
            playing=False,
            page=self.page,
            banner=_arrival(p.arrived()) if p.arrived() and not self.sheet else None,
            progress={
                "position": p.position, "end": p.end, "playing": p.playing, "speed": p.speed,
                "expected": p.expected, "matches": p.matches, "verdict": p.verdict(),
            },
            help=self.help_shown(),
        )


def _unfinished(view: dict) -> str:
    """Where the job lies that was begun and not finished: a direction, or else here."""
    work = view["character"]["work"]
    if work:
        way = work["x"] - view["x"], work["y"] - view["y"]
        return next((name for name, step in DIRECTIONS.items() if step == way), "here")
    return "here"


def _working(view: dict) -> dict | None:
    """The job in hand, to be shown on the map. How much there is to do is told only while one is at it."""
    work = view["character"]["work"]
    if not work:
        return None
    needed = next((e["needed"] for e in view["events"] if e["type"] == "work"), None)
    return {"x": work["x"], "y": work["y"], "share": work["done"] / needed if needed else None}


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
