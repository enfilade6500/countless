"""Turns an observation into text. It never touches the game, so it cannot leak hidden state."""

from game.core.game import IllegalAction
from game.core.observe import examine
from game.core.state import DIRECTIONS, PLAYER_ID


def render(seen: dict, told: list[str] | None = None) -> str:
    """The whole view. `told` replaces the last turn's events, to cover several turns."""
    world = seen["world"]
    lines = [
        f"Turn {seen['turn']}   HP {seen['hp']}/{seen['max_hp']}   Position x={seen['x']} y={seen['y']}",
        f"World {world['number']}, {world['name']}: {seen['place']}",
    ]
    lines += _map(seen)
    lines.append("Nearby: " + (_nearby(seen) or "no creatures in sight"))
    looks = dict.fromkeys(c["look"] for c in seen["creatures"])  # each kind once, the nearest first
    lines += [f"  You see {look}." for look in list(looks)[:3]]
    if seen["alive"]:
        lines.append("Clear steps: " + _clear_steps(seen))
    if told is None:
        told = describe_all(seen["events"])
    if told:
        lines.append("What happened:")
        lines += [f"  {line}" for line in told]
    if seen["alive"]:
        lines.append("Actions: " + _actions(seen["legal_actions"]))
    else:
        lines.append("You are dead. Actions: respawn, to wake at this world's gate")
    return "\n".join(lines)


def _map(seen: dict) -> list[str]:
    """The map with its coordinates, without the unknown rows above and below, and a legend."""
    left, top = seen["map"]["left"], seen["map"]["top"]
    rows = [list(row) for row in seen["map"]["rows"]]
    you = "@" if seen["alive"] else "%"
    legend = {you: "you" if seen["alive"] else "your body"}
    legend |= _materials(seen)
    for c in seen["creatures"]:
        row, column = c["y"] - top, c["x"] - left
        if 0 <= row < len(rows) and 0 <= column < len(rows[0]):
            rows[row][column] = glyph = c["glyph"]
            legend[glyph] = c["kind"]
    rows[seen["y"] - top][seen["x"] - left] = you

    known = [i for i, row in enumerate(rows) if any(glyph != " " for glyph in row)]
    shown = range(known[0], known[-1] + 1)
    margin = max(len(str(top + i)) for i in shown) + 1
    lines = [_ruler(left, len(rows[0]), margin)]
    lines += [f"{top + i:>{margin}}|{''.join(rows[i])}|" for i in shown]
    drawn = {glyph for i in shown for glyph in rows[i]}
    key = "   ".join(f"{'blank' if g == ' ' else g} {name}" for g, name in legend.items() if g in drawn)
    lines += [key, "x grows east, y grows south"]
    return lines


def _materials(seen: dict) -> dict[str, str]:
    """What each glyph of the map stands for, and what it does if the player has found out."""
    legend = {".": "open ground in sight", ",": "the same, remembered", " ": "unknown"}
    names: dict[str, list[str]] = {}
    for m in seen["materials"].values():
        if m["glyph"] != ".":
            effect = {None: "", "": " (harmless)"}.get(m["effect"], f", which {m['effect']}")
            names.setdefault(m["glyph"], []).append(m["name"] + ("" if m["glyph"] == ">" else effect))
    return legend | {glyph: " or ".join(dict.fromkeys(words)) for glyph, words in names.items()}


def describe_cell(found: dict) -> str:
    """What `examine` found, in a few sentences."""
    if found["known"] == "unknown":
        return "You have not seen that place."
    m = found["material"]
    text = m["look"] if m["look"].startswith(m["name"]) or not m["look"] else f"{m['name']}: {m['look']}"
    lines = [_sentence(text or m["name"])]
    if not m["walk"]:
        lines.append("It is in the way." if not m["see"] else "It is in the way, but one can see past it.")
    elif not m["see"]:
        lines.append("One can walk into it, but not see through it.")
    if m["effect"]:
        lines.append(f"You know that it {m['effect']}.")
    if found["you"]:
        lines.insert(0, "You are standing here.")
    if found["creature"]:
        c = found["creature"]
        mood = {"hunting": "It is hunting you.", "fleeing": "It is afraid of you."}
        lines.insert(0, f"{_sentence(c['look'])} HP {c['hp']}/{c['max_hp']}. "
                        f"{mood.get(c['mood'], 'It has not noticed you.')}")
    if found["known"] == "remembered":
        lines.append("You remember this; it is out of sight now.")
    return " ".join(lines)


def _sentence(text: str) -> str:
    return text[0].upper() + text[1:].rstrip(".") + "."


