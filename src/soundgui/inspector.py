"""Inspector: everything known about an audio file or sidecar.

:class:`InfoPanel` is the widget, :class:`InspectorWindow` that widget as a
window of its own. It shows the same tree as ``python -m sound info``: shape
and timing, channels, metadata, the files a recording is made of and, for WAVE
files, the contents of every chunk.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from sound._info import Info, describe_path, format_info
from sound._sidecar import SIDECAR_SUFFIX

from ._qt import application

_FILE_FILTER = (
    "Recordings (*.wav *.WAV *.bwf *.rf64 *.flac *.ogg *.mp3 *.aiff *.aif "
    "*.yaml *.yml);;All files (*)"
)
# Sections that are worth seeing without clicking.
_OPEN_SECTIONS = ("Recording", "Channels", "Metadata", "Warnings")
_HINT = "Open an audio file or sidecar with File ▸ Open, or drop one here."


def is_sidecar(path: Path) -> bool:
    """Whether ``path`` is named like a sidecar rather than an audio file."""
    return path.suffix.lower() in (".yaml", ".yml")


def sidecar_for(path: Path) -> Path:
    """What the sidecar editor should open for ``path``.

    A sidecar is opened as it is; an audio file gives its paired sidecar if
    that exists, and otherwise itself, to start a new draft from.
    """
    paired = path.with_name(path.stem + SIDECAR_SUFFIX)
    return paired if not is_sidecar(path) and paired.exists() else path


class InfoPanel(QStackedWidget):
    """One recording as a tree of properties and values.

    A widget for any window: it shows either the tree, with a filter above
    it, or a message. :attr:`changed` is emitted whenever it shows something
    else.
    """

    changed = Signal()

    def __init__(self, hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path: Path | None = None
        self.info: Info | None = None
        self.title = ""

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter properties and values")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Property", "Value"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.filter)
        layout.addWidget(self.tree)

        self.message = QLabel()
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setMargin(24)
        self.message.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.addWidget(self.message)
        self.addWidget(content)
        self.show_message(hint)

    # --- loading --------------------------------------------------------

    def open(self, path: str | Path) -> bool:
        """Show the audio file or sidecar at ``path``; returns whether it could."""
        self.path = Path(path)
        self.title = self.path.name
        try:
            info = describe_path(self.path)
        except Exception as e:  # anything a broken file can throw
            self._set_message(f"Could not open {self.path}\n\n{e}")
            return False
        self._set_info(info)
        return True

    def reload(self) -> None:
        if self.path is not None:
            self.open(self.path)

    def show_info(self, info: Info, title: str) -> None:
        """Show a description that does not come from a file on disk."""
        self.path = None
        self.title = title
        self._set_info(info)

    def show_message(self, text: str) -> None:
        """Show ``text`` instead of a recording."""
        self.path = None
        self.title = ""
        self._set_message(text)

    def _set_message(self, text: str) -> None:
        self.info = None
        self.message.setText(text)
        self.setCurrentIndex(0)
        self.changed.emit()

    def _set_info(self, info: Info) -> None:
        self.info = info
        self._populate(info)
        self.setCurrentIndex(1)
        self.changed.emit()

    def _populate(self, info: Info) -> None:
        self.tree.clear()

        def add(parent, node: Info) -> None:
            item = QTreeWidgetItem(parent, [node.label, node.value])
            item.setToolTip(1, node.value)
            for child in node.children:
                add(item, child)

        for section in info.children:
            add(self.tree, section)
        # Size the property column for the deepest rows, which only count
        # while they are expanded.
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)
        self.tree.setColumnWidth(0, min(self.tree.columnWidth(0) + 12, 420))
        self.collapse()
        self._apply_filter(self.filter.text())

    def collapse(self) -> None:
        """Close everything but the sections worth seeing without clicking."""
        self.tree.collapseAll()
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setExpanded(item.text(0) in _OPEN_SECTIONS)

    # --- filtering ------------------------------------------------------

    def _apply_filter(self, text: str) -> None:
        """Show only rows matching ``text``, with their parents and children."""
        needle = text.strip().lower()

        def visit(item: QTreeWidgetItem, parent_matches: bool) -> bool:
            own = needle in item.text(0).lower() or needle in item.text(1).lower()
            below = False
            for i in range(item.childCount()):
                below |= visit(item.child(i), parent_matches or own)
            visible = own or below or parent_matches
            item.setHidden(not visible)
            if needle and below:
                item.setExpanded(True)
            return own or below

        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i), False)
        if not needle:
            self.collapse()

    # --- clipboard ------------------------------------------------------

    def copy_selection(self) -> None:
        rows = []
        iterator = QTreeWidgetItemIterator(self.tree)
        while (item := iterator.value()) is not None:
            if item.isSelected():
                value = item.text(1)
                rows.append(f"{item.text(0)}: {value}" if value else item.text(0))
            iterator += 1
        if rows:
            QApplication.clipboard().setText("\n".join(rows))

    def copy_all(self) -> None:
        if self.info is not None:
            QApplication.clipboard().setText(format_info(self.info))


class InspectorWindow(QMainWindow):
    """Main window showing one recording in an :class:`InfoPanel`."""

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self.resize(900, 700)
        self.setAcceptDrops(True)
        self.panel = InfoPanel(_HINT)
        self.setCentralWidget(self.panel)
        self._build_menus()
        self.panel.changed.connect(self._sync)
        self._sync()
        if path is not None:
            self.panel.open(path)

    def _build_menus(self) -> None:
        def action(text: str, slot, shortcut=None) -> QAction:
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(shortcut)
            return act

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(
            action("&Open…", self.choose_file, QKeySequence.StandardKey.Open)
        )
        self._reload_action = action(
            "&Reload", self.panel.reload, QKeySequence.StandardKey.Refresh
        )
        file_menu.addAction(self._reload_action)
        self._edit_action = action(
            "&Edit sidecar…", self.edit_sidecar, QKeySequence("Ctrl+E")
        )
        file_menu.addAction(self._edit_action)
        file_menu.addSeparator()
        file_menu.addAction(action("&Quit", self.close, QKeySequence.StandardKey.Quit))

        edit_menu = self.menuBar().addMenu("&Edit")
        self._copy_action = action(
            "&Copy selected rows",
            self.panel.copy_selection,
            QKeySequence.StandardKey.Copy,
        )
        self._copy_all_action = action(
            "Copy &everything as text",
            self.panel.copy_all,
            QKeySequence("Ctrl+Shift+C"),
        )
        edit_menu.addAction(self._copy_action)
        edit_menu.addAction(self._copy_all_action)

        view_menu = self.menuBar().addMenu("&View")
        self._expand_action = action("&Expand all", self.panel.tree.expandAll)
        self._collapse_action = action("&Collapse to sections", self.panel.collapse)
        view_menu.addAction(self._expand_action)
        view_menu.addAction(self._collapse_action)

    def _sync(self) -> None:
        """Make title, status bar and menus follow what the panel shows."""
        panel = self.panel
        loaded = panel.info is not None
        self.setWindowTitle(
            f"{panel.title} — Sound Inspector" if panel.title else "Sound Inspector"
        )
        if loaded:
            self.statusBar().showMessage(str(panel.path or panel.title))
        elif panel.path is not None:
            self.statusBar().showMessage("Could not open file")
        else:
            self.statusBar().clearMessage()
        for act in (
            self._copy_action,
            self._copy_all_action,
            self._expand_action,
            self._collapse_action,
        ):
            act.setEnabled(loaded)
        self._reload_action.setEnabled(panel.path is not None)
        self._edit_action.setEnabled(panel.path is not None and loaded)

    def choose_file(self) -> None:
        start = str(self.panel.path.parent) if self.panel.path else ""
        name, _ = QFileDialog.getOpenFileName(
            self, "Open audio file or sidecar", start, _FILE_FILTER
        )
        if name:
            self.panel.open(name)

    def edit_sidecar(self) -> None:
        """Open the sidecar editor on what is shown.

        A sidecar is opened as it is; an audio file opens its paired sidecar,
        or a new draft holding that file if it has none.
        """
        if self.panel.path is None:
            return
        from .editor import EditorWindow  # the editor imports this module

        self._editor = EditorWindow(sidecar_for(self.panel.path))
        self._editor.show()

    # --- drag and drop --------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        self.panel.open(event.mimeData().urls()[0].toLocalFile())


def main(argv: Sequence[str] | None = None) -> int:
    """Run the inspector; an optional first argument is the file to show."""
    argv = list(sys.argv if argv is None else argv)
    app = application(argv)
    window = InspectorWindow(argv[1] if len(argv) > 1 else None)
    window.show()
    return app.exec()
