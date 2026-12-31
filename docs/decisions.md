# Decisions

What was decided, and why. December 2026. Where the game is going is in `vision.md`.

## Changes to the design proposal

**Each chunk has its own randomness.** Terrain, edge gates and starting creatures come from the world seed and the chunk's position. Drawing them from the game's one generator would have made the map depend on the order of exploration.

**Debug commands are logged and replayed.** They change the state, so a replay without them would drift. High-level actions, when they come in phase 5, should play ordinary steps through `Game.step`. Then the log holds those steps, and old recordings survive a change to the high-level logic.

**Accepting new replay results is a separate, deliberate step.** Almost any rule change alters fingerprints. `python -m tests.replays accept --reason "..."` records again and keeps the reason in the file, where review can see it.

**Players see through `observe`.** It returns only what the player knows. The text view is drawn from that and is never given the game itself. One small leak is accepted: creature numbers are given out as chunks are generated, so they hint at how many creatures exist.

**Reachability is guaranteed when a chunk is generated.** Every cell one can walk on connects to its chunk's centre, and neighbouring chunks agree on one open gate in the edge they share. The way from each gate to the centre is free of harm. So the whole world is connected, and nothing needs checking each turn. A rule that lets anyone build or dig would have to revisit this. The debug command that draws tiles may cut the world in two, and that is allowed.

**The benchmark came forward to phase 1.** See the figures below.

## Regions far from the player

The 5 x 5 chunks around the player are active. All others are frozen: their creatures do nothing and cost nothing.

When a chunk becomes active again it catches up in one go. Creatures heal exactly as much as they would have, forget the player, and wander inside their chunk for at most 64 steps. The cost does not depend on how long the player was away, and the randomness is the chunk's own, so the main sequence is not disturbed.

The consequence is that nothing happens between frozen chunks: no migration, no distant battles. If the game design needs those, add a coarse simulation for them, not full turns.

## Worlds

**A world's nature is never stored.** `nature(seed, number)` in `worlds.py` works out its laws, materials, biomes and species, always the same for the same seed and number. A save holds only what happened there. So changing the lists or the order of rolls in `worlds.py` changes every world, also those in existing saves: raise the save format when you do.

**World 0 is Home**, the plain caves with goblins. It is a known place to start from, and the place to test rules without a world's laws in the way. Scenarios are drawn there.

**Any world has a number.** Portals lead to one picked from the seed and the portal's place, so a portal always leads to the same world. The gate, where one arrives, leads back to the portal last used to get there. Without such a history it leads onward. `("world", n)` is a debug command that jumps straight to a world, for playtesting; the text commands and the window use it for next and previous.

**A world freezes when the player leaves**, chunk by chunk, and catches up like any other frozen chunk.

**Properties carry the rules.** A material can block walking, block sight, be liquid, harm by an element, slow or mend. A species has a way of moving, elements it is immune to, senses, a temper, a reach, a speed and prey. Rules read these and never names. That is what lets a creature that cannot swim be escaped across water, or a hunter be led to its prey.

**Land comes from geography.** A world has a climate, two kinds of bedrock and a few kinds of country that occur in that climate (`lands.py`). Height decides what lies under water and what is bare rock. Rivers follow a line through a second field. Soils, plants and names follow from these. An earlier version drew substances at random, which felt like a toy.

**The land is fitted around the gate** within 40 cells, so that nobody arrives in a lake or inside a cliff.

**Ways that connect the land look like land.** Through deep water they are shoals, through rock uneven clefts. Cut-off pieces of 16 cells or more get a way of their own, smaller ones are closed, and islets under 8 cells are washed away.

**The player sees further than creatures notice.** Outdoors one sees some 50 cells, while a creature notices at 10 at most. So one can choose to go round.

**Every plant is made up, within its climate.** `flora.py` gives each world at most eight, each with a form, a name, colours and a description that agree with each other. Plants gather in groves and patches.

**Things that look natural behave naturally.** Thorns scratch, mud slows, lava burns, and one can tell by looking. Herbs, ferns and fungi may do something hidden. What it is, is told only once the player has stood there. That knowledge belongs to the world and is part of the state.

**Looking takes no turn.** `examine` answers from the player's own view, so it cannot tell anything new.

**A world has at most 26 materials**, because the view names them by letter.

**Difficulty is rolled, not fitted.** Each world leans mild or wild at random, each species strays from that, and nothing looks at the player or the world's number.

**Slow ground takes two turns.** The turn counter then goes up by two in one step, so turns and log entries do not match. Creatures that wade lose every other action.

**Creatures notice and forget once a turn**, whatever their speed.

**Fights between creatures** are told only if the player sees both. If only the victim is in sight, its killer is "something unseen".

