"""Simple policies that play from the player's view alone.

A bot is made from a seed and called with the result of `observe`, once a turn.
It never sees the game itself, so it knows no more than a person would. The
same seed and the same views always give the same actions.

The regression replays in tests/ are recorded with RandomBot and WalkerBot, so
a change to either of them needs new recordings.
"""

from game.core.rng import Rng, derive
from game.core.state import DIRECTIONS, PLAYER_ID


class RandomBot:
    """Any legal action. It picks a verb first, so that a verb with many choices does not crowd out the rest."""

    MOVES = 3  # how many times likelier it is to walk than to do any other one thing

    def __init__(self, seed: int):
        self.rng = Rng(derive(seed, "random bot"))

    def __call__(self, view: dict) -> tuple | None:
        actions = view["legal_actions"]
        if not actions:
            return None
        verbs = list(dict.fromkeys(action[0] for action in actions))
        verb = _any(self.rng, verbs + ["move"] * (self.MOVES - 1) * ("move" in verbs))
        return _any(self.rng, [action for action in actions if action[0] == verb])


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


def _any(rng: Rng, options: list):
    return options[rng.below(len(options))]


class IdleBot:
    """Does nothing. The world advances around it."""

    def __init__(self, seed: int):
        pass

    def __call__(self, view: dict) -> None:
        return None


class _Place:
    """What an explorer has learned about one world."""

    def __init__(self):
        self.cells: dict[tuple[int, int], str] = {}  # the letter of its material
        self.grounds: dict[str, dict] = {}  # letter -> its description, as `observe` gives it
        self.portals: set[tuple[int, int]] = set()  # those it has seen
        self.used: set[tuple[int, int]] = set()  # and those it has gone through
        self.gate: tuple[int, int] | None = None  # where it arrived, which only leads back
        self.turns = 0  # spent here
        self.deaths = 0
        self.rested = 0  # turns of rest, and
        self.healed = 0  # what they brought

    def walks(self, cell: tuple[int, int]) -> bool:
        letter = self.cells.get(cell)
        return letter is not None and self.grounds[letter]["walk"]

    def harms(self, cell: tuple[int, int]) -> bool:
        """Whether it is known to. Most ground is a surprise."""
        letter = self.cells.get(cell)
        return letter is not None and (self.grounds[letter]["effect"] or "").startswith("harms")

    def mends(self, cell: tuple[int, int]) -> bool:
        return self.grounds[self.cells[cell]]["effect"] == "mends"