def _ruler(left: int, width: int, margin: int) -> str:
    """The x coordinate of every tenth column. The last digit stands over its column."""
    line = [" "] * (margin + 1 + width)
    for column in range(width):
        x = left + column
        label = str(x)
        end = margin + 1 + column
        if x % 10 == 0 and end - len(label) + 1 >= 0:
            line[end - len(label) + 1 : end + 1] = label
    return "x".rjust(margin) + "".join(line)[margin:].rstrip()


def _clear_steps(seen: dict) -> str:
    """How far one can walk each way over known ground. "+" means the unknown lies beyond."""
    blocks = " " + "".join(m["glyph"] for m in seen["materials"].values() if not m["walk"])
    left, top, rows = seen["map"]["left"], seen["map"]["top"], seen["map"]["rows"]
    taken = {(c["x"], c["y"]) for c in seen["creatures"]}
    parts = []
    for name, (dx, dy) in DIRECTIONS.items():
        steps, x, y = 0, seen["x"] + dx, seen["y"] + dy
        while True:
            row, column = y - top, x - left
            inside = 0 <= row < len(rows) and 0 <= column < len(rows[0])
            glyph = rows[row][column] if inside else " "
            if glyph in blocks or (x, y) in taken:
                break
            steps, x, y = steps + 1, x + dx, y + dy
        parts.append(f"{name} {steps}{'+' if glyph == ' ' else ''}")
    return ", ".join(parts)


def _nearby(seen: dict) -> str:
    parts = []
    for c in seen["creatures"]:
        mood = {"hunting": "hunting you", "fleeing": "afraid of you"}.get(c["mood"], "unaware")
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
                afar = " from afar" if event.get("far") else ""
                return f"{who} {'hit' if you else 'hits'} {victim}{afar} for {event['damage']}."
            return f"{who} {'miss' if you else 'misses'} {victim}."
        case "death":
            if event["id"] == PLAYER_ID:
                return f"You die, killed by the {event['killer']}."
            by = event.get("killer", "you")
            by = by if by.startswith("something") else f"the {by}"  # what the player could not see
            return f"{who} dies." if by == "the you" else f"{who} is killed by {by}."
        case "notice":
            return f"{who} notices you" + (" and takes fright." if event.get("flees") else ".")
        case "harm":
            return f"The {event['material']} hurts you for {event['damage']} ({event['element']})."
        case "mend":
            return f"The {event['material']} mends you."
        case "travel":
            return f"You step through, into {event['name']}."
        case "respawn":
            return "You wake at the gate."
        case "debug":
            return "Debug: " + " ".join(map(str, event["command"]))
    return None


def parse_action(text: str) -> tuple[tuple, int]:
    """The action and how often to repeat it: "move north 3" gives ("move", "n"), 3."""
    match text.lower().split():
        case ["wait" | "enter" | "respawn" as verb]:
            return (verb,), 1
        case ["wait", count] if _is_count(count):
            return ("wait",), int(count)
        case ["move" | "attack" as verb, name] if _direction(name):
            return (verb, _direction(name)), 1
        case ["move" | "attack" as verb, name, count] if _direction(name) and _is_count(count):
            return (verb, _direction(name)), int(count)
    raise IllegalAction(
        f'unknown action "{text}"; use "wait", "move DIR", "attack DIR", "enter" on a portal, or '
        f'"respawn" when dead, each in quotes, '
        f'with a repeat count if you like ("move e 5"). DIR is one of {" ".join(DIRECTIONS)}'
    )


def look(seen: dict, words: list[str]) -> str:
    """Answer "look X Y" or "look DIRECTION STEPS" with a description of that cell."""
    try:
        if len(words) != 2:
            raise ValueError
        if name := _direction(words[0].lower()):
            dx, dy = DIRECTIONS[name]
            x, y = seen["x"] + dx * int(words[1]), seen["y"] + dy * int(words[1])
        else:
            x, y = int(words[0]), int(words[1])
    except ValueError:
        raise IllegalAction('to look at a place, give its position ("look 20 14") or a direction and '
                            'a number of steps ("look ne 5")') from None
    where = offset(x - seen["x"], y - seen["y"])
    return f"x={x} y={y} ({where}): {describe_cell(examine(seen, x, y))}"


def _is_count(word: str) -> bool:
    return word.isascii() and word.isdigit() and 0 < int(word) <= 1000


def _direction(name: str) -> str | None:
    name = name.replace("-", "")
    return name if name in DIRECTIONS else _LONG_NAMES.get(name)


_LONG_NAMES = dict(zip(
    ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"),
    DIRECTIONS,
    strict=True,
))