**When the player wakes, the creatures have lost interest.** They forget, and those near the gate have gone elsewhere in their chunk. Without this, a pack at the gate killed one test player 203 times.

**The world's `sight` counts from the player's own cell**, so 40 shows 39 cells further. Outdoors it is 45 to 60, less in fog and caves, and it changes with perception.

**Creature numbers depend on the order of visiting.** Terrain and starting creatures do not.

## Characters and things

**All skills are lines in one table**, `SKILLS` in `character.py`. Each names the base stat it draws on and exercises. A skill's level is the square root of its practice, so the first levels come fast. The effort a base stat needs grows with its square and is counted across all its skills.

**Understanding is one number for each thing:** twice the level in its field, plus the square root of the experience with it, adjusted by wits. At 3 one can tell what a thing is like, at 9 what it does, at 11 the rest. Studying a thing to the end gives 5, so that alone never tells its effect: it takes some skill in the field as well. Having felt or tasted it tells at once.

**Granite is granite everywhere, a plant is not.** Experience with rocks and soils counts in every world. Plants and creatures belong to their world, even if two worlds happen to use the same name.

**Studying takes a turn and runs dry.** Watching a thing teaches only so much, so knowledge comes from meeting new things. Looking stays free and teaches nothing.

**An item is a piece of a material of some world**, written "world:code". It needs no record of its own: what it is like is worked out from there. How hard, heavy, keen or flammable it is will decide what crafting can do with it.

**A thing teaches its field only so much.** After 25 experience with it, it adds nothing more to the field, however it is met. Otherwise eating one weed over and over made a botanist.

**Food heals slowly**, a point every three turns, and more at once is no better. So herbs are for resting, not for fighting.

**One long job at a time.** Starting on another tree or rock loses the progress on the first. Picking a flower in passing does not.

**Gathering changes the land.** A felled tree or broken rock leaves the bare ground of its biome. This only ever opens ways, so the land stays connected.

**A load up to the capacity costs nothing**, up to twice that slows every step, and beyond that nothing fits.

**Who the player was is the first entry in the log**, so recordings need nothing else to be exact.

**One sees past thin cover.** Rock and walls block sight. A tree or tall grass blocks it only where at least 3 of the 8 cells around it are opaque too. So a meadow with scattered trees is open, and a wood hides what is in it. One who stands in a thicket is seen from further than they see.

**All that is seen is alive.** One sees up to 60 cells, so the 5 x 5 chunks around the player are active. Creatures still notice only from nearby.

## Other choices

- **The generator is SplitMix64, written out in `rng.py`.** Its state is one number, against 625 for Python's `random`, so it is cheap to save and fingerprint. It also cannot change with a Python or numpy release.
- **The fingerprint is computed on request.** Each chunk's hash is cached and the total is their sum, so only changed chunks are hashed again. The log is not included. It is meant to catch mistakes, not deliberate forgery.
- **Creatures are stored in their chunk by cell**, so two can never share one.
- **An illegal action raises an error, takes no turn and is not logged.** Moving into a creature is refused, not turned into an attack, so nobody attacks by accident. The viewer may offer that shortcut for a keyboard.
- **`step(None)` runs the world without input.** The player stands still, and can still be attacked. It also works after the player's death.
- **Asking for several actions stops early** when a creature comes into view or notices the player, when the player is attacked while not fighting, or when something dies. This part of phase 5 came forward because the playtest showed plans walking on under attack.
- **Saves carry a format number and are checked against their fingerprint when loaded.** The log is outside that check. Old formats are refused; there is no migration yet.

## Viewer

- **It cannot leak what it is not given.** The drawing code receives the player's view as plain data, never the game. Playback can also show the full state, in other colours and under a banner.
- **Moving into a creature attacks it.** A held key never starts an attack, and stops repeating when a creature comes into view or the player loses health.
- **Held keys are repeated by the viewer, not by the system's key events.** Repeats are never queued, so the player stops when the key is released.
- **The run is saved after every turn**, and again on leaving. A save rewrites the whole file, so when that becomes slow, saves are spaced out to a tenth of the time.
- **The file may change while the window is open.** Turns played elsewhere are taken over. If both sides played on, the window's run moves to a new name. After a death, the old run is also kept under a new name.
- **Playback goes back by replaying from a copy.** At most 32 copies are kept, at wider spacing for longer logs, and one more just before the last place jumped back to. Long jumps are spread over several frames.
- **Text and cells grow with the window**, and `+` and `-` change them further. There is no animation.
- **Clear comes before beautiful.** The map is a plain grid. A material, an item or a creature has one picture, made from its own properties alone: no variants, and nothing taken from its place or its neighbours. An earlier version blended the land into one painting; it was handsome and hard to read.
- **The kind of picture tells what a thing is.** Ground fills its cell with calm marks. Rock and walls are raised blocks. What grows stands on a dark square that is the same everywhere. What lies about has a frame, and a folded corner if there are other things beneath. Creatures are letters on a black square.
- **What is remembered is the same picture**, darker and greyer. A job in hand, wounds and moods are drawn over the picture.

