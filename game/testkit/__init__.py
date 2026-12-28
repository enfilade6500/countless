"""The test kit: set up a situation, run it at full speed, get back a short report.

From a script:

    from game.testkit import build, check, run_batch, summary
    game = build("#@.g#", hp=5)              # a small sealed scene
    problems = check(game)                   # empty when the game is valid
    print(summary(run_batch("random", games=100, turns=500)))

From a shell: python -m game.testkit --help
"""

from .batch import Result, run_batch
from .bots import BOTS
from .checker import Checker, check
from .report import summary
from .scenario import build

__all__ = ["BOTS", "Checker", "Result", "build", "check", "run_batch", "summary"]
