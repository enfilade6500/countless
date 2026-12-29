"""Every number that shapes play. All are placeholders until the game is designed."""

CHUNK = 32  # chunk side, in cells; must be a power of two
ACTIVE_RADIUS = 2  # chunks around the player's chunk that act every turn
SIGHT = 60  # the furthest one can see in any world; what is nearer than this
HOME_SIGHT = 40  # the same at home, in the caves
THICKET = 3  # a plant one cannot see through hides what is behind it if so many of the 8 cells around are opaque
WATCH_RANGE = 16  # how far a creature that is after the player follows them with its eyes
CHASE_RANGE = 12  # longest path a creature follows to the player
CATCH_UP_STEPS = 64  # most steps a creature wanders while its chunk was frozen

START = (16, 16)
QUIET_WAKING = 9  # creatures nearer than this have gone elsewhere when the player wakes up
SAFE_START = 10  # no creature is generated this close to the start
MAX_SPAWNS_PER_CHUNK = 3  # at home; other worlds have their own
PORTAL_CHANCE = 4  # one chunk in this many has a portal

HIT_PERCENT = 75
PLAYER_DAMAGE = (2, 5)
PLAYER_REGEN = 8  # turns per health point
MENDING = 3  # the same for what food gives

# The creatures of home. Those of other worlds are made up in worlds.py.
KINDS = {
    "goblin": {
        "hp": 6,
        "damage": (1, 3),
        "regen": 20,  # turns per health point
        "memory": 5,  # turns it keeps chasing after losing sight of the player
    },
}

# CHASE_RANGE and SIGHT must stay inside the active area, whose edge is at
# least this far from the player.
assert max(SIGHT, CHASE_RANGE) < CHUNK * ACTIVE_RADIUS
assert CHUNK & (CHUNK - 1) == 0
