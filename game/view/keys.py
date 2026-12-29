"""What each key means, and what happens while one is held. Needs pygame's constants but no window."""

import pygame as pg

from .look import LEAP, distance

DIRECTION_KEYS = {
    pg.K_UP: "n", pg.K_DOWN: "s", pg.K_LEFT: "w", pg.K_RIGHT: "e",
    pg.K_k: "n", pg.K_j: "s", pg.K_h: "w", pg.K_l: "e",
    pg.K_y: "nw", pg.K_u: "ne", pg.K_b: "sw", pg.K_n: "se",
    pg.K_KP8: "n", pg.K_KP2: "s", pg.K_KP4: "w", pg.K_KP6: "e",
    pg.K_KP7: "nw", pg.K_KP9: "ne", pg.K_KP1: "sw", pg.K_KP3: "se",
    # The numpad's corners as they are on keyboards without one; fn + arrows on many laptops.
    pg.K_HOME: "nw", pg.K_PAGEUP: "ne", pg.K_END: "sw", pg.K_PAGEDOWN: "se",
}

PLAY_HELP = [
    ("Move", "arrows, numpad, or the keys above"),
    ("Diagonals", "y u b n, or Home PgUp End PgDn"),
    ("Attack", "move into a creature"),
    ("Wait a turn", ".  space  numpad 5"),
    ("Look around", "x or ;  as far as you like; or the mouse"),
    ("Gather", "g and a direction, or . for here"),
    ("Go on gathering", "hold that key, or Shift+G"),
    ("Take what lies here", "t"),
    ("Your pack", "i  to drop things, eat, or read of them"),
    ("Yourself", "c  for base stats and skills"),
    ("Study a thing", "look at it, then s"),
    ("Step into a portal", "Enter, while standing on it"),
    ("When dead", "R wakes you up, Shift+N is a new run"),
    ("Hold a key", "to repeat it; it stops at danger"),
    ("Older messages", "mouse wheel, or [ and ]"),
    ("Size", "+ and - , far out to see all in sight"),
    ("PLAYTEST: next world", ">  or Tab"),
    ("PLAYTEST: previous", "<  or Shift+Tab"),
    ("Help", "? or F1"),
    ("Quit", "q (the run is always saved)"),
]
REPLAY_HELP = [
    ("Play or pause", "space"),
    ("One entry", "left and right"),
    ("100 entries", "shift + left and right, or PgUp and PgDn"),
    ("Start, end", "Home and End, or click the bar"),
    ("Speed", "up and down"),
    ("Full state", "f (also what the player cannot see)"),
    ("Look around", "x or ;  or point with the mouse"),
    ("Pack, character", "i  and  c, also while it plays"),
    ("Older messages", "mouse wheel, or [ and ]"),
    ("Size", "+ and -"),
    ("Help", "? or F1"),
    ("Quit", "q"),
]


LOOK_HELP = [
    ("Move the eye", "the keys that move you, or a click"),
    ("Five times as far", "the same with shift"),
    ("Steps of 1, 5 or 25", "a  or space goes from one to the next"),
    ("Hold a key", "to go on, faster and faster"),
    ("Back to yourself", "Home, or 0"),
    ("Next creature or thing", "Tab, and Shift+Tab for the one before"),
    ("Study what you look at", "s  if it is near enough; takes a turn"),
    ("Stop looking", "x  ;  or Esc"),
    ("Size", "+ and -"),
    ("Help", "? or F1"),
    ("Quit", "q"),
]
SHEET_HELP = [
    ("Choose", "up and down, or j and k"),
    ("Drop one, drop all", "d  and Shift+D"),
    ("Eat", "e"),
    ("Pack, character", "i  and  c"),
    ("Close", "Esc"),
]

SYSTEM = pg.KMOD_CTRL | pg.KMOD_ALT | pg.KMOD_META  # a shortcut meant for the system must not cost a turn


def play_command(key: int, text: str = "", mod: int = 0) -> tuple | None:
    """The command for a key while playing, or None. ("jump", by) goes to another world, for playtests."""
    if mod & SYSTEM:
        return None
    shift = mod & pg.KMOD_SHIFT
    if text in (">", "<") or (shift and key in (pg.K_PERIOD, pg.K_COMMA)):
        return "jump", 1 if text == ">" or (key == pg.K_PERIOD and text != "<") else -1
    if key == pg.K_TAB:
        return "jump", -1 if shift else 1
    if key == pg.K_n and shift:
        return ("new",)
    if key in DIRECTION_KEYS:
        return "go", DIRECTION_KEYS[key]
    if key in (pg.K_SPACE, pg.K_KP5) or text == ".":
        return ("wait",)
    if key == pg.K_r:
        return ("wake",)
    if key in (pg.K_RETURN, pg.K_KP_ENTER):
        return ("enter",)
    if key == pg.K_g:
        return ("again",) if shift else ("gather",)
    if key == pg.K_t:
        return ("take",)
    return _shared(key, text, mod)


def replay_command(key: int, text: str = "", mod: int = 0) -> tuple | None:
    """The command for a key while playing back: ("skip", entries), ("faster", steps) and so on."""
    if mod & SYSTEM:
        return None
    if key in (pg.K_LEFT, pg.K_RIGHT):
        size = 100 if mod & pg.KMOD_SHIFT else 1
        return "skip", size if key == pg.K_RIGHT else -size
    fixed = {
        pg.K_SPACE: ("toggle",), pg.K_f: ("full",),
        pg.K_UP: ("faster", 1), pg.K_DOWN: ("faster", -1),
        pg.K_PAGEUP: ("skip", -100), pg.K_PAGEDOWN: ("skip", 100),
        pg.K_HOME: ("start",), pg.K_END: ("end",),
    }
    return fixed.get(key) or _shared(key, text, mod)


