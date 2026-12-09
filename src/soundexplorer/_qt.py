"""The one QApplication that every window of this package runs in."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QLoggingCategory
from PySide6.QtWidgets import QApplication

# What Qt writes to the terminal that says nothing about a recording or about
# this program. On Wayland, Qt warns each time a window loses the keyboard
# ("Trying to disable … but 0x0 is focused"): it is harmless, and in a
# notebook or an interactive session it lands between the user's own output.
_QUIET = ("qt.qpa.wayland.textinput.warning=false",)


def application(argv: Sequence[str] = ()) -> QApplication:
    """Return the running QApplication, or start one that says less.

    One that is already running is someone else's and is left as it is. The
    ``QT_LOGGING_RULES`` environment variable still overrules what is set
    here, for who wants to see everything.
    """
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        QLoggingCategory.setFilterRules("\n".join(_QUIET))
        app = QApplication(list(argv))
    return app