class ExplorerBot:
    """Plays sensibly: explores, fights when it expects to win, flees when it does not, then rests.

    It leaves alone what leaves it alone, unless that stands in its way. How
    dangerous a kind is, it learns from the wounds. Ground that hurt once is
    crossed only when there is no other way. A hunter that never comes nearer, such
    as one with roots, is given a wide berth instead of being run from. After a while it takes a portal.
    One sees far, so it minds only the hunters that are near. Now and then it stops to study or gather something.
    """

    NEAR = 14  # steps within which a hunter matters
    CURIOUS = 40  # one turn in this many, when nothing is the matter, it studies or gathers what is beside it

    ROAMS = True
    BLOW = 2.6  # what one of its attacks deals on average
    HARM = 1.7  # what a creature it does not know yet is expected to deal in a turn
    DOUBT = 3  # how many turns of experience that expectation is worth
    MARGIN = 1.5  # it wants to come out of a fight with some health left
    TIRED, RESTED = 0.5, 0.9  # rests below the first share of its health until it has the second
    PATIENCE = 5  # turns it waits for a hunter in sight to come to it
    ROOTED = 6  # turns after which a hunter that has not moved is taken to be unable to
    STROLL = 20  # turns it wanders before looking again for something new, which is slow
    STAY = 150  # turns in a world before it looks for a portal
    GO_BACK = 400  # turns before it settles for the one it came by
    GIVE_UP = 2  # deaths in a world after which it leaves by the gate where it wakes
    NO_HEALING = 25  # turns of rest without effect that show there is no healing here

    def __init__(self, seed: int):
        self.rng = Rng(derive(seed, "explorer bot"))
        # Which way it tries first differs from bot to bot, so they do not all take the same walk.
        self.steps = list(DIRECTIONS.values())
        for i in range(len(self.steps) - 1, 0, -1):
            j = self.rng.below(i + 1)
            self.steps[i], self.steps[j] = self.steps[j], self.steps[i]
        self.places: dict[int, _Place] = {}
        self.place = _Place()
        self.number: int | None = None  # the world it was in last turn
        self.wounds: dict[str, list[int]] = {}  # kind -> damage dealt, turns in which it attacked
        self.fast: set[str] = set()  # kinds that no one can outrun
        self.shoots: set[str] = set()  # kinds that attack from afar
        self.reaches: dict[str, int] = {}  # kind -> the furthest it has struck from
        self.stood: dict[int, tuple[tuple[int, int], int]] = {}  # creature -> its cell, turns seen on it
        self.path: list[tuple[int, int]] = []  # cells still to walk, the next one last
        self.turn = 0
        self.hp = 0
        self.resting = False  # whether it rested last turn
        self.recovering = False
        self.waited = 0
        self.strolling = 0
        self.job: tuple | None = None  # what it is gathering, until that is done

    def __call__(self, view: dict) -> tuple | None:
        self._learn(view)
        if not view["alive"]:
            self.path, self.recovering, self.waited = [], False, 0
            self.place.deaths += 1
            return view["legal_actions"][0] if view["legal_actions"] else None
        action = self._decide(view)
        self.resting = action == ("wait",) and not any(c["mood"] == "hunting" for c in view["creatures"])
        if action == ("enter",):
            self.place.used.add((view["x"], view["y"]))
        self.turn, self.hp = view["turn"], view["hp"]
        return action

    def _decide(self, view: dict) -> tuple:
        if self.ROAMS and self.place.deaths >= self.GIVE_UP and ("enter",) in view["legal_actions"]:
            return ("enter",)
        health = view["hp"] / view["max_hp"]
        if health >= self.RESTED:
            self.recovering = False
        foes = [c for c in view["creatures"]
                if c["mood"] == "hunting" and _steps(view, c) <= self.NEAR and not self._harmless_there(view, c)]
        if foes:
            self.job = None
            action = self._meet(view, foes)
            if action:
                return action
        else:
            self.waited = 0
            if health < self.TIRED:
                self.recovering = True
            if self.recovering:
                action = self._rest(view)
                if action:
                    return action
        if not self.path and self.place.harms((view["x"], view["y"])):
            action = self._step_off(view)
            if action:
                return action
        return self._work(view) or self._leave(view) or self._explore(view)

    # ---- doing things ----------------------------------------------------

    def _work(self, view: dict) -> tuple | None:
        """Finish what it is gathering, or now and then begin with something beside it."""
        if self.job and self.job in view["legal_actions"] and view["character"]["work"]:
            return self.job
        self.job = None
        if self.rng.below(self.CURIOUS):
            return None
        options = [a for a in view["legal_actions"] if a[0] in ("gather", "study")]
        if not options:
            return None
        verb = _any(self.rng, sorted({a[0] for a in options}))
        action = _any(self.rng, [a for a in options if a[0] == verb])
        if verb == "gather":
            self.job, self.path = action, []
        return action

    # ---- learning --------------------------------------------------------

    def _learn(self, view: dict) -> None:
        number = view["world"]["number"]
        if number != self.number:
            arrived = any(e["type"] == "travel" for e in view["events"])
            self.number, self.path, self.resting = number, [], False
            new = number not in self.places
            self.place = self.places.setdefault(number, _Place())
            if arrived and new:
                self.place.gate = view["x"], view["y"]
        elif self.resting:
            self.place.rested += 1
            self.place.healed += max(0, view["hp"] - self.hp)
        elapsed = max(1, view["turn"] - self.turn)
        self.place.turns += elapsed
        for name, ground in view["materials"].items():
            known = self.place.grounds.get(name)
            if known and known["effect"] != ground["effect"]:
                self.path = []  # the way may lead over ground that has just turned out to hurt
            self.place.grounds[name] = ground

        where = {c["id"]: (c["x"], c["y"]) for c in view["creatures"]}
        for number, cell in where.items():
            before, turns = self.stood.get(number, (cell, 0))
            self.stood[number] = cell, turns + 1 if before == cell else 0

        blows, strides = {}, {}
        for event in view["events"]:
            if event["type"] == "attack" and event["target"] == PLAYER_ID:
                blows[event["kind"]] = blows.get(event["kind"], 0) + event["damage"]
                if event["far"]:
                    self.shoots.add(event["kind"])
                if event["id"] in where:
                    (x, y), at = where[event["id"]], event["at"]
                    away = max(abs(x - at[0]), abs(y - at[1]))
                    self.reaches[event["kind"]] = max(away, self.reaches.get(event["kind"], 1))
            elif event["type"] == "move" and event["id"] != PLAYER_ID:
                strides[event["id"]] = strides.get(event["id"], 0) + 1
                if strides[event["id"]] > elapsed:
                    self.fast.add(event["kind"])
        for kind, damage in blows.items():
            known = self.wounds.setdefault(kind, [0, 0])
            known[0] += damage
            known[1] += 1

    def _remember(self, view: dict) -> None:
        place, left = self.place, view["map"]["left"]
        portal = next((letter for letter, ground in place.grounds.items() if ground["form"] == "portal"), None)
        for y, row in enumerate(view["map"]["tiles"], view["map"]["top"]):
            if not row.isspace():
                row = row.upper()
                place.cells.update([((x, y), letter) for x, letter in enumerate(row, left) if letter != " "])
                if portal and portal in row:
                    place.portals |= {(x, y) for x, letter in enumerate(row, left) if letter == portal}

    # ---- creatures -------------------------------------------------------

    def _harmless_there(self, view: dict, creature: dict) -> bool:
        """Whether it seems unable to come, and the player is out of its reach."""
        rooted = self.stood[creature["id"]][1] >= self.ROOTED
        return rooted and _steps(view, creature) > self.reaches.get(creature["kind"], 1)

    def _cost(self, foes: list[dict]) -> float:
        """The health it expects to lose if it fights these to the end, the quickest to kill first."""
        turns = total = 0.0
        for duration, harm in sorted((c["hp"] / self.BLOW, self._harm(c["kind"])) for c in foes):
            turns += duration
            total += turns * harm
        return total

    def _harm(self, kind: str) -> float:
        """Health lost per turn to one of them: from experience, or else a guess."""
        damage, turns = self.wounds.get(kind, (0, 0))
        return (damage + self.HARM * self.DOUBT) / (turns + self.DOUBT)

    def _meet(self, view: dict, foes: list[dict]) -> tuple | None:
        """What to do with hunters in sight. None means carry on exploring."""
        if view["hp"] <= self.MARGIN * self._cost(foes):
            self.recovering = True  # and keep away until healthy, rather than turn back at once
        beside = [c for c in foes if _steps(view, c) == 1]
        if self.recovering and not any(c["kind"] in self.fast for c in beside):
            step = self._step_away(view, foes)
            if step:
                return step
        if beside:
            weakest = min(beside, key=lambda c: (c["hp"], c["id"]))
            return ("attack", _direction(view, (weakest["x"], weakest["y"])))
        shooters = {(c["x"], c["y"]) for c in foes if c["kind"] in self.shoots}
        if shooters:  # waiting for them only costs health
            self._remember(view)
            path = self._path(view, lambda cell, _: cell in shooters)
            if len(path) > 1 and ("move", _direction(view, path[-1])) in view["legal_actions"]:
                return ("move", _direction(view, path[-1]))
        # Letting it come means striking first. But it may be unable to.
        self.waited += 1
        return ("wait",) if self.waited <= self.PATIENCE else None

    def _step_away(self, view: dict, foes: list[dict]) -> tuple | None:
        """The step that leaves most distance and most room, or None if every one stays in reach."""
        self._remember(view)
        best, best_score = None, None
        for action in view["legal_actions"]:
            if action[0] not in ("wait", "move"):
                continue
            dx, dy = DIRECTIONS[action[1]] if action[0] == "move" else (0, 0)
            x, y = view["x"] + dx, view["y"] + dy
            distances = sorted(max(abs(c["x"] - x), abs(c["y"] - y)) for c in foes)
            room = sum(self.place.walks((x + i, y + j)) for i, j in DIRECTIONS.values())
            score = (not self.place.harms((x, y)), min(distances[0], 3), room, distances)
            if distances[0] > 1 and (best is None or score > best_score):
                best, best_score = action, score
        return best

    def _rest(self, view: dict) -> tuple | None:
        """Wait to heal, on ground that mends if there is some. None where rest does nothing."""
        self._remember(view)
        place, here = self.place, (view["x"], view["y"])
        if place.mends(here):
            return ("wait",)
        balms = {letter for letter, ground in place.grounds.items() if ground["effect"] == "mends"}
        path = self._path(view, lambda _, letter: letter in balms, limit=20) if balms else []
        if path:
            return self._follow(view, path)
        if place.rested >= self.NO_HEALING and not place.healed:
            return None
        return self._step_off(view) or ("wait",)

    def _step_off(self, view: dict) -> tuple | None:
        """Leave ground that hurts."""
        if not self.place.harms((view["x"], view["y"])):
            return None
        self._remember(view)
        place = self.place
        return self._follow(view, self._path(view, lambda cell, _: place.walks(cell) and not place.harms(cell)))

    # ---- the way ---------------------------------------------------------

    def _leave(self, view: dict) -> tuple | None:
        """Once it has seen enough of a world, go to a portal it knows and take it."""
        place, here = self.place, (view["x"], view["y"])
        if not self.ROAMS or place.turns < self.STAY or self.strolling:
            return None

        spent = place.used | ({place.gate} if place.turns < self.GO_BACK else set())
        if ("enter",) in view["legal_actions"] and here not in spent:
            return ("enter",)
        fresh = place.portals - spent
        if self.path and self.path[0] in fresh:
            return self._follow(view, self.path)
        if not fresh or place.turns % 10 and self.path:
            return None  # the search is slow, so only now and then
        path = self._path(view, lambda cell, _: cell in fresh)
        if not path:
            return None
        self.path = path
        return self._follow(view, path)

    def _explore(self, view: dict) -> tuple:
        """Walk to the nearest known ground that has unknown ground beside it."""
        for _ in range(0 if self.strolling else 2):  # a second try, in case something now stands in the way
            if self.path:
                action = self._follow(view, self.path)
                if action:
                    return action
            self._remember(view)
            self.path = self._path(view, lambda cell, letter: letter is None)[1:]
            if not self.path:
                self.strolling = self.STROLL
                break
            if view["hp"] < self.RESTED * view["max_hp"] and any(map(self.place.harms, self.path)):
                self.path = []
                self.recovering = True  # it will hurt, so gather strength first
                action = self._rest(view)
                if action:
                    return action
                self.path = self._path(view, lambda cell, letter: letter is None)[1:]
        # Nothing left to find, or something is in the way.
        self.strolling = max(0, self.strolling - 1)
        blocking = [c for c in view["creatures"] if _steps(view, c) == 1]
        if blocking and view["hp"] > self.MARGIN * self._cost(blocking[:1]):
            return ("attack", _direction(view, (blocking[0]["x"], blocking[0]["y"])))
        moves = [a for a in view["legal_actions"] if a[0] == "move"]
        here = view["x"], view["y"]
        moves = [a for a in moves if not self.place.harms(_moved(here, a[1]))] or moves
        return moves[self.rng.below(len(moves))] if moves else ("wait",)

    def _follow(self, view: dict, path: list[tuple[int, int]]) -> tuple | None:
        """The next step of the path, or None if it cannot be taken."""
        name = _direction(view, path[-1]) if path else None
        if name and ("move", name) in view["legal_actions"]:
            path.pop()
            return ("move", name)
        return None

    def _path(self, view: dict, wanted, limit: int | None = None) -> list[tuple[int, int]]:
        """The way to the nearest cell for which wanted(cell, letter) holds, the first step last.

        The letter of an unknown cell is None. Without harm if that is possible.
        `limit` is how many steps to look. Creatures in sight are walked around.
        """
        place = self.place
        taken = {(c["x"], c["y"]) for c in view["creatures"] if not wanted((c["x"], c["y"]), "")}
        start = view["x"], view["y"]
        near = set()  # what the rooted can strike
        for c in view["creatures"]:
            if c["mood"] == "hunting" and self._harmless_there(view, c):
                span = range(-self.reaches.get(c["kind"], 1), self.reaches.get(c["kind"], 1) + 1)
                near |= {(c["x"] + dx, c["y"] + dy) for dx in span for dy in span}
        danger = near or any(g["effect"] and g["effect"].startswith("harms") for g in place.grounds.values())
        for risky in (False, True):
            path = _breadth_first(place, start, self.steps, wanted, taken if risky else taken | near, risky, limit)
            if path or not danger:
                return path
        return []


