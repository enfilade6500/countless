"""Playing a recorded run back: where it is, how fast it goes, and whether it still matches.

Knows nothing of windows, and never reads the clock: the caller says how much time passed.
"""

import json
from collections.abc import Iterable
from pathlib import Path

from game.agent.view import describe_all
from game.core import Game, copy, observe
from game.core.observe import describe_creature, describe_item, describe_material
from game.core.replay import apply
from game.core.rules import CHUNK
from game.core.save import FORMAT

SPEEDS = (1, 2, 5, 10, 20, 50, 100, 300)  # log entries per second
WORK = 300  # entries played per frame at most, so a long jump does not freeze the window
SNAPSHOTS = 32  # copies of the game kept for going back; more would take too much memory
NEAR = 50  # how far before the target of a jump back one more copy is kept


class BadRecording(ValueError):
    """The file holds no run that can be played back."""


def read(path: Path) -> tuple[int, list, list]:
    """The seed, log and checkpoints in a save or a recording. A save has one checkpoint, its end."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:  # not JSON, or not even text
        raise BadRecording(f"{path} is not a recording") from error
    seed, log = (data.get("seed"), data.get("log")) if isinstance(data, dict) else (None, None)
    if type(seed) is not int or not isinstance(log, list):
        raise BadRecording(f"{path} is not a recording: it has no seed and log")
    if not all(entry is None or (isinstance(entry, list) and entry) for entry in log):
        raise BadRecording(f"{path} has a damaged log")
    if data.get("format", FORMAT) != FORMAT:
        raise BadRecording(f"{path} was saved by another version of the game, whose worlds were different")
    checks = data.get("checkpoints", [])
    if data.get("format") == FORMAT and "fingerprint" in data:
        checks = [[len(log), data["fingerprint"]]]
    try:
        checks = [(int(count), str(value)) for count, value in checks]
    except (TypeError, ValueError) as error:
        raise BadRecording(f"{path} has damaged checkpoints") from error
    return seed, log, checks


class Playback:
    """`position` counts the log entries played. It moves towards `goal` a little each frame."""

    def __init__(self, seed: int, log: list, checkpoints: Iterable[tuple[int, str]] = ()):
        self.log = log
        self.game = Game(seed)
        self.position = self.goal = 0
        self.playing = False
        self.speed = 5
        self.messages: list[tuple[int, int, str]] = []  # (position, turn, text)
        self.arrivals: list[tuple[int, dict]] = []  # (position, world), each time the player came to one
        self.expected = dict(checkpoints)
        self.matches: dict[int, bool] = {}  # checkpoints reached so far
        self.problem: str | None = None  # why the log cannot be played to its end
        self.end = len(log)
        self._owed = 0.0  # part of an entry, left over from the last tick
        self._spacing = 100
        self._snapshots = {0: copy(self.game)}
        self._near: tuple[int, Game] | None = None
        self._near_at = -1
        self._check()

    # ---- controls ------------------------------------------------------

    def toggle(self) -> None:
        """Play or pause. At the end, play again from the start."""
        if not self.playing and self.goal == self.end:
            self.jump(0)
        self.playing = not self.playing and self.end > 0
        self._owed = 0.0

    def faster(self, by: int = 1) -> None:
        place = SPEEDS.index(self.speed) + by
        self.speed = SPEEDS[max(0, min(len(SPEEDS) - 1, place))]

    def skip(self, count: int) -> None:
        """Pause, and move by this many entries, back if negative."""
        self.playing = False
        self.jump(self.goal + count)

    def jump(self, target: int) -> None:
        self.goal = target = max(0, min(self.end, target))
        self._owed = 0.0
        self._near_at = -1
        if target < self.position:
            kept = [*self._snapshots.items(), *([self._near] if self._near else [])]
            place, snapshot = max((item for item in kept if item[0] <= target), key=lambda item: item[0])
            self.game, self.position = copy(snapshot), place
            while self.messages and self.messages[-1][0] > place:
                self.messages.pop()
            while self.arrivals and self.arrivals[-1][0] > place:
                self.arrivals.pop()
            # People step back several times in a row; make the next one short.
            self._near_at = target - NEAR

    # ---- progress ------------------------------------------------------

    def tick(self, seconds: float) -> bool:
        """Let time pass. True if the position changed."""
        if self.playing and self.position == self.goal:
            self._owed += seconds * self.speed
            self.goal = min(self.end, self.position + int(self._owed))
            self._owed %= 1
        before = self.position
        for _ in range(WORK):
            if self.position >= self.goal:
                break
            self._play_entry()
        if self.position == self.end:
            self.playing = False
        return self.position != before

    def arrived(self) -> dict | None:
        """The world the player has just come to: shown while paused there, or for a second while playing."""
        if not self.arrivals:
            return None
        position, world = self.arrivals[-1]
        return world if self.position - position <= (self.speed if self.playing else 0) else None

    def _play_entry(self) -> None:
        before = self.game.world.number
        try:
            events = apply(self.game, self.log[self.position])
        except ValueError as error:  # includes IllegalAction
            self.problem = f"Cannot be played past entry {self.position}: {error}"
            self.goal = self.end = self.position
            return
        self.position += 1
        world = self.game.world.number
        if world != before:
            self.arrivals.append((self.position, {"number": world, "name": self.game.nature.name}))
        told = describe_all([event for event in events if event["seen"]])
        self.messages += [(self.position, self.game.turn, line) for line in told]
        self._check()
        if self.position == self._near_at:
            self._near = self.position, copy(self.game)
        if self.position % self._spacing == 0 and self.position not in self._snapshots:
            self._snapshots[self.position] = copy(self.game)
            if len(self._snapshots) > SNAPSHOTS:
                self._spacing *= 2
                self._snapshots = {p: g for p, g in self._snapshots.items() if p % self._spacing == 0}

    def _check(self) -> None:
        want = self.expected.get(self.position)
        if want is not None and self.position not in self.matches:
            self.matches[self.position] = self.game.fingerprint() == want

    def verdict(self) -> tuple[bool | None, str]:
        """Whether the run matches its recording so far (None if unknown), in words too."""
        wrong = [place for place, same in self.matches.items() if not same]
        if self.problem:
            return False, self.problem
        if wrong:
            good = max((p for p, same in self.matches.items() if same and p < min(wrong)), default=0)
            return False, f"DIFFERS from the recording between entries {good} and {min(wrong)}"
        if not self.expected:
            return None, "The file has no checkpoints to compare with"
        total, reached = len(self.expected), len(self.matches)
        checkpoints = "checkpoint" if total == 1 else "checkpoints"
        if reached == total:
            return True, f"Matches the recording ({total} {checkpoints})"
        if not reached:
            return None, f"No checkpoint reached yet, of {total}"
        return True, f"Matches so far ({reached} of {total} {checkpoints})"


def with_looks(game: Game, view: dict) -> dict:
    """The view with the form and colours of what lies about, which `observe` names only."""
    for pile in view["piles"]:
        pile["items"] = [describe_item(game, item["item"], item["count"]) for item in pile["items"]]
    return view


def full_view(game: Game, width: int, height: int, at: tuple[int, int] | None = None) -> dict:
    """Like `observe`, plus everything generated that the player does not know. For debugging only.

    `map["hidden"]` holds the letters of the cells that are blank in `map["tiles"]`.
    """
    view = observe(game, width, height, at)
    left, top = view["map"]["left"], view["map"]["top"]
    hidden, codes = [], set()
    for row, line in enumerate(view["map"]["tiles"]):
        cells = [" "] * width
        for column, letter in enumerate(line):
            code = game.tile(left + column, top + row) if letter == " " else None
            if code is not None:
                cells[column] = chr(65 + code)
                codes.add(code)
        hidden.append("".join(cells))
    view["map"]["hidden"] = hidden
    for code in sorted(codes):
        view["materials"].setdefault(chr(65 + code), describe_material(game, code))

    known = {c["id"] for c in view["creatures"]}
    for cy in range(top // CHUNK, (top + height - 1) // CHUNK + 1):
        for cx in range(left // CHUNK, (left + width - 1) // CHUNK + 1):
            chunk = game.chunks.get((cx, cy))
            for c in chunk.creatures_by_id() if chunk else ():
                if c.id not in known and left <= c.x < left + width and top <= c.y < top + height:
                    view["creatures"].append({**describe_creature(game, c), "hidden": True})
    view["creatures"].sort(key=lambda c: (max(abs(c["x"] - view["x"]), abs(c["y"] - view["y"])), c["id"]))
    return view
