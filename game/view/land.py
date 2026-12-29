"""What lies where, sorted from a view into layers that can be painted. Plain arrays of tile codes."""

import numpy as np

from . import plants, textures
from .plants import STANDING

# How a cell is known to whoever looks.
SEEN, REMEMBERED, HIDDEN, UNKNOWN = range(4)

ROCKY = ("rock", "masonry")
WET = ("shallow", "deep")
NOTHING = -1
EARTH = 100  # added to a code: the earth under plants of that code


def tones(form: str):
    """How a material's colour is brought within limits before it is painted."""
    return textures.rock_tone if form in ROCKY else textures.water_tone if form in WET else textures.ground_tone


class Land:
    """A view sorted into layers: ground, rock on it, and what stands there. Arrays of tile codes."""

    def __init__(self, known: dict, materials: dict):
        self.left, self.top = known["left"], known["top"]
        rows = known["tiles"]
        self.shape = len(rows), len(rows[0])
        letters = np.frombuffer("".join(rows).encode("ascii"), np.uint8).reshape(self.shape).astype(np.int16)
        state = np.where(letters == 32, UNKNOWN, np.where(letters < 97, SEEN, REMEMBERED))
        if "hidden" in known:
            more = np.frombuffer("".join(known["hidden"]).encode("ascii"), np.uint8).reshape(self.shape)
            hidden = (letters == 32) & (more != 32)
            letters = np.where(hidden, more, letters)
            state = np.where(hidden, HIDDEN, state)
        self.state = state.astype(np.uint8)
        codes = np.where(letters == 32, NOTHING, np.where(letters < 97, letters - 65, letters - 97)).astype(np.int16)
        self.looks = {ord(letter) - 65: plants.key_of(m) for letter, m in materials.items()}

        forms = np.full(256, 3, np.uint8)  # 0 ground, 1 rock, 2 standing, 3 unknown
        wet = np.zeros(256, bool)
        for code, (_, form, *_) in self.looks.items():
            forms[code] = 1 if form in ROCKY else 2 if form in STANDING else 0
            wet[code] = form in WET
        kind = forms[codes]
        self.standing = np.where(kind == 2, codes, NOTHING).astype(np.int16)
        # Rock goes on into the unknown, so that its edge there is not taken for its real one.
        rock = np.where(kind == 1, codes, NOTHING)
        solid = np.where(kind == 3, NOTHING, np.where(kind == 1, codes, NOTHING - 1))
        self.rock = np.where(kind == 3, np.maximum(_spread(solid, NOTHING, 1), NOTHING), rock).astype(np.int16)
        # Under rock and plants lies the ground beside them; dry ground, if there is any.
        ground = np.where(kind == 0, codes, NOTHING)
        dry = _spread(np.where(wet[ground], NOTHING, ground), NOTHING, 1)
        ground = _spread(np.where(ground == NOTHING, dry, ground), NOTHING, 3)
        lost = ground == NOTHING
        self.ground = np.where(lost & (kind == 2), codes + EARTH, ground).astype(np.int16)
        self.ground[lost & (kind == 1)] = codes[lost & (kind == 1)] + EARTH
        # Edges are soft, so a little of what is not known shows too: as more of what lies beside it.
        self.shown = beside(self.state != UNKNOWN)
        # All that decides how the land looks. That a cell is not known matters only to rock near it.
        hides = (self.state == UNKNOWN) & beside(self.rock != NOTHING, 2)
        self.whole = np.stack([self.ground, self.rock, self.standing, hides.astype(np.int16)])


def beside(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """The marked cells and all those up to so many steps from them."""
    for _ in range(steps):
        wide = np.pad(mask, 1)
        rows = wide[:-2] | wide[1:-1] | wide[2:]
        mask = rows[:, :-2] | rows[:, 1:-1] | rows[:, 2:]
    return mask


def _spread(codes: np.ndarray, empty: int, times: int) -> np.ndarray:
    """Fill empty cells from their neighbours."""
    codes = codes.copy()
    for _ in range(times):
        if not (codes == empty).any():
            break
        wide = np.pad(codes, 1, constant_values=empty)
        found = np.full_like(codes, empty)
        for dy, dx in ((1, 0), (0, 1), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            near = wide[1 + dy : wide.shape[0] - 1 + dy, 1 + dx : wide.shape[1] - 1 + dx]
            found = np.where(found == empty, near, found)
        codes = np.where(codes == empty, found, codes)
    return codes


def scatter(x: np.ndarray, y: np.ndarray, salt: int) -> np.ndarray:
    """A number from 0 to 65535 that belongs to a place."""
    mixed = (x.astype(np.int64) * 73856093 ^ y.astype(np.int64) * 19349663 ^ salt * 83492791) & 0xFFFFFFFF
    mixed = (mixed ^ mixed >> 15) * 0x2C1B3C6D & 0xFFFFFFFF
    mixed = (mixed ^ mixed >> 12) * 0x297A2D39 & 0xFFFFFFFF
    return (mixed ^ mixed >> 15) & 0xFFFF