class ResidentBot(ExplorerBot):
    """An explorer that never takes a portal, to judge one world by."""

    ROAMS = False


class ForagerBot(ExplorerBot):
    """Lives off the land: gathers and studies whatever is new to it, eats what heals, and moves on.

    It tries each thing that may be food once, when it is healthy. It runs from hunters sooner than the
    explorer does, and drops the heaviest things when its pack fills up.
    """

    CURIOUS = 1  # it always looks for something to do
    MARGIN = 2.5
    ENOUGH = 3  # of each thing in a world that it gathers, more if it heals
    SUPPLY = 12  # of each food that it carries
    HUNGRY = 0.7  # eats what heals below this share of its health
    FAR = 25  # steps it goes to gather something

    def __init__(self, seed: int):
        super().__init__(seed)
        self.healing: dict[str, int] = {}  # item -> what eating it brought at most, below 0 for harm
        self.gathered: dict[tuple[int, str], int] = {}  # by world and name

    def _learn(self, view: dict) -> None:
        super()._learn(view)
        for event in view["events"]:
            if event["type"] == "eat":
                brought = event["healing"] - event["damage"]
                self.healing[event["item"]] = max(brought, self.healing.get(event["item"], brought))
            elif event["type"] == "gather":
                thing = view["world"]["number"], event["name"]
                self.gathered[thing] = self.gathered.get(thing, 0) + 1

    def _decide(self, view: dict) -> tuple:
        meal = self._eat(view)
        beside = any(c["mood"] == "hunting" and _steps(view, c) == 1 for c in view["creatures"])
        return meal if meal and not beside else super()._decide(view)

    def _heals(self, item: dict) -> bool:
        """Whether it knows it to, from having eaten it or from what it can tell."""
        tried = self.healing.get(item["item"])
        return item["edible"] and not (tried or 0) < 0 and (
            bool(tried) or item["effect"] == "mends" or "good to eat" in item["facts"]
        )

    def _eat(self, view: dict) -> tuple | None:
        health = view["hp"] / view["max_hp"]
        for item in view["pack"]:
            if self._heals(item) and health < self.HUNGRY:
                return ("eat", item["item"])
        for item in view["pack"]:  # one bite of everything not known to harm, but not when a bad one could kill
            harms = (item["effect"] or "").startswith("harms")
            if item["edible"] and not harms and item["item"] not in self.healing and health >= self.HUNGRY:
                return ("eat", item["item"])
        return None

    def _wants(self, view: dict, ground: dict) -> bool:
        """Whether to gather that: of each kind some, and of food a supply."""
        if not ground["craft"] or ground["form"] in ("ground", "rough"):
            return False
        held = next((i for i in view["pack"] if i["name"] == ground["name"]), None)
        if held and self._heals(held) and held["count"] < self.SUPPLY:
            return True
        return self.gathered.get((view["world"]["number"], ground["name"]), 0) < self.ENOUGH

    def _work(self, view: dict) -> tuple | None:
        if self.job and self.job in view["legal_actions"] and view["character"]["work"]:
            return self.job
        self.job = None
        for action in view["legal_actions"]:
            if action[0] == "study":
                return action
        return self._lighten(view) or self._gather(view)

    def _lighten(self, view: dict) -> tuple | None:
        """Drop the heaviest things while the pack is nearly full."""
        if view["character"]["load"] * 4 <= view["character"]["capacity"] * 3:
            return None
        spare = [i for i in view["pack"] if not self._heals(i)]
        if not spare:
            return None
        most = max(spare, key=lambda i: (i["weight"], i["item"]))
        return ("drop", most["item"], most["count"])

    def _gather(self, view: dict) -> tuple | None:
        place = self.place
        letters = {letter for letter, ground in place.grounds.items() if self._wants(view, ground)}
        if self.strolling or not letters:
            return None
        here = view["x"], view["y"]
        if not (self.path and place.cells.get(self.path[0]) in letters):
            self._remember(view)
            if place.cells.get(here) in letters:
                self.path = []
                return ("gather", "here")
            self.path = self._path(view, lambda _, letter: letter in letters, limit=self.FAR)
        if len(self.path) == 1:  # right beside it
            action = ("gather", _direction(view, self.path[0]))
            self.path = []
            if action in view["legal_actions"]:
                self.job = action
                return action
        if self.path:
            step = self._follow(view, self.path)
            if step:
                return step
            self.path = []
        return None


