"""``python -m soundgui [inspect|edit] [FILE]`` opens a window.

Without a command the inspector is opened.
"""

import sys


def main() -> int:
    argv = sys.argv[:]
    command = "inspect"
    if len(argv) > 1 and argv[1] in ("inspect", "edit"):
        command = argv.pop(1)
    if command == "edit":
        from .editor import main as run
    else:
        from .inspector import main as run
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
