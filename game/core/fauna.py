"""Creatures. Each world has its own few species, some of which eat others."""

from dataclasses import dataclass, replace

from .kinds import ELEMENTS, Species, article, pick, some, vary
from .rng import Rng

# How a creature takes the player. `notices` is limited to its range.
TEMPERS = {
    "hunter": "attacks on sight",
    "guard": "attacks those who come close",
    "ambusher": "keeps still until something is near, then attacks",
    "calm": "minds its own business until it is hurt",
    "timid": "runs away, and bites if cornered",
}

_COATS = (
    ("ashen", (150, 146, 142)), ("grey", (138, 138, 136)), ("dun", (170, 146, 108)), ("black", (92, 88, 96)),
    ("pale", (206, 196, 180)), ("rust-red", (168, 92, 62)), ("mottled", (140, 124, 96)), ("striped", (178, 142, 88)),
    ("brown", (134, 98, 68)), ("moss-green", (112, 134, 84)), ("slate-blue", (108, 122, 146)), ("tawny",
    (188, 148, 92)),
    ("white", (222, 218, 210)), ("bronze", (158, 126, 74)), ("dark", (104, 92, 92)), ("spotted", (176, 156, 118)),
)
_FEATURES = ("a scarred hide", "small pale eyes", "one torn ear", "long yellow teeth", "a crest along its back",
             "a heavy, lowered head", "hooked claws", "matted fur", "a thick tail", "bony plates on its shoulders",
             "a wet, blunt snout", "eyes that catch the light")
_SMALL_FEATURES = ("a faint, dry rustle", "a sharp smell", "bright, watchful eyes", "a dark stripe down its back",
                   "a restless way of moving")
_ROOTED_FEATURES = ("barbed runners that twitch", "a swollen, dripping bud", "roots like fingers")
_MOVES = {"walks": "walks", "swims": "swims", "flies": "flies", "burrows": "burrows", "stays": "is rooted to the spot"}


@dataclass(frozen=True)
class _Form:
    """A body plan. It says roughly what a species is like; the rest is rolled."""

    noun: str
    hp: tuple[int, int]
    damage: tuple[int, int]  # the least and the most its hardest blow can be
    speeds: tuple[int, ...]
    tempers: tuple[str, ...]
    movement: str = "walks"
    group: tuple[int, int] = (1, 1)
    reach: tuple[int, int] = (1, 1)
    features: tuple[str, ...] = _FEATURES


# No two share a first letter, and none starts with "g", so letters tell species apart.
_FORMS = (
    _Form("crawler", (4, 12), (2, 4), (1, 2, 2), ("hunter", "guard", "calm"), features=_SMALL_FEATURES),
    _Form("wolf", (5, 12), (2, 5), (3, 3, 4), ("hunter",), group=(1, 4)),
    _Form("drake", (12, 30), (3, 8), (2, 3), ("hunter", "guard"), "flies"),
    _Form("lynx", (8, 20), (4, 8), (2, 3, 4), ("ambusher",)),
    _Form("ox", (15, 40), (3, 8), (2, 2, 3), ("calm", "calm", "guard"), group=(1, 5)),
    _Form("eel", (4, 12), (2, 5), (2, 3), ("hunter",), "swims", group=(1, 3), features=_SMALL_FEATURES),
    _Form("troll", (40, 90), (6, 14), (1, 1, 2), ("hunter", "guard", "calm")),
    _Form("rat", (1, 3), (1, 2), (2, 3), ("hunter", "timid"), group=(3, 6), features=_SMALL_FEATURES),
    _Form("moth", (1, 5), (1, 3), (3, 4), ("timid", "hunter", "calm"), "flies", (1, 5), features=_SMALL_FEATURES),
    _Form("burrower", (6, 24), (3, 7), (1, 2), ("hunter", "ambusher"), "burrows"),
    _Form("spitter", (3, 10), (1, 4), (1, 2), ("hunter", "guard"), reach=(3, 6)),
    _Form("jackdaw", (2, 6), (1, 3), (3, 4), ("timid", "calm"), "flies", (2, 6), features=_SMALL_FEATURES),
    _Form("kobold", (6, 16), (2, 6), (2, 2), ("guard", "hunter"), group=(1, 3)),
    _Form("vine", (6, 18), (2, 6), (1,), ("ambusher", "guard"), "stays", reach=(2, 3), features=_ROOTED_FEATURES),
    _Form("archer", (6, 14), (2, 6), (2,), ("guard", "calm", "hunter"), reach=(4, 6), group=(1, 3),
          features=("a bow of dark wood", "a hooded cloak", "a bone mask")),
    _Form("hart", (6, 16), (2, 5), (3, 3, 4), ("timid", "timid", "calm"), group=(1, 5),
          features=("wide antlers", "a white throat", "long, nervous ears")),
)


def populate(rng: Rng, water: bool) -> dict[str, Species]:
    # The whole world leans one way, and each species strays from that. Percent of a form's usual strength.
    wild = pick(rng, (40, 70, 100, 100, 150, 250))
    coats = some(rng, _COATS, 6)
    found: list[Species] = []
    for form in some(rng, [f for f in _FORMS if water or f.movement != "swims"], rng.between(3, 6)):
        strength = wild * rng.between(70, 140) // 100
        hardest = max(1, rng.between(*form.damage) * strength // 100)
        temper, (coat, colour) = pick(rng, form.tempers), coats.pop()
        reach = rng.between(*form.reach)
        notices = {"ambusher": 2, "guard": 4}.get(temper) or rng.between(5, 10)
        speed = pick(rng, form.speeds)
        hp = max(1, rng.between(*form.hp) * strength // 100)
        pace = "" if form.movement == "stays" else _pace(speed)
        found.append(Species(
            name=f"{coat} {form.noun}", glyph=form.noun[0], colour=vary(rng, colour, 8),
            look=f"{article(f'{_size(hp)} {coat} {form.noun}'.strip())} with {pick(rng, form.features)}. "
                 f"It {_MOVES[form.movement]}{pace}",
            hp=hp, damage=(max(1, hardest // 3), hardest),
            regen=rng.between(8, 40), memory=rng.between(2, 12), speed=speed, temper=temper,
            notices=max(notices, reach), scent=rng.below(4) == 0, movement=form.movement, reach=reach,
            drains=rng.below(12) == 0,
            # Most live with the thorns of their world.
            immune=frozenset(e for e in ELEMENTS if rng.below(100) < (75 if e == "thorns" else 40)),
            group=form.group,
        ))
    # Some eat others, which a clever traveller can use.
    result = {}
    for s in found:
        others = [o.name for o in found if o is not s and o.movement != "swims"]
        prey = some(rng, others, 1) if s.temper in ("hunter", "ambusher") and rng.below(2) else []
        result[s.name] = replace(s, prey=frozenset(prey))
    return result


def _size(hp: int) -> str:
    for limit, word in ((3, "tiny"), (10, "small"), (25, ""), (60, "large")):
        if hp <= limit:
            return word
    return "huge"


def _pace(speed: int) -> str:
    return {1: " slowly", 2: "", 3: " quickly", 4: " very fast"}[speed]
