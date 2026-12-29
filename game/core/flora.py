"""Plants. Each world grows its own, suited to its climate.

A plant is a material like any other. Those that look like plants of Earth act
like them: trunks block the way, thorns scratch, tall grass hides. Herbs and
fungi may do something stranger, and nothing says so before one has touched them.
"""

from dataclasses import replace

from .kinds import FORMS, Colour, Material, article, pick, some, vary
from .rng import Rng

_GREENS: tuple[tuple[str, Colour], ...] = (
    ("dark green", (52, 88, 48)), ("green", (74, 116, 54)), ("bright green", (104, 146, 62)),
    ("grey-green", (106, 124, 94)), ("olive", (112, 116, 58)), ("blue-green", (62, 108, 94)),
)
_DRY = (("dusty green", (124, 130, 88)), ("yellow-green", (146, 146, 74)), ("silver-grey", (150, 156, 140)),
        ("straw-coloured", (172, 152, 92)))
_AUTUMN = (("russet", (152, 82, 44)), ("golden", (190, 146, 58)), ("copper", (164, 100, 62)), ("deep red",
           (134, 52, 46)))
_ODD = (("violet", (116, 82, 138)), ("white", (206, 206, 198)), ("midnight blue", (62, 76, 124)),
        ("rose", (180, 112, 122)), ("black", (56, 52, 60)))
_FUNGAL = (("pale", (196, 184, 164)), ("rust-red", (156, 80, 58)), ("ochre", (182, 142, 78)), ("bone-white",
           (214, 208, 194)),
           ("faintly glowing", (120, 168, 158)), ("bruise-blue", (92, 100, 138)))
_BARKS = (("grey", (124, 118, 110)), ("black", (56, 50, 48)), ("reddish", (128, 84, 62)), ("peeling white",
          (204, 198, 186)),
          ("deeply furrowed brown", (96, 74, 56)), ("smooth silver", (158, 158, 154)))
_PETALS = (("white", (226, 224, 214)), ("yellow", (218, 188, 82)), ("blue", (98, 122, 190)), ("crimson", (172, 54, 60)),
           ("purple", (142, 96, 166)), ("orange", (212, 134, 66)), ("pale pink", (214, 164, 172)))

# No colours among them, because the colour is rolled apart and would give them the lie.
_FIRST = ("river", "dusk", "iron", "wind", "moon", "frost", "thunder", "salt", "ember", "crook", "night", "honey",
          "ghost",
          "mist", "raven", "stone", "sun", "bitter", "king's", "widow's", "witch", "star", "fen", "hollow", "elder")
_LAST = {
    "broadleaf": ("oak", "birch", "alder", "willow", "beech", "elm", "maple", "ash", "chestnut", "hornbeam"),
    "conifer": ("pine", "fir", "larch", "spruce", "cedar", "yew"),
    "palm": ("palm", "sago", "plantain"),
    "dead tree": ("snag",),
    "cactus": ("cactus", "candle", "barrel"),
    "giant fungus": ("cap", "column", "parasol"),
    "shrub": ("broom", "juniper", "hazel", "sage", "heather", "laurel", "myrtle"),
    "thorns": ("bramble", "briar", "thorn", "gorse"),
    "fern": ("fern", "bracken", "frond"),
    "tall grass": ("reed", "sedge", "cane", "rush", "grass"),
    "flower": ("bell", "lily", "wort", "lace", "poppy", "bane"),
    "fungus": ("cap", "puffball", "bracket", "morel"),
}

FORMS_OF_PLANTS = frozenset(_LAST)

_CANOPY = {
    "frozen": ("conifer", "dead tree"), "cold": ("conifer", "conifer", "broadleaf"),
    "cool": ("broadleaf", "broadleaf", "conifer"), "warm": ("broadleaf", "broadleaf", "conifer"),
    "hot": ("palm", "broadleaf", "cactus"), "volcanic": ("dead tree", "conifer"), "underground": ("giant fungus",),
}
_LEAVES = {
    "broadleaf": ("broad", "narrow", "heart-shaped", "hand-shaped", "small, trembling"),
    "conifer": ("short", "long, drooping", "stiff"), "palm": ("fan-shaped", "feathery"),
}


