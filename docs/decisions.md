# Decisions

What was decided for the simulation core, and why. Phase 1 of the design proposal, December 2026.

## Changes to the design proposal

**Each chunk has its own randomness.** Terrain, edge gates and starting creatures come from the world seed and the chunk's position. Drawing them from the game's one generator would have made the map depend on the order of exploration.

**Debug commands are logged and replayed.** They change the state, so a replay without them would drift. High-level actions, when they come in phase 5, should play ordinary steps through `Game.step`. Then the log holds those steps, and old recordings survive a change to the high-level logic.

**Accepting new replay results is a separate, deliberate step.** Almost any rule change alters fingerprints. `python -m tests.replays accept --reason "..."` records again and keeps the reason in the file, where review can see it.

**Players see through `observe`.** It returns only what the player knows. The text view is drawn from that and is never given the game itself. One small leak is accepted: creature numbers are given out as chunks are generated, so they hint at how many creatures exist.

**Reachability is guaranteed when a chunk is generated.** Every floor cell in a chunk connects to its centre, and neighbouring chunks agree on one open gate in the edge they share. So the whole world is connected, and nothing needs checking each turn. A rule that lets anyone build or dig would have to revisit this.

**The benchmark came forward to phase 1.** See the figures below.

## Regions far from the player

The 3 x 3 chunks around the player are active. All others are frozen: their creatures do nothing and cost nothing.

When a chunk becomes active again it catches up in one go. Creatures heal exactly as much as they would have, forget the player, and wander inside their chunk for at most 64 steps. The cost does not depend on how long the player was away, and the randomness is the chunk's own, so the main sequence is not disturbed.

The consequence is that nothing happens between frozen chunks: no migration, no distant battles. If the game design needs those, add a coarse simulation for them, not full turns.

## Other choices

- **The generator is SplitMix64, written out in `rng.py`.** Its state is one number, against 625 for Python's `random`, so it is cheap to save and fingerprint. It also cannot change with a Python or numpy release.
- **The fingerprint is computed on request.** Each chunk's hash is cached and the total is their sum, so only changed chunks are hashed again. The log is not included. It is meant to catch mistakes, not deliberate forgery.
- **Creatures are stored in their chunk by cell**, so two can never share one.
- **An illegal action raises an error, takes no turn and is not logged.** Moving into a creature is refused, not turned into an attack, so nobody attacks by accident. The viewer may offer that shortcut for a keyboard.
- **`step(None)` runs the world without input.** The player stands still, and can still be attacked. It also works after the player's death.
- **Asking for several actions stops early** when a creature comes into view or notices the player, when the player is attacked while not fighting, or when something dies. This part of phase 5 came forward because the playtest showed plans walking on under attack.
- **Saves carry a format number and are checked against their fingerprint when loaded.** The log is outside that check. Old formats are refused; there is no migration yet.

## Placeholders

These exist so that there is something to run. The game design should replace them freely:

- the goblin, all combat numbers and healing rates (`rules.py`)
- eight-way movement, with diagonal steps between two walls allowed
- cave-like terrain with only wall and floor
- a world without edges

## Speed

Turns per second on one core of a shared cloud machine, CPython 3.13, from `python -m tests.benchmark`. Compare only figures from the same machine.

| Situation | Turns per second |
| --- | --- |
| Walking and fighting | 20,800 |
| The same, with a fingerprint every turn | 11,400 |
| The same, with the player's view every turn | 5,800 |
| Hunted by 20 creatures, always moving | 10,800 |
| Standing still, fingerprint every turn, 9 chunks explored | 19,900 |
| The same, 1,089 chunks explored | 16,400 |

The proposal guessed 10,000. A bot that asks for the full view each turn gets about half that, so the view is the first thing to speed up if bots need more.
