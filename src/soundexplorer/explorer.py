"""Recordings explorer: browse a folder of recordings, inspect and describe them.

The left side is the folder as a tree that lists only folders, audio files and
sidecars, with duration, channels, sample rate and start time next to each
file. What is selected there is shown on the right, in one tab per thing that
can be done with it: *Browser* is the spectrogram of the recording, which is
in front at first, *Info* the inspector and *Sidecar* the sidecar editor.

Selecting an audio file edits the sidecar paired with it, or starts one;
selecting several audio files starts a sidecar that makes them one recording.

A tab is filled when it is looked at, not when the selection changes, so a tab
that is slow to fill costs nothing while another one is in front.
"""

from __future__ import annotations

import os
import sys
import time
import warnings
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from sound import (
    AUDIO_SUFFIXES,
    arrange_files,
    expand_files,
    format_duration,
    format_rate,
    load_sidecar,
    open_sound,
)

from ._qt import application
from .browser import BrowserPanel
from .editor import EditorPanel, _natural_key
from .inspector import InfoPanel, is_sidecar, sidecar_for

# More files than this are asked about before they are made one recording.
_MANY_FILES = 200
_COLUMNS = ("Name", "Duration", "Channels", "Sample rate", "Start", "Sidecar")
_PATH = Qt.ItemDataRole.UserRole
_KIND = Qt.ItemDataRole.UserRole + 1
_LOADED = Qt.ItemDataRole.UserRole + 2
_FOLDER, _AUDIO, _SIDECAR = "folder", "audio", "sidecar"
_ERROR_COLOR = "#b00020"
_NO_FOLDER = "Open a folder of recordings with File ▸ Open folder, or drop one here."
_INFO_HINT = "Select an audio file or sidecar on the left."
_INFO_SEVERAL = (
    "{} files are selected; select one to see what it holds.\n\n"
    "The Sidecar tab shows audio files that are selected together as one recording."
)
_EDITOR_HINT = (
    "Select a sidecar to edit it, an audio file to edit or start the sidecar "
    "paired with it, or several audio files to describe them as one recording.\n\n"
    "Folders can be made one recording too: select them, or files and folders "
    "together, and choose New recording from selection in the menu of the "
    "right mouse button."
)
_EDITOR_MIXED = (
    "Select one sidecar to edit it, or audio files only to describe them as "
    "one recording."
)
_BROWSER_HINT = "Select an audio file or sidecar on the left to look at its sound."
_BROWSER_SEVERAL = (
    "{} files are selected; select one to look at its sound.\n\n"
    "Files that belong together can be looked at as one recording once a "
    "sidecar describes them."
)
# The browser first: a file that is selected is seen at once.
_BROWSER_TAB, _INFO_TAB, _EDITOR_TAB = 0, 1, 2


