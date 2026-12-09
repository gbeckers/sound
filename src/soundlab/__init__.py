"""Finding and measuring sounds in recordings, for bioacoustics.

Built on the ``sound`` library, which reads the recordings and keeps the
annotations. Here is what finds things in them: where a sound starts and
stops in a rough box (:func:`snap`), each of a run of sounds
(:func:`split`), and the settings with which that is done
(:class:`SnapSettings`). See :mod:`soundlab._edges` for how.

This package is in development: what it finds, and its settings, can change
from one version to the next. An annotation keeps the settings and the level
of the background its edges were found with, so that what was done stays
known.
"""

from ._edges import (
    Edges,
    band_level,
    find_again,
    find_sounds,
    floor_of,
    overlapping,
    snap,
    snapped,
    split,
    split_into,
)
from ._snapsettings import SnapSettings

__all__ = [
    "Edges",
    "SnapSettings",
    "band_level",
    "find_again",
    "find_sounds",
    "floor_of",
    "overlapping",
    "snap",
    "snapped",
    "split",
    "split_into",
]
