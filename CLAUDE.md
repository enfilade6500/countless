# Countless

A turn-based 2D open-world roguelike in Python. The rules run with no window, so a person, a script and an LLM drive the same game. The decisions behind the code are in `docs/decisions.md`; read it before changing the core.

## Layout

```
game/core/    rules, world, generation, the turn step. Depends on nothing else here
game/agent/   text view and command line
game/view/    pygame-ce window (phase 2, not built)
game/testkit/ scenarios, checker, bots, reports (phase 3, not built)
tests/        tests, regression replays, benchmark
```

## Commands

```
pip install -e ".[dev]"
python -m pytest                     all tests, a few seconds
ruff check .
python -m tests.replays check        regression replays alone
python -m tests.benchmark            turns per second
python -m game new --seed 7          play; see python -m game --help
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
- Numbers that shape play live in `rules.py`.

## When a feature is finished

It works headless, has a test, and passes the regression replays. Run the benchmark after touching the turn step.

If a replay fails, first assume a bug. Only when the change was meant to alter play, run
`python -m tests.replays accept --reason "what changed and why"` and commit the new recordings with the change. Never accept just to make a test pass.

## Subagents

You may run up to 4 subagents at a time whenever it can help; don't hold back on cost. Ask before going above 4. Say briefly what each one is doing. Changes to the turn step do not split well; the viewer, the test kit and separate content modules do.
