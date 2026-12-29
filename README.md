# Countless

A turn-based 2D open-world roguelike in Python whose rules run with no window open, so a person, a script and an LLM can all drive the same game.

You start in a plain cave, standing on a portal. Beyond it are limitless generated worlds, each with its own laws, terrain, substances and creatures. Nothing is scaled to you, and nothing warns you. You see far, gather wood, stone and plants, and get better at what you do. Crafting and magic are still to come; see `docs/vision.md`.

## Play it

Needs Python 3.11 or later.

```
conda create -n countless -c conda-forge --override-channels python=3.13    # or any other environment
conda activate countless
pip install -e ".[dev]"
python -m game new --seed 7
python -m game play
```

Or one command at a time, which suits an LLM:

```
python -m game act "move n" "move e 5"    # stops early if something happens
python -m game act enter                   # step into the portal you stand on
python -m game view
```

To look at many worlds quickly, `python -m game next` and `python -m game prev` jump to the next and previous one.

## Play it in a window

```
pip install -e ".[view]"
python -m game.view                         # carry on with saves/run.json, or start a run
python -m game.view play --seed 7 --save saves/mine.json
python -m game.view replay saves/run.json   # watch a run again; also takes tests/replays/*.json
```

Move with the arrows, the numpad or `h j k l`, and diagonally with `y u b n`. Enter steps into a portal, and `>` and `<` jump to the next and previous world for playtesting. Point the mouse at anything, or press `x`, to look at it from afar; there `a` changes how far each step goes. `g` and a direction gathers, `i` shows your pack and `c` your stats and skills. Press `?` for all keys. The run is the same file the text commands use, so you can take over from an LLM, or watch it play while the window is open.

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
python -m game.testkit survey --seed 7 --worlds 24         # what many worlds are like, and how deadly (spoilers)
python -m game.testkit bench                               # turns per second
```

Each prints a short report. A failed game is saved, so that it can be looked at and shown again.

`CLAUDE.md` has the working rules and `docs/decisions.md` the reasons behind them.
