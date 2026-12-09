"""``python -m soundlab [FOLDER or FILE]`` opens the lab; see :mod:`soundlab.lab`."""

import sys

from ._launch import lab

if __name__ == "__main__":
    sys.exit(lab())
