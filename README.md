# Countless

A turn-based 2D open-world roguelike in Python whose rules run with no window open, so a person, a script and an LLM can all drive the same game.

Phase 1 is done: a world without edges, a player, one kind of creature, save and load, exact replays, and a text view. The setting, goals and most of the content are still to be designed.

## Play it

Needs Python 3.11 or later.

```
pip install -e ".[dev]"
python -m game new --seed 7
python -m game play
```

Or one command at a time, which suits an LLM:

```
python -m game act "move n" "move e 5"    # stops early if something happens
python -m game view
```

## Use it from code

```python
from game.core import Game, observe, save, load

game = Game(seed=7)
events = game.step(("move", "n"))   # raises IllegalAction if that is not possible
view = observe(game)                # only what the player can know
game.step(None)                     # the world moves on by itself
game.debug("spawn", "goblin", 17, 16)
game.fingerprint()                  # same seed and same log, same value
```

## Test it

```
python -m pytest
python -m game.testkit run --bot explorer --games 100      # bots play whole games, checked every turn
python -m game.testkit scenario scenarios/doorway.toml     # a situation drawn as text
python -m game.testkit world --seed 7                      # the world left to itself
python -m game.testkit bench                               # turns per second
```

Each prints a short report. A failed game is saved, so that it can be looked at and shown again.

`CLAUDE.md` has the working rules and `docs/decisions.md` the reasons behind them.