def grow(rng: Rng, climate: str) -> dict[str, list[Material]]:
    """A world's plants by the part they play: trees, shrubs, herbs and grass. At most eight in all."""
    names = some(rng, _FIRST, 8)
    leaves = _GREENS
    if climate in ("hot", "volcanic"):
        leaves = _GREENS[2:5] + _DRY
    if climate in ("cold", "cool") and rng.below(4) == 0:
        leaves = _AUTUMN + _GREENS[:2]
    if rng.below(8) == 0:  # now and then a world where leaves are not green at all
        leaves = _ODD

    def plant(form: str) -> Material:
        return _plant(rng, form, names.pop(), leaves)

    canopy = _CANOPY[climate]
    # The first is there always, so that a jungle never has to do with cacti.
    forms = [canopy[0]] + [pick(rng, canopy) for _ in range(rng.below(4) and rng.between(1, 2))]
    lush = climate in ("cool", "warm", "hot")
    herbs = ["fungus", "fern"] if climate == "underground" else ["flower"]
    if lush or climate == "cold":
        herbs.append(pick(rng, ("fern", "fungus", "flower") if lush else ("fern", "fungus")))
    return {
        "trees": [plant(form) for form in forms],
        "shrubs": [] if climate == "underground" else
                  [plant("shrub")] + ([plant("thorns")] if rng.below(2) else []),
        "herbs": [plant(form) for form in herbs],
        "grass": [plant("tall grass")] if lush or climate == "cold" else [],
    }


def _plant(rng: Rng, form: str, first: str, leaves) -> Material:
    last = pick(rng, _LAST[form])
    joined = first.endswith("'s") or last in ("cactus", "candle", "barrel", "column", "parasol", "grass", "snag")
    name = f"{first} {last}" if joined else first + last
    leaf, colour = pick(rng, _FUNGAL if "fungus" in form else leaves)
    look, accent, traits = "", None, {}
    match form:
        case "broadleaf" | "conifer" | "palm":
            size = pick(rng, ("a tall tree", "a towering old tree", "a low, wide tree", "a slender tree",
                        "a gnarled tree"))
            bark, accent = pick(rng, _BARKS)
            what = "needles" if form == "conifer" else "fronds" if form == "palm" else "leaves"
            look = f"{size} with {bark} bark and {pick(rng, _LEAVES[form])} {leaf} {what}"
            traits = {"walk": False, "see": False}
        case "dead tree":
            bark, accent = pick(rng, _BARKS)
            colour = accent
            look = f"the bare trunk of a dead tree, its bark {bark}"
            traits = {"walk": False}
        case "cactus":
            look = f"a ribbed, {leaf} cactus, taller than a man"
            traits = {"walk": False}
        case "giant fungus":
            _, accent = pick(rng, _FUNGAL)
            look = f"{article(leaf)} fungus as big as a tree, with a {pick(rng, ('flat', 'drooping', 'domed'))} cap"
            traits = {"walk": False, "see": False}
        case "shrub":
            _, accent = pick(rng, _PETALS)
            look = f"a dense {leaf} shrub, waist high{pick(rng, ('', ', with small berries', ', smelling of resin'))}"
            traits = {"slow": True}
        case "thorns":
            look = f"a tangle of {leaf} stems with long thorns"
            traits = {"slow": True, "harm": 1, "element": "thorns"}
        case "fern":
            look = f"{pick(rng, ('knee-high', 'curling', 'broad'))} {leaf} ferns"
        case "tall grass":
            many = {"grass": "grass", "sedge": "sedge", "rush": "rushes"}.get(last, f"{last}s")
            look = f"{leaf} {many}, higher than one's head"
            traits = {"see": False}
        case "flower":
            petal, accent = pick(rng, _PETALS)
            look = f"{pick(rng, ('small', 'nodding', 'large, open'))} {petal} flowers on {leaf} stems"
        case "fungus":
            _, accent = pick(rng, _FUNGAL)
            look = f"{pick(rng, ('a ring', 'a cluster', 'a scatter'))} of {leaf} mushrooms"
    if form in ("fern", "flower", "fungus"):
        roll = rng.below(100)
        if roll < 9:
            traits = {"harm": 1, "element": pick(rng, ("spores", "acid", "shock"))}
        elif roll < 20:
            traits = {"mend": 1}
    # Slow, dense wood is hard and heavy. Herbs weigh next to nothing.
    hard = {"broadleaf": rng.between(3, 7), "conifer": rng.between(2, 4), "palm": 2, "dead tree": rng.between(3, 5),
            "cactus": 1, "giant fungus": 1}.get(form, 1)
    trunk = not traits.get("walk", True)
    burns = 0 if form == "cactus" else 3 if "fungus" in form else rng.between(4, 9)
    food = rng.between(0, 3) if form in ("shrub", "fungus", "cactus", "giant fungus") else rng.below(4) // 3
    made = Material(name, FORMS[form], vary(rng, colour), form=form, look=look, hard=hard,
                    heavy=12 + 2 * hard if trunk else 4 if form == "shrub" else 1, burns=burns, food=food)
    return replace(made, accent=accent and vary(rng, accent), **traits)