class ExplorerWindow(QMainWindow):
    """Main window: a folder tree, and tabs acting on what is selected in it."""

    #: What the program is called in the title of the window.
    program_name = "Recordings Explorer"

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self.root: Path | None = None
        # The selected files, and the selection that each tab was filled for.
        self._selection: tuple[Path, ...] = ()
        self._info_for: tuple[Path, ...] | None = None
        self._editor_for: tuple[Path, ...] | None = None
        # Whether the editor holds what New recording from selection made.
        self._arranged = False
        self._browser_for: tuple[Path, ...] | None = None
        self._unscanned: deque[QTreeWidgetItem] = deque()
        self.resize(1500, 900)
        self.setAcceptDrops(True)

        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(0)
        self._scan_timer.timeout.connect(self._scan_some)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_tree_panel())
        splitter.addWidget(self._build_tabs())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([340, 1160])
        self.setCentralWidget(splitter)

        self._build_menus()
        self.editor.changed.connect(self._sync)
        self.editor.saved.connect(self._on_saved)
        self.info.changed.connect(self._sync)
        self.tabs.currentChanged.connect(self._show_selection)
        self._show_root()
        self._show_selection()
        if path is not None:
            path = Path(path)
            if path.is_dir():
                self.set_root(path)
            else:
                self.set_root(path.parent)
                self.select_path(path)

    # --- building the window --------------------------------------------

    def _build_tree_panel(self) -> QWidget:
        self.location = QLabel()
        self.location.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.location.setWordWrap(True)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(list(_COLUMNS))
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.tree.header()
        header.setStretchLastSection(True)
        for column in range(1, len(_COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setColumnWidth(0, 260)
        self.tree.itemExpanded.connect(self._load_folder)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_menu)

        style = self.style()
        self._icons = {
            _FOLDER: style.standardIcon(QStyle.StandardPixmap.SP_DirIcon),
            _AUDIO: style.standardIcon(QStyle.StandardPixmap.SP_MediaVolume),
            _SIDECAR: style.standardIcon(QStyle.StandardPixmap.SP_FileIcon),
        }

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 0, 6)
        layout.addWidget(self.location)
        layout.addWidget(self.tree, 1)
        return panel

    def _build_tabs(self) -> QWidget:
        self.info = InfoPanel(_INFO_HINT)

        self.editor = EditorPanel()
        self.editor_message = QLabel()
        self.editor_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor_message.setWordWrap(True)
        self.editor_message.setMargin(24)
        self.editor_message.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._editor_stack = QStackedWidget()
        self._editor_stack.addWidget(self.editor_message)
        self._editor_stack.addWidget(self.editor)

        self.tabs = QTabWidget()  # in the order of _BROWSER_TAB and the others
        self.browser = BrowserPanel(_BROWSER_HINT)
        self.browser.saved.connect(self._saved)
        self.tabs.addTab(self.browser, "Browser")
        self.tabs.addTab(self.info, "Info")
        self.tabs.addTab(self._editor_stack, "Sidecar")
        return self.tabs

    def _build_menus(self) -> None:
        def action(text: str, slot, shortcut=None) -> QAction:
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(shortcut)
            return act

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(
            action("&Open folder…", self.choose_root, QKeySequence.StandardKey.Open)
        )
        self._reload_action = action(
            "&Reload", self.reload, QKeySequence.StandardKey.Refresh
        )
        file_menu.addAction(self._reload_action)
        file_menu.addAction(self.browser.save_action)
        file_menu.addAction(self.browser.annotate_action)
        file_menu.addAction(self.browser.raven_action)
        file_menu.addSeparator()
        file_menu.addAction(action("&Quit", self.close, QKeySequence.StandardKey.Quit))

        edit_menu = self.menuBar().addMenu("&Edit")
        self._copy_action = action(
            "&Copy selected info rows",
            self.info.copy_selection,
            QKeySequence.StandardKey.Copy,
        )
        self._copy_all_action = action(
            "Copy all info as &text", self.info.copy_all, QKeySequence("Ctrl+Shift+C")
        )
        edit_menu.addActions([self._copy_action, self._copy_all_action])

        # The editor's own actions are not used: these are only available
        # while the editor is what the user is looking at.
        sidecar_menu = self.menuBar().addMenu("&Sidecar")
        self._new_recording_action = action(
            "&New recording from selection",
            self.new_recording,
            QKeySequence("Ctrl+Shift+N"),
        )
        self._new_recording_action.setToolTip(
            "Describe the selected audio files, and those in the selected "
            "folders, as one recording.\nFiles that were recorded at the same "
            "time become its channels; the others follow each other."
        )
        sidecar_menu.setToolTipsVisible(True)
        sidecar_menu.addAction(self._new_recording_action)
        sidecar_menu.addSeparator()
        self._save_action = action(
            "&Save", self.editor.save, QKeySequence.StandardKey.Save
        )
        self._save_as_action = action(
            "Save &as…", self.editor.choose_save_path, QKeySequence.StandardKey.SaveAs
        )
        self._inspect_action = action(
            "&Inspect unsaved result",
            self.editor.inspect_result,
            QKeySequence("Ctrl+I"),
        )
        sidecar_menu.addActions([self._save_action, self._save_as_action])
        sidecar_menu.addSeparator()
        sidecar_menu.addAction(self._inspect_action)

    def _sync(self) -> None:
        """Make menus and the tab title follow what the tabs show."""
        tab = self.tabs.currentIndex()
        info = tab == _INFO_TAB and self.info.info is not None
        self._copy_action.setEnabled(info)
        self._copy_all_action.setEnabled(info)
        editing = tab == _EDITOR_TAB and self._editor_stack.currentIndex() == 1
        for act in (self._save_action, self._save_as_action, self._inspect_action):
            act.setEnabled(editing and self.editor.valid)
        self.tabs.setTabText(
            _EDITOR_TAB, "Sidecar *" if self.editor.dirty else "Sidecar"
        )
        self._reload_action.setEnabled(self.root is not None)
        self._new_recording_action.setEnabled(bool(self.selected_sources()))

    # --- the folder -----------------------------------------------------

    def choose_root(self) -> None:
        name = QFileDialog.getExistingDirectory(
            self, "Open a folder of recordings", str(self.root or "")
        )
        if name:
            self.set_root(name)

    def set_root(self, path: str | Path) -> bool:
        """Show the folder at ``path``; returns whether that was done.

        It is not when ``path`` is not a folder, or when the user wants to
        keep unsaved changes to a sidecar.
        """
        path = Path(path).resolve()
        if not path.is_dir():
            self.statusBar().showMessage(f"Not a folder: {path}", 8000)
            return False
        if not self.editor.confirm_discard():
            return False
        self.editor.start_draft()
        self.root = path
        self._show_root()
        self._fill_tree(expanded=(), selected=())
        self._selection_changed_to(())
        return True

    def _show_root(self) -> None:
        if self.root is None:
            self.location.setText(_NO_FOLDER)
            self.setWindowTitle(self.program_name)
        else:
            self.location.setText(str(self.root))
            self.setWindowTitle(f"{self.root.name or self.root} — {self.program_name}")

    def _saved(self, path: Path) -> None:
        """List a file that the browser wrote, if it is in the folder."""
        if self.root is not None and path.resolve().is_relative_to(self.root.resolve()):
            self.reload()

    def reload(self) -> None:
        """Read the folder again, keeping what is open and selected.

        The tabs are filled again too, except for a sidecar with unsaved
        changes.
        """
        if self.root is None:
            return
        expanded = []
        iterator = QTreeWidgetItemIterator(self.tree)
        while (item := iterator.value()) is not None:
            if item.isExpanded():
                expanded.append(Path(item.data(0, _PATH)))
            iterator += 1
        self._fill_tree(expanded, self._selection)
        self._info_for = None
        if not self.editor.dirty:
            self._editor_for = None
        selection = self.selected_paths()
        if selection != self._selection and not self.editor.dirty:
            self._selection = selection  # selected files are gone
        self._show_selection()

    def _fill_tree(self, expanded: Sequence[Path], selected: Sequence[Path]) -> None:
        """Rebuild the tree with these folders open and these files selected."""
        assert self.root is not None
        blocker = QSignalBlocker(self.tree)
        self._unscanned.clear()
        self.tree.clear()
        self._populate(self.tree.invisibleRootItem(), self.root)
        for folder in expanded:  # parents come before their children
            self._find(folder, reveal=True)
        for path in selected:
            if (item := self._find(path, reveal=True)) is not None:
                item.setSelected(True)
        del blocker

    def _populate(self, parent: QTreeWidgetItem, directory: Path) -> None:
        """Add the folders, audio files and sidecars in ``directory``."""
        folders, files = [], []
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    if entry.name.startswith("."):
                        continue
                    if entry.is_dir():
                        folders.append(path)
                    elif path.suffix.lower() in AUDIO_SUFFIXES or is_sidecar(path):
                        files.append(path)
        except OSError as e:
            item = QTreeWidgetItem(parent, [f"cannot be read: {e.strerror or e}"])
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            return

        # Which sidecars in this folder describe which of its files.
        members: dict[Path, list[Path]] = {}
        described: dict[Path, list[str]] = {}
        for path in files:
            if is_sidecar(path):
                try:
                    sidecar = load_sidecar(path)
                except Exception:  # the row will say what is wrong with it
                    continue
                members[path] = [
                    (path.parent / name).resolve()
                    for segment in sidecar.segments
                    for name in segment.files
                ]
                for member in members[path]:
                    described.setdefault(member, []).append(path.name)

        for path in sorted(folders, key=_natural_key):
            item = self._item(parent, path, _FOLDER)
            item.setChildIndicatorPolicy(
                QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
            )
        for path in sorted(files, key=_natural_key):
            if is_sidecar(path):
                item = self._item(parent, path, _SIDECAR)
                if path in members:
                    count = len(members[path])
                    item.setText(5, f"{count} file{'' if count == 1 else 's'}")
            else:
                item = self._item(parent, path, _AUDIO)
                item.setText(5, ", ".join(described.get(path.resolve(), [])))
            self._unscanned.append(item)
        if self._unscanned:
            self._scan_timer.start()

    def _item(self, parent: QTreeWidgetItem, path: Path, kind: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [path.name])
        item.setData(0, _PATH, str(path))
        item.setData(0, _KIND, kind)
        item.setIcon(0, self._icons[kind])
        item.setToolTip(0, str(path))
        return item

    def _load_folder(self, item: QTreeWidgetItem) -> None:
        """Fill a folder's row with its contents, the first time it is opened."""
        if item.data(0, _KIND) != _FOLDER or item.data(0, _LOADED):
            return
        item.setData(0, _LOADED, True)
        self._populate(item, Path(item.data(0, _PATH)))
        item.setChildIndicatorPolicy(
            QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless
        )

    def _find(self, path: Path, *, reveal: bool = False) -> QTreeWidgetItem | None:
        """The row of ``path``, or ``None`` if the tree does not hold it.

        With ``reveal`` the folders on the way are opened, and ``path`` too if
        it is a folder; without it only rows that exist already are found.
        """
        if self.root is None or not path.is_relative_to(self.root):
            return None
        item = self.tree.invisibleRootItem()
        current = self.root
        for part in path.relative_to(self.root).parts:
            current = current / part
            for i in range(item.childCount()):
                if item.child(i).data(0, _PATH) == str(current):
                    item = item.child(i)
                    break
            else:
                return None
            if reveal and item.data(0, _KIND) == _FOLDER:
                self._load_folder(item)
                item.setExpanded(True)
        return item

    # --- what the rows say about their files ----------------------------

    def _scan_some(self) -> None:
        """Describe files for a moment, then let the window react again."""
        deadline = time.monotonic() + 0.02
        while self._unscanned and time.monotonic() < deadline:
            self._scan(self._unscanned.popleft())
        if not self._unscanned:
            self._scan_timer.stop()

    def finish_scan(self) -> None:
        """Describe every file that is listed but not described yet."""
        while self._unscanned:
            self._scan(self._unscanned.popleft())
        self._scan_timer.stop()

    def _scan(self, item: QTreeWidgetItem) -> None:
        path = Path(item.data(0, _PATH))
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with open_sound(path) as sound:
                    start = sound.start_datetime
                    cells = [
                        format_duration(sound.nframes / sound.samplerate),
                        str(sound.nchannels),
                        format_rate(sound.samplerate),
                        start.strftime("%Y-%m-%d %H:%M:%S") if start else "",
                    ]
        except Exception as e:  # anything a broken file can throw
            item.setText(1, "cannot be read")
            item.setForeground(1, QBrush(QColor(_ERROR_COLOR)))
            item.setToolTip(1, str(e))
            return
        for column, text in enumerate(cells, start=1):
            item.setText(column, text)
        for column in (1, 2, 3):
            item.setTextAlignment(
                column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )

    # --- the selection --------------------------------------------------

    def selected_paths(self) -> tuple[Path, ...]:
        """The selected audio files and sidecars, in natural name order."""
        paths = [
            Path(item.data(0, _PATH))
            for item in self.tree.selectedItems()
            if item.data(0, _KIND) in (_AUDIO, _SIDECAR)
        ]
        return tuple(sorted(paths, key=lambda p: (p.parent, _natural_key(p))))

    def selected_sources(self) -> tuple[Path, ...]:
        """What a new recording can be made of: selected audio files and folders.

        Nothing if a sidecar is selected too: that is a recording already.
        """
        items = self.tree.selectedItems()
        if any(item.data(0, _KIND) == _SIDECAR for item in items):
            return ()
        return tuple(
            Path(item.data(0, _PATH))
            for item in items
            if item.data(0, _KIND) in (_AUDIO, _FOLDER)
        )

    def _show_tree_menu(self, position) -> None:
        if self.tree.itemAt(position) is None:
            return
        menu = QMenu(self.tree)
        menu.setToolTipsVisible(True)
        menu.addAction(self._new_recording_action)
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def new_recording(self) -> bool:
        """Start a sidecar for what is selected, folders included.

        The audio files that are selected, and those in the selected folders
        and the folders in them, are arranged as :func:`sound.arrange_files`
        does it and shown in the Sidecar tab, to look at, change and save.
        Returns whether there is such a draft now.
        """
        sources = self.selected_sources()
        if not sources:
            return False
        try:
            files = expand_files(sources)
        except OSError as e:
            self.statusBar().showMessage(f"⚠ {e}", 8000)
            return False
        if not files:
            self.statusBar().showMessage(
                "There are no audio files in what is selected.", 8000
            )
            return False
        if len(files) > _MANY_FILES:
            answer = QMessageBox.question(
                self,
                "New recording from selection",
                f"What is selected holds {len(files)} audio files.\n\n"
                "Describe them all as one recording?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        if not self.editor.confirm_discard():
            return False
        self.editor.start_draft(segments=arrange_files(files))
        self._arranged = True
        self._editor_for = self._selection  # not to be filled again
        self._editor_stack.setCurrentIndex(1)
        self.tabs.setCurrentIndex(_EDITOR_TAB)
        segments = len(self.editor.segments)
        self.statusBar().showMessage(
            f"{len(files)} files in {segments} segment{'' if segments == 1 else 's'}"
            "; not saved yet"
        )
        self._sync()
        return True

    def select_path(self, path: str | Path) -> bool:
        """Select the file at ``path``; returns whether the folder holds it."""
        item = self._find(Path(path).resolve(), reveal=True)
        if item is None:
            return False
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)
        return True

    def _select(self, paths: Sequence[Path]) -> None:
        """Select the rows of ``paths`` without acting on it."""
        blocker = QSignalBlocker(self.tree)
        self.tree.clearSelection()
        for path in paths:
            if (item := self._find(path, reveal=True)) is not None:
                item.setSelected(True)
        del blocker

    def _on_selection_changed(self) -> None:
        selection = self.selected_paths()
        # What was made of folders goes when other folders are selected.
        if selection == self._selection and not self._arranged:
            self._sync()
            return
        if not self.editor.confirm_discard():
            self._select(self._selection)
            return
        self.editor.start_draft()  # drops the changes, if there were any
        self._selection_changed_to(selection)

    def _selection_changed_to(self, selection: tuple[Path, ...]) -> None:
        self._selection = selection
        self._arranged = False
        self._info_for = None
        self._editor_for = None
        if self._browser_for is not None:
            self._browser_for = None
            self.browser.show_message(_BROWSER_HINT)  # lets go of the files
        if len(selection) == 1:
            self.statusBar().showMessage(str(selection[0]))
        elif selection:
            self.statusBar().showMessage(f"{len(selection)} files selected")
        else:
            self.statusBar().clearMessage()
        self._show_selection()

    def _show_selection(self) -> None:
        """Fill the tab that is in front, unless it shows the selection already."""
        if self.tabs.currentIndex() == _INFO_TAB:
            if self._info_for != self._selection:
                self._info_for = self._selection
                self._fill_info(self._selection)
        elif self.tabs.currentIndex() == _BROWSER_TAB:
            if self._browser_for != self._selection:
                self._browser_for = self._selection
                self._fill_browser(self._selection)
        elif self._editor_for != self._selection:
            self._editor_for = self._selection
            self._fill_editor(self._selection)
        self._sync()

    def _fill_info(self, selection: tuple[Path, ...]) -> None:
        if len(selection) == 1:
            self.info.open(selection[0])
        elif selection:
            self.info.show_message(_INFO_SEVERAL.format(len(selection)))
        else:
            self.info.show_message(_INFO_HINT)

    def _fill_browser(self, selection: tuple[Path, ...]) -> None:
        if len(selection) == 1:
            self.browser.open(selection[0])
        elif selection:
            self.browser.show_message(_BROWSER_SEVERAL.format(len(selection)))
        else:
            self.browser.show_message(_BROWSER_HINT)

    def _fill_editor(self, selection: tuple[Path, ...]) -> None:
        message = ""
        if not selection:
            message = _EDITOR_HINT
        elif len(selection) == 1:
            target = sidecar_for(selection[0])
            if not is_sidecar(target):
                self.editor.start_draft([target])
            elif not self.editor.open_sidecar(target):
                message = self.editor.result.text().removeprefix("⚠ ")
        elif any(is_sidecar(path) for path in selection):
            message = _EDITOR_MIXED
        else:
            self.editor.start_draft(segments=arrange_files(selection))
        if message:
            self.editor.start_draft()
            self.editor_message.setText(message)
        self._editor_stack.setCurrentIndex(0 if message else 1)

    def _on_saved(self, path: Path) -> None:
        """Show the sidecar that the editor just wrote."""
        self.statusBar().showMessage(f"Saved {path}", 5000)
        path = path.resolve()
        selection = self._selection
        if not (len(selection) == 1 and sidecar_for(selection[0]) == path):
            # A new sidecar for several files, or one saved under another
            # name: that is what is being edited now.
            selection = (path,)
        if self._browser_for == selection:
            # The recording that the browser shows is described otherwise
            # now: other names or calibration of channels, or other files.
            self.browser.reload()
        self._selection = selection
        self._arranged = False
        self.reload()

    # --- closing, drag and drop -----------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.editor.confirm_discard():
            self.browser.show_message(_BROWSER_HINT)  # ends its reading
            event.accept()
        else:
            event.ignore()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        """Show a dropped folder, or a dropped file in its folder."""
        path = Path(event.mimeData().urls()[0].toLocalFile())
        if path.is_dir():
            self.set_root(path)
        elif self.select_path(path) or self.set_root(path.parent):
            self.select_path(path)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the explorer on a folder, or on the folder of a file.

    Without an argument the folder that was open last time is shown again.
    """
    argv = list(sys.argv if argv is None else argv)
    app = application(argv)
    settings = QSettings("sound", "explorer")
    path = argv[1] if len(argv) > 1 else settings.value("root")
    window = ExplorerWindow(path if path and Path(path).exists() else None)
    window.browser.restore(QSettings("sound", "browser"))
    window.show()
    status = app.exec()
    if window.root is not None:
        settings.setValue("root", str(window.root))
    return status
