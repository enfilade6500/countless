"""Looking at a place from afar. It takes no turn, changes nothing, and needs no window.

Everything told here comes from the view it is given, so it cannot tell more than
the player knows, unless that view is the full state in a playback.
"""

from game.agent.view import describe_cell, offset
from game.core.observe import examine
from game.core.state import DIRECTIONS

LEAP = 5  # times as far with shift
STRIDES = (1, 5, 25)  # cells at a time, switched with a key
EDGE = 4  # cells kept in view beyond the eye, before the map follows it

# What Tab stops at after the creatures. Ground and rock are everywhere, and not worth a stop.
PLAIN = ("ground", "rough", "rock", "masonry", "shallow", "deep")


class Cursor:
    """The cell being looked at, which may be anywhere, and the cell in the middle of the map meanwhile."""

    def __init__(self, view: dict):
        self.x, self.y = self.middle = view["x"], view["y"]
        self.stride = STRIDES[0]

    def move(self, name: str, steps: int, repeats: int = 0) -> None:
        """`repeats` is how often a held key has moved it already."""
        dx, dy = DIRECTIONS[name]
        steps *= self.stride * pace(repeats)
        self.x, self.y = self.x + dx * steps, self.y + dy * steps

    def change_stride(self) -> None:
        self.stride = STRIDES[(STRIDES.index(self.stride) + 1) % len(STRIDES)]

    def home(self, view: dict) -> None:
        self.x, self.y = self.middle = view["x"], view["y"]

    def jump(self, view: dict, by: int) -> None:
        """To the next thing worth looking at, or back."""
        stops = sights(view)
        if not stops:
            return
        here = (self.x, self.y)
        place = stops.index(here) + by if here in stops else 0 if by > 0 else -1
        self.x, self.y = stops[place % len(stops)]

    def follow(self, reach: tuple[int, int]) -> tuple[int, int]:
        """The middle of the map, moved just enough to show the eye. `reach` is how far the map shows each way."""
        middle = []
        for eye, old, far in zip((self.x, self.y), self.middle, reach, strict=True):
            free = max(0, far - EDGE)
            middle.append(max(eye - free, min(eye + free, old)))
        self.middle = tuple(middle)
        return self.middle


def pace(repeats: int) -> int:
    """A held key moves the eye faster and faster."""
    return 1 if repeats < 8 else 2 if repeats < 20 else 4


def distance(view: dict, thing: dict) -> int:
    """Steps from the player."""
    return max(abs(thing["x"] - view["x"]), abs(thing["y"] - view["y"]))


def bearing(view: dict, x: int, y: int) -> str:
    """The direction from the player, as one of eight."""
    dx, dy = x - view["x"], y - view["y"]
    down = "" if 2 * abs(dy) < abs(dx) else "S" if dy > 0 else "N" if dy < 0 else ""
    across = "" if 2 * abs(dx) < abs(dy) else "E" if dx > 0 else "W" if dx < 0 else ""
    return down + across


def sights(view: dict) -> list[tuple[int, int]]:
    """Places worth a look, on the map of this view.

    Creatures come first, then what lies about, known portals, and the nearest of each thing that stands in sight.
    """
    left, top = view["map"]["left"], view["map"]["top"]
    wide, high = len(view["map"]["tiles"][0]), len(view["map"]["tiles"])
    found = [(c["x"], c["y"]) for c in view["creatures"]  # the nearest first
             if left <= c["x"] < left + wide and top <= c["y"] < top + high]
    found += [(pile["x"], pile["y"]) for pile in view["piles"]
              if left <= pile["x"] < left + wide and top <= pile["y"] < top + high]
    portals, things = [], {}
    for y, row in enumerate(view["map"]["tiles"], top):
        for x, letter in enumerate(row, left):
            if letter == " ":
                continue
            form = view["materials"][letter.upper()]["form"]
            if form in PLAIN:
                continue
            place = max(abs(x - view["x"]), abs(y - view["y"])), y, x
            if form == "portal":
                portals.append(place)
            elif letter.isupper():
                things[letter] = min(place, things.get(letter, place))
    found += [(x, y) for _, y, x in sorted(portals) + sorted(things.values())]
    return [place for place in dict.fromkeys(found) if place != (view["x"], view["y"])]


def describe(view: dict, x: int, y: int) -> dict:
    """Where a cell is, and what is known of it, in words."""
    found = examine(view, x, y)
    secret = _hidden(view, x, y)
    if secret:  # the full state of a playback
        found |= {"known": "in sight", "material": secret}
    text = describe_cell(found)
    if secret:
        text += " The player does not know this place."
    elif found["creature"] and found["creature"].get("hidden"):
        text += " The player cannot see this creature."
    dx, dy = x - view["x"], y - view["y"]
    steps = max(abs(dx), abs(dy))
    where = f"{steps} step{'s' if steps > 1 else ''} away: {offset(dx, dy)}" if steps else "Here"
    return {"x": x, "y": y, "where": where, "text": text}


def _hidden(view: dict, x: int, y: int) -> dict | None:
    hidden = view["map"].get("hidden")
    row, column = y - view["map"]["top"], x - view["map"]["left"]
    if not hidden or not (0 <= row < len(hidden) and 0 <= column < len(hidden[0])) or hidden[row][column] == " ":
        return None
    return view["materials"][hidden[row][column]]
