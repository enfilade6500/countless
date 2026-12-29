"""A run being played, and the file it lives in. Knows nothing of windows."""

import json
import os
import secrets
from collections.abc import Callable
from pathlib import Path
from time import monotonic

from game.agent.view import describe_all
from game.core import BadSave, Game, IllegalAction, load, observe, save
from game.core.replay import apply
from game.core.save import FORMAT

# A save rewrites the whole file, which costs more as the world grows. Spacing
# saves by this many times their own cost keeps them to a tenth of the time.
SPACING = 10
RETRY = 5  # seconds to wait after a save failed


def new_seed() -> int:
    """Short enough to read out and type again."""
    return secrets.randbelow(1_000_000)


def is_old(path: Path) -> bool:
    """Whether the file holds a run from an earlier version."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    found = data.get("format") if isinstance(data, dict) else None
    return type(found) is int and found < FORMAT and "seed" in data and "log" in data


def set_aside(path: Path) -> Path | None:
    """If the file holds a run from an earlier version, give it another name and return that.

    Any other file is left alone, a damaged one too, because it might still be mended.
    """
    if not is_old(path):
        return None
    found = json.loads(path.read_text(encoding="utf-8"))["format"]
    kept = _free_name(path, f"format{found}")
    os.replace(path, kept)
    return kept


class Session:
    """Steps the game, saves it soon after, and keeps the messages.

    The file may change while the window is open, because someone plays on from
    the command line. Then their turns are taken over, never written over.
    """

    def __init__(self, path: Path, clock: Callable[[], float] = monotonic):
        self._clock = clock
        self._next_save = 0.0
        self.path = path
        self._stamp = _stamp(path)
        self.unsaved = False
        self.problem: str | None = None  # why the last save failed
        self.messages: list[tuple[int, str]] = []  # (turn, text)
        self._at_work: tuple | None = None  # the place, while the last message is about a job there
        self._take(load(path))

    @classmethod
    def start(cls, seed: int, path: Path, clock: Callable[[], float] = monotonic) -> "Session":
        """A new run. It replaces what is in the file, so ask first."""
        save(Game(seed), path)
        return cls(path, clock)

    def _take(self, game: Game) -> None:
        self.game = game
        self.view = observe(game)
        self._tell(self.view)

    def _tell(self, view: dict) -> None:
        """Add what happened to the messages. Going on with one job stays one line, which counts up."""
        at_work = next((e["at"] for e in view["events"] if e["type"] == "work"), None)
        if at_work and at_work == self._at_work and self.messages:
            self.messages.pop()
        self._at_work = at_work
        lines = describe_all(view["events"])
        self.messages += [(view["turn"], line) for line in lines]
        if len(lines) > 1:
            self._at_work = None  # something else was told after it

    def step(self, action: tuple) -> bool:
        """Play one turn. False if it was not played, because the file had moved on."""
        return self._change(self.game.step, action)

    def attempt(self, action: tuple) -> str | None:
        """Play a turn that may be refused. Returns why it was, or None."""
        try:
            self.step(action)
        except IllegalAction as error:
            return str(error)
        return None

    def begin(self, background: str) -> bool:
        """Say who the player was, before the first turn."""
        return self._change(self.game.begin, background)

    def note(self, text: str) -> None:
        """A message that is not part of the run, told once however often its cause comes back."""
        said = self.game.turn, text
        if said not in self.messages[-1:]:
            self.messages.append(said)
            self._at_work = None

    def debug(self, *command) -> bool:
        """The same for a debug command, which is logged like a turn. For playtests."""
        return self._change(self.game.debug, *command)

    def _change(self, change: Callable, *args) -> bool:
        if self.sync():
            return False  # the key was meant for a world that is no longer there
        change(*args)
        self.view = observe(self.game)
        self._tell(self.view)
        self.unsaved = True
        return True

    # ---- the file ------------------------------------------------------

    def save_wait(self) -> float | None:
        """Seconds until a save is due, or None if everything is saved."""
        return max(0.0, self._next_save - self._clock()) if self.unsaved else None

    def save_if_due(self) -> None:
        if self.save_wait() == 0:
            started = self._clock()
            try:
                self.save()
                self._next_save = self._clock() + SPACING * (self._clock() - started)
            except OSError as error:
                self.problem = f"Cannot save: {error}"
                self._next_save = self._clock() + RETRY

    def save(self) -> None:
        """Write any turns not yet in the file."""
        if self.unsaved:
            self.sync()
            save(self.game, self.path)
            self._stamp = _stamp(self.path)
            self.unsaved = False
            self.problem = None

    def sync(self) -> bool:
        """Take over a run that another program wrote to the file. True if the game changed."""
        found = _stamp(self.path)
        if found is None or found == self._stamp:
            return False
        if not self.unsaved:
            try:
                theirs = load(self.path)
            except (BadSave, OSError):
                pass
            else:
                self._stamp = found
                self._follow(theirs)
                return True
        # Both sides played on, or the file is no longer a run: leave it alone and move.
        self.path = _free_name(self.path, "mine")
        self._stamp = None
        self.unsaved = True
        moved = f"The file was changed elsewhere. This run is now {self.path.name}."
        self.note(moved)
        return False

    def _follow(self, theirs: Game) -> None:
        """Switch to their game. If it carries on from ours, tell what happened in between."""
        ours = self.game
        played = len(ours.log)
        if theirs.seed == ours.seed and len(theirs.log) > played and theirs.log[:played] == ours.log:
            for entry in theirs.log[played:-1]:  # _take tells the last one
                try:
                    apply(ours, entry)
                except ValueError:  # the log of an edited save need not be playable
                    break
                self._tell(observe(ours, 1, 1))
        else:
            self.messages.clear()
        self._take(theirs)

    def restart(self, seed: int) -> None:
        """Begin a new run in the same file. The old run is kept beside it, under another name."""
        if self.sync():
            return  # someone else has begun one already
        self.unsaved |= not self.path.exists()
        self.save()
        kept = _free_name(self.path, f"seed{self.game.seed}-turn{self.game.turn}")
        os.replace(self.path, kept)
        game = Game(seed)
        save(game, self.path)
        self._stamp = _stamp(self.path)
        self.messages = [(0, f"The last run is kept as {kept.name}.")]
        self._take(game)


def _stamp(path: Path) -> tuple | None:
    """Changes whenever the file is written: each save is a new file swapped into place."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def _free_name(path: Path, label: str) -> Path:
    name = path.with_name(f"{path.stem}-{label}{path.suffix}")
    number = 2
    while name.exists():
        name = path.with_name(f"{path.stem}-{label}-{number}{path.suffix}")
        number += 1
    return name