## Placeholders

These exist so that there is something to run. The game design should replace them freely:

- the goblin, all combat numbers and healing rates (`rules.py`)
- the lists and odds in `lands.py`, `flora.py` and `fauna.py`: a draft to play with
- eight-way movement, with diagonal steps between two walls allowed
- a world without edges
- the look of the window

## Test kit

Phase 3. `game/testkit/` plays the game with nobody watching. It depends on the core alone.

**Scenarios are made with logged debug commands.** So a scenario saves, replays and opens like any other run. The commands `tiles`, `remove`, `reveal`, `forget` and `die` were added for this, and `spawn` can set health and alertness. A wall is refused where the player, alive or dead, or a creature stands. A row of tiles is drawn whole or not at all.

**Scenarios are drawn at home**, with goblins. Drawing them in other worlds is not possible yet.

**A scenario is sealed.** A wall is drawn around the map and generated creatures nearby are removed. A map of up to 32 x 32 fits in one chunk, so no other part of the world is generated while it runs. The largest is 63 x 63; there the ordinary world lies behind the wall, and creatures in chunks far from the player freeze as usual.

**The checker reads the active chunks every turn and the whole world every 100 turns.** The thorough check also compares every cached value with a game rebuilt from the state. A problem found that way may be up to 100 turns old, so the log is played again with a thorough check on every turn to find where it began. A chunk changed without being marked in `_dirty` is looked for every turn, because the next change would hide it.

**A failure is saved one turn before it happens.** That state is still sound, so the save opens in the text view and the viewer. The file adds a "failure" entry with the problem and the action that brings it about. The log is replayed when the file is written, and the report says so if the problem did not happen again.

**A batch gives the same results with any number of processes.** Each game depends only on its seed and its bot. A process that dies costs only the game it was playing. A game that never ends does stop the batch: there is no time limit per game.

**The world can run with the player away.** `step(None)` leaves the player standing there, where goblins find and kill it. The `world` command therefore first issues the `die` command. Creatures ignore a dead player, but the chunks around the body stay active, so this needed no new state. `--player` leaves the player alive.

**Tiles changed out of sight are known at once.** The game stores which cells the player has seen, not what they looked like. This matters only for debug commands now. A rule that changes terrain will need a memory of old tiles.

**The test suite guards speed by counting work, not time.** It counts the lines of Python that run in a turn, which is the same on any machine. It does not see time spent inside numpy or tcod; the benchmark does.

**Surveys judge worlds.** `survey` puts explorers in a run of worlds and prints two lines for each: what it is like, how many lived, and what killed the rest. It tells everything, so it is for the developer, not the player.

**Batches stop at the first death**, so that lifespans can be compared. `--waking` plays on. The explorer fights only what hunts it, avoids ground it has found harmful, takes a portal after 150 turns, and leaves by the gate after dying twice in a world. The `resident` bot is the same but never leaves, which suits judging one world.

### What the bots show

150 games each, up to 800 turns, starting in random worlds and playing on after death, December 2026. 74 random bots never died and 50 explorers, who go looking for trouble. Archers, drakes and wolves kill most.

Worlds 1 to 40 of seed 7, by the share of 6 explorers alive after 400 turns: all in 13 worlds, over two thirds in 4, over a third in 10, some in 6, none in 7. So difficulty is spread widely, as intended.

## Speed

Turns per second on one core of a shared cloud machine, CPython 3.13, from `python -m game.testkit bench`. Compare only figures from the same machine; two runs here differ by up to a third when the machine is busy.

| Situation | Turns per second |
| --- | --- |
| Walking and fighting, at home | 4,300 |
| The same, in 10 other worlds | 1,700 |
| The slowest of those | 1,600 |
| With a fingerprint every turn, at home | 3,000 |
| With the player's view every turn, at home | 3,400 |
| Hunted by 20 creatures, always moving | 5,400 |
| A batch game: random bot, checked every turn | 1,000 |
| A batch game: explorer bot, checked every turn | 900 |
| Standing still, fingerprint every turn, 25 chunks explored | 7,000 |
| The same, 1,132 chunks explored | 5,200 |

Long sight cost a good deal, because all that is seen is alive: 25 chunks act, not 9. If bots ever need more, let unaware creatures far from the player act every other turn; an estimate puts that at a third less work in crowded worlds.

Other worlds are slower because more creatures live there, one sees further, and land takes about a millisecond a chunk to make. The turn step has no single hot spot left.

The proposal guessed 10,000. The player's view used to be the slowest part, at 130 microseconds. It is now built on whole arrays in about 20, with identical output.
