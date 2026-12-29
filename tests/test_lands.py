"""The country of other worlds: climates, water, plants and what places are called."""

import ast
import re
from collections import Counter
from dataclasses import replace
from functools import cache
from pathlib import Path

import numpy as np
import pytest

from game.core import Game, observe
from game.core import generate as module
from game.core.flora import FORMS_OF_PLANTS as PLANTS
from game.core.flora import grow
from game.core.generate import _biomes, _field, _terrain, generate, place_name
from game.core.kinds import FORMS, vary
from game.core.lands import CLIMATES, CRYSTALS, GROUNDS, LANDS, ROCKS, ROUGH, STRANGE_ROCKS, VOLCANIC
from game.core.rng import Rng
from game.core.rules import CHUNK, START
from game.core.state import PORTAL
from game.core.worlds import HOME, nature

SEED = 5
SAMPLE = range(1, 61)
SPAN = range(-1, 2)  # chunks around the gate
TREES = {"broadleaf", "conifer", "palm", "dead tree", "cactus", "giant fungus"}


@cache
def country(number: int) -> tuple[np.ndarray, np.ndarray]:
    """The tiles around the gate as they are, and as they were before any way was opened."""
    world = nature(SEED, number)
    done = [[np.frombuffer(generate(SEED, i, j, number)[0], np.uint8).reshape(CHUNK, CHUNK) for i in SPAN]
            for j in SPAN]
    return np.block(done), np.block([[_terrain(world, i, j)[0] for i in SPAN] for j in SPAN])


def which(world, asked) -> np.ndarray:
    """A table by tile code: whether it is so for that material."""
    return np.array([bool(asked(m)) for m in world.materials])


def beside(cells: np.ndarray) -> np.ndarray:
    """Those cells and all that touch them, corners left out."""
    near = cells.copy()
    near[1:] |= cells[:-1]
    near[:-1] |= cells[1:]
    near[:, 1:] |= cells[:, :-1]
    near[:, :-1] |= cells[:, 1:]
    return near


def piece(open_: np.ndarray, start: tuple[int, int]) -> np.ndarray:
    """The connected cells around one of them."""
    found = np.zeros_like(open_)
    found[start] = True
    while True:
        more = beside(found) & open_
        if (more == found).all():
            return found
        found = more


# ---- what there is ---------------------------------------------------------


def test_every_material_is_of_a_known_form_and_drawn_as_one():
    for number in range(300):
        for m in nature(SEED, number).materials:
            assert FORMS[m.form] == m.glyph, m
            assert all(0 <= channel <= 255 for channel in m.accent or ())
            assert m.harm == 0 or m.element and not m.mend


def test_names_are_unique_in_a_world():
    for number in range(300):
        world = nature(SEED, number)
        names = [m.name for m in world.materials] + list(world.species) + [b.name for b in world.biomes]
        assert not [name for name, count in Counter(names).items() if count > 1]


def sentences():
    for table in (ROCKS, STRANGE_ROCKS, CRYSTALS, GROUNDS, ROUGH):
        yield from (look for _, look in table.values())
    for seed in range(4):
        for number in range(200):
            world = nature(seed, number)
            yield from (m.look for m in world.materials)
            yield from (s.look for s in world.species.values())


def test_looks_are_sound_english():
    seen = set(sentences())
    assert len(seen) > 3000
    for look in seen:
        assert look and look == look.strip() and look[0].islower() and not look.endswith("."), look
        assert not re.search(r"\ba [aeiou]|\ban [^aeiou]|  | ,|\{|None", look), look


def test_plants_do_what_their_form_promises():
    odd = Counter()
    for number in range(300):
        for m in nature(SEED, number).materials:
            if m.form in TREES:
                assert not m.walk and not m.harm and m.see == (m.form in ("dead tree", "cactus"))
            elif m.form == "thorns":
                assert m.walk and m.slow and m.harm and m.element == "thorns"
            elif m.form == "shrub":
                assert m.walk and m.slow and not m.harm
            elif m.form == "tall grass":
                assert m.walk and not m.see and not m.slow and not m.harm
            elif m.form in ("fern", "flower", "fungus"):
                assert m.walk and m.see and not m.slow and m.harm <= 1
                odd["harms" if m.harm else "mends" if m.mend else "nothing"] += 1
    assert min(odd["harms"], odd["mends"]) > 20 and odd["nothing"] > 0.7 * odd.total()


