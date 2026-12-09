"""The windows of the lab: those of the explorer, with the lab's tools.

:class:`LabWindow` is the explorer (folders on the left, the recording that
is chosen on the right) and :class:`LabBrowserWindow` the browser of one
recording; both with annotation mode, in an Annotate menu, and with the
settings with which edges are found. See :mod:`soundlab.tools`.

``soundlab [FOLDER or FILE]`` opens the first. ``--annotator NAME`` writes
that name with every annotation made and starts in annotation mode;
``--variant NAME`` keeps the annotations in ``<stem>.<NAME>.annot.json``,
apart from those of others.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSettings

from sound import Sound
from soundexplorer.browser import BrowserWindow, application, take_options
from soundexplorer.explorer import ExplorerWindow

from .tools import LabTools

__all__ = ["LabBrowserWindow", "LabWindow", "main"]

_OPTIONS = ("annotator", "variant")


class LabBrowserWindow(BrowserWindow):
    """A browser window of one recording, with the tools of the lab.

    :attr:`tools` holds them; see :class:`~soundlab.tools.LabTools`.
    """

    program_name = "Sound Lab"

    def __init__(
        self, source: str | Path | Sound | None = None, title: str | None = None
    ) -> None:
        super().__init__(source, title)
        self.tools = LabTools(self.panel)
        first = self.annotate_menu.actions()[0]
        self.tools.fill_menu(self.annotate_menu, before=first)


class LabWindow(ExplorerWindow):
    """The explorer window, with the tools of the lab on its browser.

    :attr:`tools` holds them; see :class:`~soundlab.tools.LabTools`.
    """

    program_name = "Sound Lab"

    def __init__(self, root: str | Path | None = None) -> None:
        super().__init__(root)
        self.tools = LabTools(self.browser)
        #: The actions of annotation mode, and undoing what it did.
        self.annotate_menu = self.menuBar().addMenu("&Annotate")
        self.tools.fill_menu(self.annotate_menu)
        self.annotate_menu.addAction(self.browser.undo_action)
        self.annotate_menu.addAction(self.browser.redo_action)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the lab on a folder, or on the folder of a file.

    Without an argument the folder that was open last time is shown again.
    See the module for ``--annotator`` and ``--variant``.
    """
    argv, options = take_options(list(sys.argv if argv is None else argv), _OPTIONS)
    app = application(argv)
    settings = QSettings("sound", "lab")
    path = argv[1] if len(argv) > 1 else settings.value("root")
    window = LabWindow(path if path and Path(path).exists() else None)
    window.browser.variant = options.get("variant") or None
    if options.get("annotator"):
        window.tools.annotator.annotator = options["annotator"]
        window.tools.annotator.set_active(True)
    window.browser.restore(QSettings("sound", "browser"))
    window.show()
    status = app.exec()
    if window.root is not None:
        settings.setValue("root", str(window.root))
    return status
