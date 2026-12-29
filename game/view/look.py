"""Looking at a place from afar. It takes no turn, changes nothing, and needs no window.

Everything told here comes from the view it is given, so it cannot tell more than
the player knows, unless that view is the full state in a playback.
"""

from game.agent.view import describe_cell, offset
from game.core.observe import examine
from game.core.state import DIRECTIONS

LEAP = 5  # cells at a time with shift

# What Tab stops at after the creatures. Ground and rock are everywhere, and not worth a stop.
PLAIN = ("ground", "rough", "rock", "masonry", "shallow", "deep")


class Cursor:
    """The cell being looked at. It stays within `reach` cells of the player, the part of the map on show."""

    def __init__(self, view: dict):
        self.x, self.y = view["x"], view["y"]

    def move(self, view: dict, name: str, steps: int, reach: tuple[int, int]) -> None:
        dx, dy = DIRECTIONS[name]
        self.x, self.y = self.x + dx * steps, self.y + dy * steps
        self.keep(view, reach)

    def keep(self, view: dict, reach: tuple[int, int]) -> None:
        self.x = max(view["x"] - reach[0], min(view["x"] + reach[0], self.x))
        self.y = max(view["y"] - reach[1], min(view["y"] + reach[1], self.y))

    def jump(self, view: dict, by: int, reach: tuple[int, int]) -> None:
        """To the next thing worth looking at, or back."""
        stops = [(x, y) for x, y in sights(view)
                 if abs(x - view["x"]) <= reach[0] and abs(y - view["y"]) <= reach[1]]
        if not stops:
            return
        here = (self.x, self.y)
        place = stops.index(here) + by if here in stops else 0 if by > 0 else -1
        self.x, self.y = stops[place % len(stops)]


def sights(view: dict) -> list[tuple[int, int]]:
    """Places worth a look: creatures, then known portals, then the nearest of each thing that stands in sight."""
    found = [(c["x"], c["y"]) for c in view["creatures"]]  # the nearest first
    left, top = view["map"]["left"], view["map"]["top"]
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
