import sys

from game.testkit.cli import main

# The guard matters: worker processes import this file again.
if __name__ == "__main__":
    sys.exit(main())
