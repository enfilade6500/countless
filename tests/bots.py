"""Simple policies that play from the player's view alone. Used by tests, replays and the benchmark."""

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
        if not actions:
            return None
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


BOTS = {"random": RandomBot, "walker": WalkerBot}
