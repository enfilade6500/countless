# Countless

A turn-based 2D open-world roguelike in Python. The rules run with no window, so a person, a script and an LLM drive the same game. Where the game is going is in `docs/vision.md`; follow its design rules. The decisions behind the code are in `docs/decisions.md`; read it before changing the core.

## Layout

```
game/core/    rules, world, generation, the turn step. Depends on nothing else here
game/agent/   text view and command line
game/view/    pygame-ce window: play with the keyboard, play recordings back
game/testkit/ scenarios, consistency checker, bots, batches, reports, benchmark
scenarios/    situations drawn as text, for the test kit
tests/        tests, regression replays; test_lands.py is about terrain, plants and names, test_doing.py about
              characters, knowledge and gathering
```

## Commands

```
pip install -e ".[dev]"
python -m pytest                     all tests, about a minute
ruff check .
python -m tests.replays check        regression replays alone
python -m game.testkit --help        play with nobody at the keyboard; see below
python -m game.testkit bench         turns per second
python -m game new --seed 7          play; see python -m game --help
python -m game character             stats and skills; pack shows what is carried
python -m game look 20 14            describe a place from afar
python -m game next                  jump to the next world, or prev, for playtesting
python -m game.view                  play the same run in a window
python -m game.view replay FILE      play back a save or a tests/replays file
```

## Rules for the core

- It never imports pygame, never draws and never prints. It never sleeps or reads the clock. A test holds a list of the imports it may use.
- Every random choice in a turn draws from `game.rng`. Anything that belongs to a place, such as terrain, uses its own generator from `derive(seed, ...)`, so exploring in another order cannot change it. Never use Python's `random`.
- State changes only through `Game.step` and `Game.debug`. Both write to the log, so every run can be replayed. A refused action changes nothing.
- Never let the order of a `set` affect play. Sort first.
- After changing a chunk or a creature, add the chunk's key to `_dirty`, or the fingerprint goes stale.
- New state must be added to the fingerprint and to `save.py`. Raise `FORMAT` when you do.
- Work done each turn must not grow with the explored world. Touch active chunks only.
- Path-finding is the easiest way to lose speed. Use the shared distance map, not a search per creature.
- Players of any kind, bots and LLMs included, decide from `observe(game)`, never from the full state.
- Skills, backgrounds and what understanding tells live in `character.py`; what can be done with things in `doing.py`. A new skill is one line in `SKILLS` and a call to `practise`.
- Numbers that shape play live in `rules.py`, and what worlds are made of in `lands.py`, `flora.py` and `fauna.py`. `worlds.py` puts them together.
- Rules act on properties of materials and species, never on their names or on a world's number.
- `nature` and `generate` are pure functions of seed, world and place. Use whole numbers there, so that every machine makes the same worlds. Changing them changes the worlds in existing saves, so raise `FORMAT`.
- Never scale anything to the player or to the world's number, and never let the player's view tell more than the player has found out.

## Rules for the viewer

- It holds no rules. Playing, it draws from `observe` alone and acts through `Game.step`. The only `Game.debug` it uses is the playtest jump between worlds.
- `session`, `playback`, `layout`, `look` and `pages` must not import pygame. Put decisions there or in `keys`, and test them without a window.
- A material or item has one picture, drawn from its own properties alone. No variants, and nothing that depends on place or neighbours. A test holds this. Clear comes before beautiful.
- Check a change to the look by painting to a file (`SDL_VIDEODRIVER=dummy`) at 640 x 480 and 1920 x 1080.

## When a feature is finished

It works headless, has a test, and passes the regression replays. Run the benchmark after touching the turn step. Then let the bots at it, with the checker on every turn:

```
python -m game.testkit run --bot random --games 200
python -m game.testkit run --bot explorer --games 100
python -m game.testkit run --bot random --games 200 --world random --waking
python -m game.testkit run --bot forager --games 100 --world random
python -m game.testkit growth        how fast skills and stats rise; after a change to character.py
python -m game.testkit survey --seed 7 --worlds 24      after a change to what worlds are made of
```

- **A failure** is saved one turn before it happens. `python -m game.testkit check --save FILE` shows it again, and says so once it is fixed. `python -m game view --save FILE` shows the scene.
- **New state needs a new check** in `game/testkit/checker.py`, and an entry in `BROKEN` in `tests/test_testkit.py` to prove that it works. A rule about worlds also needs one in `BROKEN_ELSEWHERE`.
- **To test one situation**, draw it: `build("#@.g#", hp=5)` from `game.testkit`, or a file like `scenarios/doorway.toml`. Do not edit the state of a game by hand, because such a run cannot be replayed.
- **If the work guard fails**, a turn now does more work. First look for a loop over the world or a search per creature.
- `RandomBot` and `WalkerBot` made the regression recordings, so leave them alone. Add new bots to `BOTS`.

If a replay fails, first assume a bug. Only when the change was meant to alter play, run
`python -m tests.replays accept --reason "what changed and why"` and commit the new recordings with the change. Never accept just to make a test pass.

## Subagents

You may run up to 4 subagents at a time whenever it can help; don't hold back on cost. Ask before going above 4. Say briefly what each one is doing. Changes to the turn step do not split well; the viewer, the test kit and separate content modules do.
