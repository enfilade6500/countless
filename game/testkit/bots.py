"""Simple policies that play from the player's view alone.

A bot is made from a seed and called with the result of `observe`, once a turn.
It never sees the game itself, so it knows no more than a person would. The
same seed and the same views always give the same actions.

The regression replays in tests/ are recorded with RandomBot and WalkerBot, so
a change to either of them needs new recordings.
"""

from game.core.rng import Rng, derive
from game.core.state import DIRECTIONS


class RandomBot:
    """Any legal action, with equal chance."""

    def __init__(self, seed: int):
        self.rng = Rng(derive(seed, "random bot"))

    def __call__(self, view: dict) -> tuple | None:
        actions = view["legal_actions"]
        return actions[self.rng.below(len(actions))] if actions else None


class WalkerBot:
    """Fights what is next to it, otherwise walks a long way in one direction, then turns.

    It covers ground and comes back, so chunks are generated, frozen and thawed.
    """

    def __init__(self, seed: int, stride: int = 90):
        self.rng = Rng(derive(seed, "walker bot"))
        self.stride = stride
        self.left = 0
        self.heading = (1, 0)
        self.legs = 0

    def __call__(self, view: dict) -> tuple | None:
        actions = view["legal_actions"]
        if not view["alive"]:
            return actions[0] if actions else None  # wake up again
        for action in actions:
            if action[0] == "attack":
                return action
        if self.left == 0:
            # East, south, west, north: a loop that returns to old ground.
            self.heading = ((1, 0), (0, 1), (-1, 0), (0, -1))[self.legs % 4]
            self.legs += 1
            self.left = self.stride
        self.left -= 1
        moves = [a for a in actions if a[0] == "move"]
        if not moves:
            return ("wait",)
        if self.rng.below(5) == 0:  # a little noise gets it round corners
            return moves[self.rng.below(len(moves))]
        hx, hy = self.heading
        return max(moves, key=lambda a: DIRECTIONS[a[1]][0] * hx + DIRECTIONS[a[1]][1] * hy)


class IdleBot:
    """Does nothing. The world advances around it."""

    def __init__(self, seed: int):
        pass

    def __call__(self, view: dict) -> None:
        return None


class ExplorerBot:
    """Plays sensibly: explores, fights when it expects to win, flees when it does not, then rests."""

    HEALTH_PER_FOE = 5  # what it expects one fight to cost, and so needs to start it
    TIRED, RESTED = 0.5, 0.9  # rests below the first share of its health until it has the second
    PATIENCE = 5  # turns it waits for a creature in sight to come to it
    STROLL = 20  # turns it wanders before looking again for something new, which is slow

    def __init__(self, seed: int):
        self.rng = Rng(derive(seed, "explorer bot"))
        self.known: dict[tuple[int, int], bool] = {}  # cell -> whether it is floor
        self.path: list[tuple[int, int]] = []  # cells still to walk, the next one last
        self.recovering = False
        self.waited = 0
        self.strolling = 0

    def __call__(self, view: dict) -> tuple | None:
        if not view["alive"]:
            return None
        health = view["hp"] / view["max_hp"]
        if health >= self.RESTED:
            self.recovering = False
        if view["creatures"]:
            action = self._meet(view, view["creatures"])
            if action:
                return action
        else:
            self.waited = 0
            if health < self.TIRED:
                self.recovering = True
            if self.recovering:
                return ("wait",)
        return self._explore(view)

    def _meet(self, view: dict, foes: list[dict]) -> tuple | None:
        """What to do with creatures in sight. None means carry on exploring."""
        if view["hp"] <= self.HEALTH_PER_FOE * len(foes):
            self.recovering = True  # and keep away until healthy, rather than turn back at once
        beside = [c for c in foes if _steps(view, c) == 1]
        if self.recovering:
            step = self._step_away(view, foes)
            if step:
                return step
        if beside:
            weakest = min(beside, key=lambda c: (c["hp"], c["id"]))
            return ("attack", _direction(view, (weakest["x"], weakest["y"])))
        # Letting it come means striking first. But it may be unable to.
        self.waited += 1
        return ("wait",) if self.waited <= self.PATIENCE else None

    def _step_away(self, view: dict, foes: list[dict]) -> tuple | None:
        """The step that leaves most distance and most room, or None if every one stays in reach."""
        self._remember(view)
        best, best_score = None, None
        for action in view["legal_actions"]:
            if action[0] == "attack":
                continue
            dx, dy = DIRECTIONS[action[1]] if action[0] == "move" else (0, 0)
            x, y = view["x"] + dx, view["y"] + dy
            distances = sorted(max(abs(c["x"] - x), abs(c["y"] - y)) for c in foes)
            room = sum(self.known.get((x + i, y + j), False) for i, j in DIRECTIONS.values())
            score = (min(distances[0], 3), room, distances)
            if distances[0] > 1 and (best is None or score > best_score):
                best, best_score = action, score
        return best

    def _explore(self, view: dict) -> tuple:
        """Walk to the nearest known floor that has unknown ground beside it."""
        for _ in range(0 if self.strolling else 2):  # a second try, in case something now stands in the way
            if self.path:
                name = _direction(view, self.path[-1])
                if name and ("move", name) in view["legal_actions"]:
                    self.path.pop()
                    return ("move", name)
            self._remember(view)
            self.path = self._path_to_unknown((view["x"], view["y"]))
            if not self.path:
                self.strolling = self.STROLL
                break
        # Nothing left to find, or something is in the way.
        self.strolling = max(0, self.strolling - 1)
        actions = [a for a in view["legal_actions"] if a[0] != "attack"]
        return actions[self.rng.below(len(actions))]

    def _remember(self, view: dict) -> None:
        known, left = self.known, view["map"]["left"]
        for y, row in enumerate(view["map"]["rows"], view["map"]["top"]):
            for x, glyph in enumerate(row, left):
                if glyph != " ":
                    known[x, y] = glyph != "#"

    def _path_to_unknown(self, start: tuple[int, int]) -> list[tuple[int, int]]:
        """Breadth first, so the nearest is found first. Empty if there is none."""
        known, steps = self.known, tuple(DIRECTIONS.values())
        came_from = {start: start}
        queue = [start]
        for here in queue:  # it grows while it is read
            for dx, dy in steps:
                there = (here[0] + dx, here[1] + dy)
                floor = known.get(there)
                if floor is None:
                    path = []
                    while here != start:
                        path.append(here)
                        here = came_from[here]
                    return path
                if floor and there not in came_from:
                    came_from[there] = here
                    queue.append(there)
        return []


def _steps(view: dict, creature: dict) -> int:
    return max(abs(creature["x"] - view["x"]), abs(creature["y"] - view["y"]))


def _direction(view: dict, cell: tuple[int, int]) -> str | None:
    """The direction of a neighbouring cell, or None if it is not one."""
    return _NAMES.get((cell[0] - view["x"], cell[1] - view["y"]))


_NAMES = {step: name for name, step in DIRECTIONS.items()}

BOTS = {"random": RandomBot, "walker": WalkerBot, "explorer": ExplorerBot, "idle": IdleBot}