def test_nothing_in_the_look_of_a_herb_tells_what_it_does():
    words = {True: set(), False: set()}
    for number in range(900):
        for m in nature(SEED, number).materials:
            if m.form in ("fern", "flower", "fungus"):
                words[bool(m.harm or m.mend)] |= set(m.look.replace(",", "").split())
    assert words[True] <= words[False]


def test_the_colour_of_a_plant_is_the_one_in_its_look():
    from game.core.flora import _AUTUMN, _BARKS, _DRY, _FUNGAL, _GREENS, _ODD
    shades = dict((*_GREENS, *_DRY, *_AUTUMN, *_ODD, *_FUNGAL))
    barks = dict(_BARKS)
    for number in range(300):
        for m in nature(SEED, number).materials:
            if m.form not in PLANTS:
                continue
            table = barks if m.form == "dead tree" else shades
            named = [shade for word, shade in table.items() if re.search(rf"(?<![\w-]){word}\b", m.look)]
            assert any(max(abs(a - b) for a, b in zip(m.colour, shade, strict=True)) <= 13 for shade in named), m
            # A colour in the name would say something else than the look.
            assert not re.match("black|grey|white|silver|green|red|gold", m.name), m


def test_what_grows_suits_the_climate():
    found = {climate: set() for climate in CLIMATES}
    for number in range(400):
        world = nature(SEED, number)
        found[world.climate] |= {m.form for m in world.materials if m.form in PLANTS}
        rocks = {m.name for m in world.materials if m.form == "rock"} - {"cave rock"} - STRANGE_ROCKS.keys()
        if world.climate == "volcanic":
            assert rocks <= set(VOLCANIC)
        cold = {"snow", "deep snow", "ice", "frozen soil", "needle litter"} & {m.name for m in world.materials}
        assert not cold or world.climate in ("frozen", "cold"), world
        assert not any(m.name == "lava" for m in world.materials) or world.climate == "volcanic"
    assert "cactus" in found["hot"] and "palm" in found["hot"] and "giant fungus" in found["underground"]
    for climate, forms in found.items():
        assert climate == "hot" or not forms & {"cactus", "palm"}
        assert climate == "underground" or "giant fungus" not in forms
    assert found["frozen"] & TREES <= {"conifer", "dead tree"}
    assert not found["underground"] & {"broadleaf", "conifer", "shrub", "thorns", "tall grass"}


def test_no_climate_is_left_with_the_wrong_trees_alone():
    for climate in CLIMATES:
        for state in range(200):
            assert any(m.form != "cactus" for m in grow(Rng(state), climate)["trees"])


def test_every_kind_of_country_occurs_somewhere():
    nouns = {land.noun for land in LANDS}
    found = {noun for number in range(500) for b in nature(SEED, number).biomes for noun in nouns
             if b.name.endswith(noun)}
    assert found == nouns


def test_cacti_stand_only_in_dry_country_and_a_wood_is_called_after_its_own_trees():
    woods = 0
    for number in range(400):
        world = nature(SEED, number)
        for biome in world.biomes:
            grown = [world.materials[code] for code, _ in biome.plants]
            if any(m.form == "cactus" for m in grown):
                assert any(land.dry and biome.name.endswith(land.noun) for land in LANDS), biome.name
            if biome.name.endswith(("forest", "woodland", "jungle")):
                assert any(m.form in TREES and biome.name.lower().startswith(m.name) for m in grown), biome.name
                woods += 1
    assert woods > 100


# ---- how it lies -----------------------------------------------------------


def test_water_has_banks_and_nothing_grows_in_it():
    shore = bare = 0
    for number in SAMPLE:
        world, (now, before) = nature(SEED, number), country(number)
        if not world.deep:
            assert not which(world, lambda m: m.liquid)[now].any()
            continue
        # As it was formed, there is a shore around the water, but for a steep place here and there.
        water = which(world, lambda m: m.liquid)[before]
        bank = before[beside(water) & ~water]
        shore += (bank == world.shore).sum()
        bare += (bank != world.shore).sum()
        # And in the end no plant or rock stands where the water is.
        allowed = {world.deep, world.shallow}
        if not world.safe[world.shallow]:
            allowed |= {world.shore}  # a spit through what harms
        assert set(np.unique(now[water])) <= allowed | {PORTAL}, number
    assert shore > 5000 and bare < shore / 10


def test_ways_ford_deep_water_and_cross_it_dry_only_where_the_shallows_harm():
    fords = causeways = 0
    for number in SAMPLE:
        world, (now, before) = nature(SEED, number), country(number)
        if not world.deep:
            continue
        crossed = now[(before == world.deep) & (now != world.deep)]
        crossed = crossed[crossed != PORTAL]
        if world.safe[world.shallow]:
            assert (crossed == world.shallow).all(), number
            fords += len(crossed)
        else:
            assert (crossed == world.shore).all(), number
            causeways += len(crossed)
    assert fords > 100 and causeways > 100


