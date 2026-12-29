"""Turns per second. Run with: python -m game.testkit bench

Each figure is the median of several runs, on one CPU core.
"""

import platform
from statistics import median
from time import perf_counter

from game.core import Game, observe
from game.core.generate import generate

from .batch import run_batch
from .bots import WalkerBot

TURNS = 3000
ROUNDS = 5
OTHER_WORLDS = range(1, 11)


def recorded_log(seed: int, world: int = 0, turns: int = TURNS) -> list:
    """Actions worth timing: a walk that fights, with health topped up so it seldom ends."""
    game, bot = Game(seed), WalkerBot(seed)
    if world:
        game.debug("world", world)
    while game.turn < turns:
        if 0 < game.player.hp < 8:
            game.debug("hp", game.player.max_hp)
        game.step(bot(observe(game)))
    return game.log


def play(seed: int, log: list, fingerprint_every: int = 0, look: bool = False) -> float:
    game = Game(seed)
    start = perf_counter()
    for i, entry in enumerate(log, 1):
        if entry is not None and entry[0] == "debug":
            game.debug(*entry[1:])
        else:
            game.step(entry)
        if fingerprint_every and i % fingerprint_every == 0:
            game.fingerprint()
        if look:
            observe(game)
    return game.turn / (perf_counter() - start)


def generated(worlds) -> float:
    """Chunks made per second. Crossing into a new chunk makes three of them."""
    start, count = perf_counter(), 0
    for world in worlds:
        for cx in range(-3, 4):
            for cy in range(-3, 4):
                generate(9, cx, cy, world)
                count += 1
    return count / (perf_counter() - start)


def chased(count: int) -> float:
    """The worst case for path-finding: a crowd that hunts a player who keeps moving."""
    game = Game(3)
    placed = 0
    for y in range(8, 25):
        for x in range(8, 25):
            if placed < count and game.is_free(x, y) and max(abs(x - 16), abs(y - 16)) > 2:
                game.debug("spawn", "goblin", x, y)
                placed += 1
    turns = 500
    start = perf_counter()
    for i in range(turns):
        game.player.hp = game.player.max_hp  # a benchmark-only shortcut; tests never do this
        moves = [a for a in game.legal_actions() if a[0] == "move"]
        game.step(moves[i % len(moves)] if moves else ("wait",))
    return turns / (perf_counter() - start)


def after_exploring(chunks: int) -> tuple[int, float]:
    """Speed with that much world already generated. It should not fall as the world grows."""
    game = Game(9)
    side = 0
    while len(game.chunks) < chunks:
        side += 1
        for row in range(0, side * 3, 3):
            game.debug("teleport", side * 96 + 16, row * 32 + 16)
    start = perf_counter()
    for _ in range(1000):
        game.step(None)
        game.fingerprint()
    return len(game.chunks), 1000 / (perf_counter() - start)


def batch(bot: str, checking: bool = True) -> float:
    """A whole game as the batch runner plays it: the bot, its view, the turn and the checker."""
    results = run_batch(bot, games=4, turns=1000, checking=checking)
    return sum(r.turns for r in results) / sum(r.seconds for r in results)


def main() -> None:
    print(f"{platform.python_implementation()} {platform.python_version()}, {platform.machine()}")
    log = recorded_log(9)
    other_logs = [recorded_log(9, world, TURNS // 5) for world in OTHER_WORLDS]
    rows = [
        ("walking and fighting", lambda: play(9, log)),
        ("  with a fingerprint every 100 turns", lambda: play(9, log, 100)),
        ("  with a fingerprint every turn", lambda: play(9, log, 1)),
        ("  with the player's view every turn", lambda: play(9, log, look=True)),
        ("hunted by 20 creatures, always moving", lambda: chased(20)),
        ("walking and fighting, 10 other worlds", lambda: median(play(9, one) for one in other_logs)),
        ("  the slowest of them", lambda: min(play(9, one) for one in other_logs)),
        ("batch: random bot, checked every turn", lambda: batch("random")),
        ("batch: explorer bot, checked every turn", lambda: batch("explorer")),
        ("batch: explorer bot, not checked", lambda: batch("explorer", checking=False)),
    ]
    for label, run in rows:
        print(f"{label:<42}{median(run() for _ in range(ROUNDS)):>9,.0f} turns/s")
    for target in (9, 100, 1000):
        runs = [after_exploring(target) for _ in range(ROUNDS)]
        label = f"standing still, {runs[0][0]:,} chunks explored *"
        print(f"{label:<42}{median(speed for _, speed in runs):>9,.0f} turns/s")
    for label, worlds in (("generating, home", [0]), ("generating, 10 other worlds", OTHER_WORLDS)):
        print(f"{label:<42}{median(generated(worlds) for _ in range(ROUNDS)):>9,.0f} chunks/s")
    print("* with a fingerprint every turn")

