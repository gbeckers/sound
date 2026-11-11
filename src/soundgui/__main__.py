"""``python -m soundgui [explore|inspect|edit|browse] [PATH]`` opens a window.

Without a command the inspector is opened for a file and the explorer for a
folder or for nothing.
"""

import sys
from pathlib import Path


def main() -> int:
    argv = sys.argv[:]
    if len(argv) > 1 and argv[1] in ("explore", "inspect", "edit", "browse"):
        command = argv.pop(1)
    else:
        command = "inspect" if len(argv) > 1 and Path(argv[1]).is_file() else "explore"
    if command == "explore":
        from .explorer import main as run
    elif command == "edit":
        from .editor import main as run
    elif command == "browse":
        from .browser import main as run
    else:
        from .inspector import main as run
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
