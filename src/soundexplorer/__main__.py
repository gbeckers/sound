"""``python -m soundexplorer [explore|inspect|edit|browse] [PATH]`` opens a window.

Without a command the inspector is opened for a file and the explorer for a
folder or for nothing.
"""

import sys
from pathlib import Path

from ._launch import run


def main() -> int:
    argv = sys.argv[:]
    if len(argv) > 1 and argv[1] in ("explore", "inspect", "edit", "browse"):
        command = argv.pop(1)
    else:
        command = "inspect" if len(argv) > 1 and Path(argv[1]).is_file() else "explore"
    module = {"explore": "explorer", "edit": "editor", "browse": "browser"}.get(
        command, "inspector"
    )
    return run(module, argv)


if __name__ == "__main__":
    sys.exit(main())
