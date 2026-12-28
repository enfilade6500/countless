"""Turns an observation into text. It never touches the game, so it cannot leak hidden state."""

from game.core.state import DIRECTIONS, PLAYER_ID


def render(seen: dict, events: list[dict] | None = None) -> str:
    """The whole view. `events` replaces the last turn's events, to cover several turns."""
    lines = [f"Turn {seen['turn']}   HP {seen['hp']}/{seen['max_hp']}   Position {seen['x']},{seen['y']}"]
    lines += _map(seen)
    lines.append("Nearby: " + (_nearby(seen) or "no creatures in sight"))
    told = describe_all(seen["events"] if events is None else events)
    if told:
        lines.append("What happened:")
        lines += [f"  {line}" for line in told]
    if seen["alive"]:
        lines.append("Actions: " + _actions(seen["legal_actions"]))
    else:
        lines.append("You are dead. The run is over.")
    return "\n".join(lines)


def _map(seen: dict) -> list[str]:
    left, top = seen["map"]["left"], seen["map"]["top"]
    rows = [list(row) for row in seen["map"]["rows"]]
    for c in seen["creatures"]:
        row, column = c["y"] - top, c["x"] - left
        if 0 <= row < len(rows) and 0 <= column < len(rows[0]):
            rows[row][column] = c["kind"][0]
    rows[seen["y"] - top][seen["x"] - left] = "@" if seen["alive"] else "%"
    side = "+" + "-" * len(rows[0]) + "+"
    return [side, *("|" + "".join(row) + "|" for row in rows), side,
            "@ you   # wall   . floor in sight   , floor remembered   blank unknown   north is up"]


def _nearby(seen: dict) -> str:
    parts = []
    for c in seen["creatures"]:
        mood = "hunting you" if c["alert"] else "unaware"
        where = offset(c["x"] - seen["x"], c["y"] - seen["y"])
        parts.append(f"{c['kind']} #{c['id']} HP {c['hp']}/{c['max_hp']}, {mood} ({where})")
    return "; ".join(parts)


def offset(dx: int, dy: int) -> str:
    """A position in words, such as "3 east, 1 south"."""
    parts = []
    if dx:
        parts.append(f"{abs(dx)} {'east' if dx > 0 else 'west'}")
    if dy:
        parts.append(f"{abs(dy)} {'south' if dy > 0 else 'north'}")
    return ", ".join(parts) or "here"


def _actions(actions: list[tuple]) -> str:
    groups: dict[str, list[str]] = {}
    for verb, *rest in actions:
        groups.setdefault(verb, []).extend(rest)
    return "; ".join(f"{verb} {'|'.join(rest)}" if rest else verb for verb, rest in groups.items())


def describe_all(events: list[dict]) -> list[str]:
    return [line for line in map(describe, events) if line]


def describe(event: dict) -> str | None:
    """One event as a sentence, or None for those the map already shows."""
    who = "You" if event.get("id") == PLAYER_ID else f"The {event.get('kind')} #{event.get('id')}"
    match event["type"]:
        case "attack":
            if event["target"] == PLAYER_ID:
                victim = "you"
            else:
                victim = f"the {event['target_kind']} #{event['target']}"
            you = event["id"] == PLAYER_ID
            if event["damage"]:
                return f"{who} {'hit' if you else 'hits'} {victim} for {event['damage']}."
            return f"{who} {'miss' if you else 'misses'} {victim}."
        case "death":
            if event["id"] == PLAYER_ID:
                return f"You die, killed by a {event['killer']}."
            return f"{who} dies."
        case "notice":
            return f"{who} notices you."
        case "debug":
            return "Debug: " + " ".join(map(str, event["command"]))
    return None


def parse_action(text: str) -> tuple:
    """"move n" to ("move", "n"). Full direction names work too."""
    words = text.lower().split()
    if len(words) == 2:
        words[1] = _LONG_NAMES.get(words[1].replace("-", ""), words[1])
    return tuple(words)


_LONG_NAMES = dict(zip(
    ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"),
    DIRECTIONS,
    strict=True,
))