def longest_corridor(opened: np.ndarray, open_: np.ndarray) -> int:
    """The longest straight run of opened cells with nothing open on either side."""
    longest = 0
    for cells, ground in ((opened, open_), (opened.T, open_.T)):
        beside_it = np.zeros_like(ground)
        beside_it[1:] |= ground[:-1]
        beside_it[:-1] |= ground[1:]
        for line in (cells & ~beside_it):
            runs = "".join("x" if cell else " " for cell in line).split()
            longest = max([longest, *map(len, runs)])
    return longest


def test_ways_through_water_and_rock_are_not_roads():
    """Shoals and clefts bend, and are wider in some places than in others."""
    lengths, neighbours = {"water": [], "rock": []}, {"water": [], "rock": []}
    for number in SAMPLE:
        world, (now, before) = nature(SEED, number), country(number)
        open_ = which(world, lambda m: m.walk)[now]
        rock = np.isin(before, [b.solid for b in world.biomes if b.pattern != "ruins"])
        for name, was in (("water", (before == world.deep) & bool(world.deep)), ("rock", rock)):
            opened = was & open_
            if opened.sum() < 40:
                continue
            lengths[name].append(longest_corridor(opened, open_))
            count = np.pad(opened, 1).astype(int)
            count = count[:-2, 1:-1] + count[2:, 1:-1] + count[1:-1, :-2] + count[1:-1, 2:]
            neighbours[name].append(count[opened].mean())
    for name, floor in (("water", 2.4), ("rock", 1.9)):  # a road one cell wide has 2, or less at its bends
        assert len(lengths[name]) > 10, name
        assert max(lengths[name]) <= 16 and np.median(lengths[name]) <= 8, (name, lengths[name])
        assert np.mean(neighbours[name]) > floor, (name, np.mean(neighbours[name]))


def test_no_specks_of_bank_lie_in_the_water():
    for number in SAMPLE:
        world, before = nature(SEED, number), country(number)[1]
        if not world.deep:
            continue
        dry = which(world, lambda m: not m.liquid)[before]
        for top in range(0, 3 * CHUNK, CHUNK):
            for left in range(0, 3 * CHUNK, CHUNK):
                part = dry[top : top + CHUNK, left : left + CHUNK].copy()
                part = module._mask(module._bits(part) & ~_mainland(part))
                assert not part.any(), number


def _mainland(dry: np.ndarray) -> int:
    """What touches the edge of the chunk, and islands large enough to be worth the name."""
    left, kept = module._bits(dry), 0
    while left:
        island = module._flood(left, left & -left)
        left &= ~island
        if island & module._RIM or island.bit_count() >= module._SPECK:
            kept |= island
    return kept


def test_shades_keep_their_hue():
    rng, colour = Rng(3), (104, 88, 64)
    shades = [vary(rng, colour, 8) for _ in range(500)]
    for shade in shades:
        shift = [a - b for a, b in zip(shade, colour, strict=True)]
        assert max(shift) - min(shift) <= 6 and max(map(abs, shift)) <= 11
        assert all(type(channel) is int for channel in shade)
    assert max(s[0] for s in shades) - min(s[0] for s in shades) > 15  # but some are lighter than others
    assert vary(rng, (0, 0, 0), 50) >= (0, 0, 0) and max(vary(rng, (255, 255, 255), 50)) <= 255


def edges(field) -> tuple[int, int]:
    """The greatest step between neighbouring cells of a field: inside chunks, and from one chunk to the next."""
    whole = np.block([[field(i, j) for i in range(-3, 4)] for j in range(-3, 4)]).astype(int)
    steps = [np.abs(np.diff(whole, axis=axis)) for axis in (0, 1)]
    seam = np.arange(CHUNK - 1, whole.shape[0] - 1, CHUNK)
    across = max(steps[0][seam].max(), steps[1][:, seam].max())
    inside = max(np.delete(steps[0], seam, 0).max(), np.delete(steps[1], seam, 1).max())
    return int(inside), int(across)


