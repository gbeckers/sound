"""Graphical tools for the ``sound`` library. Requires PySide6 (``sound[gui]``).

Importing this package needs none of that; what opens a window does.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sound import Sound

    from .browser import BrowserWindow

__all__ = ["browse"]

_GUI_MODULES = ("PySide6", "yaml", "ruamel")  # what the ``gui`` extra installs


def browse(
    source: str | Path | Sound,
    *,
    title: str | None = None,
    block: bool | None = None,
) -> BrowserWindow | None:
    """Open a window that shows a recording as oscillogram and spectrogram.

    Parameters
    ----------
    source :
        A :class:`~sound.Sound`, or the path of an audio file or sidecar.
    title :
        What to call a Sound in the title of the window. Without one it is
        the name of its file, or else of the kind of Sound it is.
    block :
        Whether to wait until the window is closed. By default that depends
        on where this is called. In IPython and Jupyter it returns at once
        and the window stays open while you go on working; this turns on
        what ``%gui qt`` turns on. Anywhere else, as in a script, it waits.

    Returns
    -------
    The window if it is still open, or ``None`` after waiting for it.

    Notes
    -----
    A Sound that is given is read by the window, in threads of its own, for
    as long as the window is open, and is not closed by it. Do not close it
    before the window is. The kinds of Sound of this library can be read from
    elsewhere in the meantime.

    The window opens on the computer that runs Python. That is not yours if
    the notebook runs on a server.

    Raises
    ------
    ImportError
        If the graphical part is not installed (``pip install "sound[gui]"``).
    """
    try:
        from .browser import browse as _browse
    except ModuleNotFoundError as e:
        if (e.name or "").partition(".")[0] not in _GUI_MODULES:
            raise
        raise ImportError(
            f"browse() needs the graphical part of sound, which is not "
            f"installed (missing Python module: {e.name}). Install it with: "
            f'pip install "sound[gui]"'
        ) from e
    return _browse(source, title=title, block=block)
