"""Play a recorded log again."""

from collections.abc import Iterable, Iterator

from .game import Game


def apply(game: Game, entry) -> list[dict]:
    """Repeat one entry of a log: an action, None, or a debug command."""
    if entry is not None and entry[0] == "debug":
        return game.debug(*entry[1:])
    return game.step(entry)


def replay(seed: int, log: Iterable) -> Game:
    game = Game(seed)
    for entry in log:
        apply(game, entry)
    return game


def checkpoints(seed: int, log: Iterable, every: int = 100) -> Iterator[tuple[int, str]]:
    """(entries played, fingerprint) every so many entries, and at the end."""
    game = Game(seed)
    count = 0
    for count, entry in enumerate(log, 1):
        apply(game, entry)
        if count % every == 0:
            yield count, game.fingerprint()
    if count % every or count == 0:
        yield count, game.fingerprint()