@pytest.mark.parametrize("field", [
    *(lambda i, j, step=step: _field(9, "x", i * CHUNK, j * CHUNK, step) for step in (32, 16, 8, 4)),
    lambda i, j: module._height(9, i * CHUNK, j * CHUNK),
    lambda i, j: module._course(9, i * CHUNK, j * CHUNK),
    lambda i, j: module._by_the_gate(i, j, 120) + np.zeros((CHUNK, CHUNK), int),
    lambda i, j: module._by_the_gate(i, j, -120) + np.zeros((CHUNK, CHUNK), int),
])
def test_chunks_join_without_a_seam(field):
    inside, across = edges(field)
    assert across <= inside


def test_rivers_and_shores_run_on_into_the_next_chunk():
    """Water goes on across the edge of a chunk as often as across any other line."""
    seams, others = [], []
    for number in SAMPLE:
        world, before = nature(SEED, number), country(number)[1]
        if not world.deep:
            continue
        water = which(world, lambda m: m.liquid)[before]
        for grid in (water, water.T):
            for line in range(1, 3 * CHUNK):
                here, there = grid[line - 1], grid[line]
                if here.any():
                    (others if line % CHUNK else seams).append((here & there).sum() / here.sum())
    assert len(seams) > 100 and np.mean(seams) > 0.8
    assert abs(np.mean(seams) - np.mean(others)) < 0.05


def test_a_river_runs_into_a_lake_without_banks_of_its_own():
    """Whatever both would make wet is as deep as the deeper of them."""
    met = 0
    for number in range(1, 200):
        world = nature(SEED, number)
        if not (world.sea and world.river):
            continue
        both, sea = _terrain(world, 4, 4)[0], _terrain(replace(world, river=0), 4, 4)[0]
        assert (both[sea == world.deep] == world.deep).all()
        assert np.isin(both[sea == world.shallow], (world.shallow, world.deep)).all()
        met += ((sea == world.shallow) & (both == world.deep)).any()
    assert met > 5


def test_borders_between_kinds_of_country_ignore_chunks():
    changes = {"seam": [], "inside": []}
    for number in SAMPLE:
        world = nature(SEED, number)
        whole = np.block([[_biomes(world, i, j) for i in SPAN] for j in SPAN])
        differ = (np.diff(whole, axis=1) != 0).mean(axis=0)
        seams = [CHUNK - 1, 2 * CHUNK - 1]
        changes["seam"].append(differ[seams].mean())
        changes["inside"].append(np.delete(differ, seams).mean())
    assert np.mean(changes["seam"]) < 1.5 * np.mean(changes["inside"])


def test_a_place_is_called_what_it_is():
    for number in (0, *SAMPLE):
        world = nature(SEED, number)
        for cx, cy in ((0, 0), (-3, 2)):
            tiles, biome = _terrain(world, cx, cy)
            only = {}  # grounds that belong to one kind of country
            for b in world.biomes:
                for code in {b.ground, b.rough} - {0, world.shore}:
                    only[code] = None if code in only else b.name
            for row in range(0, CHUNK, 3):
                for column in range(0, CHUNK, 3):
                    name = place_name(SEED, number, cx * CHUNK + column, cy * CHUNK + row)
                    assert name == world.biomes[biome[row, column]].name
                    assert only.get(tiles[row, column]) in (None, name)
    game = Game(SEED)
    game.debug("world", 3)
    for x, y in ((16, 16), (17, 16), (16, 17)):
        if game.is_free(x, y):
            game.debug("teleport", x, y)
            assert observe(game)["place"] == place_name(SEED, 3, x, y)


def test_one_arrives_on_open_ground():
    """Not in a lake, not inside a mountain, and with room to go somewhere without wading."""
    small = 0
    for number in range(1, 151):
        world = nature(SEED, number)
        before = _terrain(world, 0, 0)[0]
        assert not which(world, lambda m: m.liquid)[before][START[1], START[0]], number
        assert before[START[1], START[0]] not in ((world.cliff,) if world.peaks < 256 else ()) or any(
            b.solid == world.cliff for b in world.biomes)
        if number in SAMPLE:
            now = country(number)[0]
            dry = which(world, lambda m: m.walk and not m.liquid and not m.harm)[now]
            small += piece(dry, (START[1] + CHUNK, START[0] + CHUNK)).sum() < 300
    assert small <= 1


def test_only_small_corners_are_ever_closed():
    """The far bank of a river gets a ford, instead of being buried under trees."""
    for number in SAMPLE:
        world, (now, before) = nature(SEED, number), country(number)
        dry = which(world, lambda m: m.walk and not m.harm and not m.liquid)
        closed = dry[before] & which(world, lambda m: not m.walk)[now]
        for top in range(0, 3 * CHUNK, CHUNK):
            for left in range(0, 3 * CHUNK, CHUNK):
                part = closed[top : top + CHUNK, left : left + CHUNK].copy()
                while part.any():
                    found = piece(part, tuple(np.argwhere(part)[0]))
                    assert found.sum() < module._ROOM, number
                    part &= ~found


