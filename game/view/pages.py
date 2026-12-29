"""What the pack, the character and the first question say. Plain words, no pygame.

All of it comes from `observe`, or from what the core tells about backgrounds and skills.
"""

from game.core import BACKGROUNDS
from game.core.character import SKILLS, STATS

# What each base stat is good for, in a few words.
MEANING = {
    "strength": "carrying, hitting, felling and digging",
    "agility": "hitting, and not being hit",
    "endurance": "how much you can take",
    "perception": "how far you see and study",
    "wits": "understanding what you meet",
}
assert tuple(MEANING) == STATS

NOBODY = "none of these"
CHOICES = (*BACKGROUNDS, NOBODY)


def kg(tenths: int) -> str:
    return f"{tenths / 10:g} kg"


def load_words(character: dict) -> str:
    return f"{character['load'] / 10:g} of {kg(character['capacity'])}"


def slowed(character: dict) -> bool:
    return character["load"] > character["capacity"]


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:].rstrip(".") + "."


def about_item(item: dict, world: int) -> list[str]:
    """What the player knows of something in the pack."""
    lines = [sentence(item["look"] or item["name"])]
    lines.append(f"You know that it is {item['known']}." if item["known"].startswith("something") else
                 f"It is {item['known']}.")
    if item["facts"]:
        lines.append(f"What you can tell: {', '.join(item['facts'])}.")
    else:
        lines.append("You cannot tell yet what it is good for. Studying more of it would help.")
    if item["edible"]:
        lines.append({
            None: "It could be tried as food, but you do not know what it does.", "": "Eaten, it does no harm.",
        }.get(item["effect"], f"Eaten, it {item['effect']}."))
    if item["world"] != world:
        lines.append("It is from another world.")
    return lines


def who(character: dict) -> str:
    name = character["background"]
    return f"A {name}, who {BACKGROUNDS[name][0]}." if name else "You keep to yourself what you did before."


def stat_rows(character: dict) -> list[tuple[str, str, str]]:
    return [(name, str(character["stats"][name]), MEANING[name]) for name in STATS]


def skill_rows(character: dict) -> list[tuple[str, str, str]]:
    """The best first."""
    known = sorted(character["skills"].items(), key=lambda item: (-item[1], item[0]))
    return [(name, str(level), SKILLS[name][1]) for name, level in known]


def body_lines(view: dict) -> list[str]:
    c = view["character"]
    load = f"You carry {load_words(c)}" + (", which slows you down." if slowed(c) else " you can carry with ease.")
    return [
        f"Health {view['hp']} of {view['max_hp']}.", load,
        f"You see {view['sight'] - 1} steps far in this world, and can study what is within {c['study_reach']}.",
    ]


def about_background(name: str) -> list[str]:
    """What choosing it means."""
    if name == NOBODY:
        return ["You say nothing of what you did before.", "You bring no skills. All is still to be learned."]
    past, stats, skills = BACKGROUNDS[name]
    lines = [f"You {past}."]
    if skills:
        lines.append("You bring " + ", ".join(f"{skill} {level}" for skill, level in skills.items()) + ".")
    if stats:
        better = [f"{stat} {change:+d}" for stat, change in stats.items()]
        lines.append("Your body and mind: " + ", ".join(better) + ".")
    else:
        lines.append("Your body and mind: like most people's.")
    return lines
