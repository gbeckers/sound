"""``python -m soundgui [FILE]`` opens the inspector window."""

import sys

from .inspector import main

if __name__ == "__main__":
    sys.exit(main())