def _breadth_first(place: _Place, start, steps, wanted, taken, risky, limit) -> list[tuple[int, int]]:
    """The quickest way: a step onto ground known to be slow counts twice."""
    cells = place.cells
    # What a step costs by letter, 0 if it cannot be. Asking `place` about every cell would be slow.
    costs = {
        letter: 0 if not ground["walk"] or not risky and (ground["effect"] or "").startswith("harms")
        else 2 if "slows" in (ground["effect"] or "") else 1
        for letter, ground in place.grounds.items()
    }
    came_from = {start: start}
    # Cells by how far they are: at this distance, one further, and two further.
    now, soon, later, distance = [start], [], [], 0
    while (now or soon or later) and (not limit or distance < limit):
        for here in now:
            x, y = here
            for dx, dy in steps:
                there = (x + dx, y + dy)
                if there in came_from:
                    continue
                letter = cells.get(there)
                if wanted(there, letter):
                    path = [there]
                    while here != start:
                        path.append(here)
                        here = came_from[here]
                    return path
                if letter is not None and costs[letter] and there not in taken:
                    came_from[there] = here
                    (soon if costs[letter] == 1 else later).append(there)
        now, soon, later, distance = soon, later, [], distance + 1
    return []


def _steps(view: dict, creature: dict) -> int:
    return max(abs(creature["x"] - view["x"]), abs(creature["y"] - view["y"]))


def _direction(view: dict, cell: tuple[int, int]) -> str | None:
    """The direction of a neighbouring cell, or None if it is not one."""
    return _NAMES.get((cell[0] - view["x"], cell[1] - view["y"]))


def _moved(cell: tuple[int, int], name: str) -> tuple[int, int]:
    dx, dy = DIRECTIONS[name]
    return cell[0] + dx, cell[1] + dy


_NAMES = {step: name for name, step in DIRECTIONS.items()}

BOTS = {
    "random": RandomBot, "walker": WalkerBot, "explorer": ExplorerBot, "resident": ResidentBot,
    "forager": ForagerBot, "idle": IdleBot,
}
