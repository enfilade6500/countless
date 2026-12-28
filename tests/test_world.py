import pytest

from game.core import Game
from game.core.generate import generate
from game.core.rules import CHUNK, SAFE_START, START
from game.core.state import WALL


@pytest.mark.parametrize("seed", range(6))
def test_every_floor_cell_in_a_region_is_connected(seed):
    size = 5
    floor = set()
    for cx in range(-2, 3):
        for cy in range(-2, 3):
            tiles, _ = generate(seed, cx, cy)
            floor |= {
                (cx * CHUNK + i % CHUNK, cy * CHUNK + i // CHUNK)
                for i, tile in enumerate(tiles) if tile != WALL
            }
    assert len(floor) > 0.4 * (size * CHUNK) ** 2
    assert START in floor
    stack, reached = [START], {START}
    while stack:
        x, y = stack.pop()
        for cell in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if cell in floor and cell not in reached:
                reached.add(cell)
                stack.append(cell)
    assert reached == floor


def test_the_order_of_exploration_does_not_change_the_map():
    there = [(k * CHUNK + 16, 16) for k in range(6)]
    east_first, west_first = Game(3), Game(3)
    for x, y in there:
        east_first.debug("teleport", x, y)
    for x, y in reversed(there):
        west_first.debug("teleport", x, y)
    assert east_first.chunks.keys() == west_first.chunks.keys()
    for key, chunk in east_first.chunks.items():
        assert chunk.tiles == west_first.chunks[key].tiles


def test_creatures_start_on_floor_away_from_the_player():
    for seed in range(30):
        game = Game(seed)
        for chunk in game.chunks.values():
            for creature in chunk.creatures.values():
                assert game.tile(creature.x, creature.y) != WALL
                assert max(abs(creature.x - START[0]), abs(creature.y - START[1])) > SAFE_START