def gather_command(key: int, text: str = "", mod: int = 0) -> tuple | None:
    """The answer to where to gather. None for any other key, which calls it off."""
    if mod & SYSTEM:
        return None
    if key in DIRECTION_KEYS:
        return "gather", DIRECTION_KEYS[key]
    if key in (pg.K_SPACE, pg.K_KP5) or text == ".":
        return "gather", "here"
    return ("again",) if key == pg.K_g else None


def sheet_command(key: int, text: str = "", mod: int = 0) -> tuple | None:
    """The command for a key while the pack, the character or the first question is on show."""
    if mod & SYSTEM:
        return None
    if key in _CHOOSING:
        return "choose", _CHOOSING[key]
    if key == pg.K_d:
        return "drop", bool(mod & pg.KMOD_SHIFT)
    if key == pg.K_e:
        return ("eat",)
    if key in (pg.K_RETURN, pg.K_KP_ENTER):
        return ("accept",)
    if key in (pg.K_i, pg.K_c):
        return "sheet", "pack" if key == pg.K_i else "character"
    if key == pg.K_F1 or text == "?":
        return ("help",)
    if key == pg.K_ESCAPE:
        return ("close",)
    if key == pg.K_q:
        return ("quit",)
    if text and text in "123456789":
        return "pick", int(text) - 1
    return None


_CHOOSING = {
    pg.K_UP: -1, pg.K_DOWN: 1, pg.K_k: -1, pg.K_j: 1, pg.K_KP8: -1, pg.K_KP2: 1, pg.K_PAGEUP: -10, pg.K_PAGEDOWN: 10,
}


def look_command(key: int, text: str = "", mod: int = 0) -> tuple | None:
    """The command for a key while looking around, playing or not. None of them takes a turn."""
    if mod & SYSTEM:
        return None
    shift = mod & pg.KMOD_SHIFT
    if key in (pg.K_HOME, pg.K_0):
        return ("home",)
    if key in (pg.K_a, pg.K_SPACE):
        return ("stride",)
    if key == pg.K_s:
        return ("study",)
    if key in DIRECTION_KEYS:
        return "eye", DIRECTION_KEYS[key], LEAP if shift else 1
    if key == pg.K_TAB:
        return "sight", -1 if shift else 1
    if key == pg.K_ESCAPE:
        return ("look",)
    return _shared(key, text, mod)


def _shared(key: int, text: str, mod: int) -> tuple | None:
    if key == pg.K_x or text == ";" or (key == pg.K_SEMICOLON and not mod & pg.KMOD_SHIFT):
        return ("look",)
    if key in (pg.K_i, pg.K_c):
        return "sheet", "pack" if key == pg.K_i else "character"
    if key == pg.K_F1 or text == "?" or (key == pg.K_SLASH and mod & pg.KMOD_SHIFT):
        return ("help",)
    if key == pg.K_q:
        return ("quit",)
    if key == pg.K_ESCAPE:
        return ("close",)
    if text and text in "+=":
        return "zoom", 1
    if text == "-":
        return "zoom", -1
    if text in ("[", "]"):
        return "scroll", 1 if text == "[" else -1
    return None


def intent(command: tuple, legal_actions: list[tuple]) -> tuple | None:
    """The action a command stands for, or None if it is not possible now.

    Going towards a creature attacks it. Which one applies is read from the legal actions.
    """
    match command:
        case ("go", name):
            wanted = [("move", name), ("attack", name)]
        case ("wake",):
            wanted = [("respawn",)]
        case _:
            wanted = [command]
    return next((action for action in wanted if action in legal_actions), None)


CLOSE = 14  # steps within which a creature matters for the next few turns


def danger(before: dict, after: dict) -> bool:
    """Whether a held key should stop repeating: something hurts, has come near, or is after the player.

    One sees much further than that, so a creature that only comes into view does not count.
    """
    if any(e["type"] == "harm" for e in after["events"]):
        return True  # healing in the same turn can hide it
    return after["hp"] < before["hp"] or bool(_concerns(after) - _concerns(before))


def _concerns(view: dict) -> set[tuple]:
    """Creatures that are near, and creatures that hunt the player: the same one may come to be both."""
    near = {("near", c["id"]) for c in view["creatures"] if distance(view, c) <= CLOSE}
    return near | {("hunts", c["id"]) for c in view["creatures"] if c["mood"] == "hunting"}


class Held:
    """The key being held. Repeats are asked for, never queued, so none are left over on release."""

    DELAY, INTERVAL = 0.28, 0.06  # seconds

    def __init__(self):
        self.key: int | None = None
        self.command: tuple | None = None
        self.repeats = 0  # so far
        self._next = 0.0

    def press(self, key: int, command: tuple, now: float) -> None:
        self.key, self.command, self.repeats, self._next = key, command, 0, now + self.DELAY

    def release(self, key: int | None = None) -> None:
        """Let go of this key, or of any."""
        if key is None or key == self.key:
            self.key = self.command = None

    def wait(self, now: float) -> float | None:
        """Seconds until the next repeat, or None if no key is held."""
        return None if self.key is None else max(0.0, self._next - now)

    def due(self, now: float) -> tuple | None:
        """The command to repeat now, if it is time."""
        if self.wait(now) != 0:
            return None
        self._next = now + self.INTERVAL
        self.repeats += 1
        return self.command
