"""Inspector window: everything known about an audio file or sidecar.

Shows the same tree as ``python -m sound info``: shape and timing, channels,
metadata, the files a recording is made of and, for WAVE files, the contents
of every chunk.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt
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

_FILE_FILTER = (
    "Recordings (*.wav *.WAV *.bwf *.rf64 *.flac *.ogg *.mp3 *.aiff *.aif "
    "*.yaml *.yml);;All files (*)"
)
# Sections that are worth seeing without clicking.
_OPEN_SECTIONS = ("Recording", "Channels", "Metadata", "Warnings")
_HINT = "Open an audio file or sidecar with File ▸ Open, or drop one here."


class InspectorWindow(QMainWindow):
    """Main window showing one recording as a tree of properties and values."""

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self._path: Path | None = None
        self._info: Info | None = None
        self.resize(900, 700)
        self.setAcceptDrops(True)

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

        self.message = QLabel(_HINT)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setMargin(24)
        self.message.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self._stack = QStackedWidget()
        self._stack.addWidget(self.message)
        self._stack.addWidget(content)
        self.setCentralWidget(self._stack)

        self._build_menus()
        self._show_message(_HINT)
        if path is not None:
            self.open(path)

    # --- menus ----------------------------------------------------------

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
            "&Reload", self.reload, QKeySequence.StandardKey.Refresh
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
            "&Copy selected rows", self.copy_selection, QKeySequence.StandardKey.Copy
        )
        self._copy_all_action = action(
            "Copy &everything as text", self.copy_all, QKeySequence("Ctrl+Shift+C")
        )
        edit_menu.addAction(self._copy_action)
        edit_menu.addAction(self._copy_all_action)

        view_menu = self.menuBar().addMenu("&View")
        self._expand_action = action("&Expand all", self.tree.expandAll)
        self._collapse_action = action("&Collapse to sections", self._collapse)
        view_menu.addAction(self._expand_action)
        view_menu.addAction(self._collapse_action)

    def _set_loaded(self, loaded: bool) -> None:
        for act in (
            self._copy_action,
            self._copy_all_action,
            self._expand_action,
            self._collapse_action,
        ):
            act.setEnabled(loaded)
        self._reload_action.setEnabled(self._path is not None)
        self._edit_action.setEnabled(self._path is not None and loaded)

    # --- loading --------------------------------------------------------

    @property
    def info(self) -> Info | None:
        """The description currently shown, or ``None``."""
        return self._info

    def choose_file(self) -> None:
        start = str(self._path.parent) if self._path else ""
        name, _ = QFileDialog.getOpenFileName(
            self, "Open audio file or sidecar", start, _FILE_FILTER
        )
        if name:
            self.open(name)

    def open(self, path: str | Path) -> None:
        """Show the audio file or sidecar at ``path``."""
        self._path = Path(path)
        self.setWindowTitle(f"{self._path.name} — Sound Inspector")
        try:
            info = describe_path(self._path)
        except Exception as e:  # anything a broken file can throw
            self._info = None
            self._show_message(f"Could not open {self._path}\n\n{e}")
            self.statusBar().showMessage("Could not open file")
            return
        self._info = info
        self._populate(info)
        self._stack.setCurrentIndex(1)
        self._set_loaded(True)
        self.statusBar().showMessage(str(self._path))

    def reload(self) -> None:
        if self._path is not None:
            self.open(self._path)

    def edit_sidecar(self) -> None:
        """Open the sidecar editor on what is shown.

        A sidecar is opened as it is; an audio file opens its paired sidecar,
        or a new draft holding that file if it has none.
        """
        if self._path is None:
            return
        from .editor import EditorWindow  # the editor imports this module

        target = self._path
        paired = target.with_name(target.stem + SIDECAR_SUFFIX)
        if target.suffix.lower() not in (".yaml", ".yml") and paired.exists():
            target = paired
        self._editor = EditorWindow(target)
        self._editor.show()

    def show_info(self, info: Info, title: str) -> None:
        """Show a description that does not come from a file on disk."""
        self._path = None
        self._info = info
        self.setWindowTitle(f"{title} — Sound Inspector")
        self._populate(info)
        self._stack.setCurrentIndex(1)
        self._set_loaded(True)
        self.statusBar().showMessage(title)

    def _show_message(self, text: str) -> None:
        if self._path is None:
            self.setWindowTitle("Sound Inspector")
        self.message.setText(text)
        self._stack.setCurrentIndex(0)
        self._set_loaded(False)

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
        self._collapse()
        self._apply_filter(self.filter.text())

    def _collapse(self) -> None:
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
            self._collapse()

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
        if self._info is not None:
            QApplication.clipboard().setText(format_info(self._info))

    # --- drag and drop --------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        self.open(event.mimeData().urls()[0].toLocalFile())


def main(argv: Sequence[str] | None = None) -> int:
    """Run the inspector; an optional first argument is the file to show."""
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    window = InspectorWindow(argv[1] if len(argv) > 1 else None)
    window.show()
    return app.exec()