def test_portals_stand_on_dry_ground():
    portals = wet = 0
    for number in SAMPLE:
        world, (now, before) = nature(SEED, number), country(number)
        at = now == PORTAL
        portals += at.sum()
        wet += which(world, lambda m: m.liquid)[before][at].sum()
    assert portals > 150 and wet < portals / 30  # on a causeway or an island they may


def test_creatures_can_move_from_where_they_start_and_swimmers_start_in_water():
    swam = 0
    for number in SAMPLE:
        world = nature(SEED, number)
        for i in SPAN:
            for j in SPAN:
                tiles, spawns = generate(SEED, i, j, number)
                grid = np.frombuffer(tiles, np.uint8).reshape(CHUNK, CHUNK)
                for kind, x, y in spawns:
                    species, column, row = world.species[kind], x % CHUNK, y % CHUNK
                    around = grid[max(0, row - 1) : row + 2, max(0, column - 1) : column + 2]
                    assert sum(species.enters[code] for code in around.flat) > 1, (number, kind)
                    if species.movement == "swims":
                        assert world.materials[grid[row, column]].liquid
                        swam += 1
    assert swam > 20


def test_worlds_are_neither_all_water_nor_all_rock_nor_all_the_same():
    for number in SAMPLE:
        world, (now, _) = nature(SEED, number), country(number)
        walk = which(world, lambda m: m.walk)[now]
        assert walk.mean() > 0.3, number
        assert which(world, lambda m: m.walk and not m.slow and not m.harm)[now].mean() > 0.12, number
        assert len(np.unique(now)) >= 6, number


# ---- the same on every machine ---------------------------------------------

PURE = ("generate", "worlds", "lands", "flora", "fauna", "kinds", "rng")


@pytest.mark.parametrize("name", PURE)
def test_what_makes_worlds_uses_whole_numbers_only(name):
    tree = ast.parse((Path(module.__file__).parent / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        assert not (isinstance(node, ast.Constant) and isinstance(node.value, float)), node.lineno
        assert not isinstance(getattr(node, "op", None), ast.Div), node.lineno
        used = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
        assert used not in ("float", "hash", "id") and "float" not in used, f"{used} in line {node.lineno}"


def test_no_field_can_overflow_32_bits():
    for step in (4, 8, 16, 32):
        assert _field(1, "x", 0, 0, step).dtype == np.int32
        assert 255 * step * step < 2**31
    most = max(common for number in range(400) for b in nature(SEED, number).biomes for _, common in b.plants)
    assert 255**3 < 2**31 and most * (255**3 >> 8) < 2**31


def test_a_field_is_what_its_formula_says():
    """Worked out cell by cell in plain Python, to compare with the arrays."""
    def height(step, x, y):
        cx, cy = x // CHUNK, y // CHUNK
        return int(module._heights(3, ("x",), step, cx, cy)[0][y % CHUNK // step][x % CHUNK // step])

    for step in (4, 8, 16, 32):
        for x, y in ((0, 0), (31, 31), (-1, 40), (77, -13), (-64, -33)):
            left, top = x // step * step, y // step * step
            a, b = ((3 * step - 2 * t) * t * t // (step * step) for t in (x - left, y - top))
            rows = [height(step, left, at) * (step - a) + height(step, left + step, at) * a
                    for at in (top, top + step)]
            expected = (rows[0] * (step - b) + rows[1] * b) // (step * step)
            found = _field(3, "x", x // CHUNK * CHUNK, y // CHUNK * CHUNK, step)
            assert found[y % CHUNK, x % CHUNK] == expected


def test_worlds_do_not_depend_on_what_was_made_before():
    places = [(n, i, j) for n in (HOME, 2, 7, 19) for i, j in ((0, 0), (1, 0), (-2, 3))]
    once = {at: generate(SEED, at[1], at[2], at[0]) for at in places}
    names = {at: place_name(SEED, at[0], at[1] * CHUNK, at[2] * CHUNK) for at in places}
    for at in reversed(places):
        nature.cache_clear()
        for made in vars(module).values():
            if hasattr(made, "cache_clear"):
                made.cache_clear()
        assert generate(SEED, at[1], at[2], at[0]) == once[at]
        assert place_name(SEED, at[0], at[1] * CHUNK, at[2] * CHUNK) == names[at]
