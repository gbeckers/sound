"""Sidecar editor: group audio files into one recording and describe it.

:class:`EditorPanel` edits a draft of a sidecar; :class:`EditorWindow` is that
panel as a window of its own. The upper half arranges audio files
into segments (files in one segment are simultaneous and their channels are
stacked; segments follow each other in time). The lower half holds what the
sidecar overrides: sample rate, start time, time zone, channel descriptions
and descriptive metadata. A line at the bottom continuously says what the
draft amounts to, or what is wrong with it.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import re
import sys
import zoneinfo
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sound import AudioFile, Channel, Segment, Sidecar, load_sidecar, save_sidecar
from sound._info import describe, format_duration
from sound._sidecar import (
    TIMING_CONTIGUOUS,
    TIMING_EMBEDDED,
    _import_yaml,
    _strict_loader,
    default_sidecar_path,
    relative_file_name,
    sound_from_sidecar,
)

from ._qt import application
from .inspector import InspectorWindow, is_sidecar

_AUDIO_FILTER = (
    "Audio files (*.wav *.WAV *.bwf *.rf64 *.flac *.ogg *.mp3 *.aiff *.aif);;"
    "All files (*)"
)
_SIDECAR_FILTER = "Sidecars (*.yaml *.yml);;All files (*)"
_TEXT_METADATA = ("recordist", "description", "recorder", "technique", "copyright")
_LOCATION_NUMBERS = ("latitude", "longitude", "elevation")
_COLUMNS = ("Segment / file", "Start", "Duration", "Channels", "Time in file")


@dataclass
class _SegmentDraft:
    """One segment being edited: absolute file paths and the start as typed."""

    files: list[Path]
    start: str = ""


@dataclass(frozen=True)
class _FileFacts:
    """What the segment list shows about one audio file."""

    nframes: int = 0
    nchannels: int = 0
    samplerate: float = 0.0
    start: dt.datetime | None = None
    error: str = ""


@dataclass
class _Draft:
    """Everything the panel edits that is not held in a form widget."""

    segments: list[_SegmentDraft] = field(default_factory=list)


def _natural_key(path: Path) -> list[Any]:
    """Sort key that puts ``rec2`` before ``rec10``."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", path.name)
    ]


class EditorPanel(QWidget):
    """Edits one sidecar; a widget for any window.

    The window around it gets its menu entries from the ``*_action``
    attributes, and follows :attr:`changed` (:attr:`title`, :attr:`dirty` or
    :attr:`valid` may be different now) and :attr:`saved` (the draft was
    written to that path).
    """

    changed = Signal()
    saved = Signal(Path)

    def __init__(
        self, path: str | Path | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._path: Path | None = None
        self._draft = _Draft()
        self._facts: dict[Path, _FileFacts] = {}
        self._dirty = False
        self._loading = False
        self._valid = False
        self._inspector: InspectorWindow | None = None

        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(250)
        self._check_timer.timeout.connect(self.check)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._build_segments_panel())
        splitter.addWidget(self._build_tabs())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.result.setMargin(6)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.result)

        self._build_actions()
        self._set_dirty(False)
        self._refresh()
        if path is not None:
            path = Path(path)
            if is_sidecar(path):
                self.open_sidecar(path)
            else:
                self.start_draft([path])

    # --- building the panel ---------------------------------------------

    def _build_segments_panel(self) -> QWidget:
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(list(_COLUMNS))
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemSelectionChanged.connect(self._update_buttons)

        def button(text: str, slot, tip: str) -> QPushButton:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            return b

        self._add_button = button(
            "Add files…", self.choose_files, "Add audio files, one segment each"
        )
        self._remove_button = button(
            "Remove",
            lambda: self.remove(self.selected_rows()),
            "Remove the selected segments",
        )
        self._up_button = button(
            "Move up",
            lambda: self._move_selected(-1),
            "Move the selected segment earlier",
        )
        self._down_button = button(
            "Move down",
            lambda: self._move_selected(1),
            "Move the selected segment later",
        )
        self._stack_button = button(
            "Stack as channels",
            lambda: self.stack(self.selected_rows()),
            "Combine the selected segments into one whose files are simultaneous",
        )
        self._unstack_button = button(
            "Unstack",
            lambda: self.unstack(self.selected_rows()),
            "Split the selected segments into one segment per file",
        )
        self._sort_name_button = button(
            "Sort by name", self.sort_by_name, "Order segments by file name"
        )
        self._sort_time_button = button(
            "Sort by time in file",
            self.sort_by_time,
            "Order segments by the timestamp embedded in their first file",
        )
        buttons = QHBoxLayout()
        for b in (
            self._add_button,
            self._remove_button,
            self._up_button,
            self._down_button,
            self._stack_button,
            self._unstack_button,
            self._sort_name_button,
            self._sort_time_button,
        ):
            buttons.addWidget(b)
        buttons.addStretch(1)

        self.timing = QComboBox()
        self.timing.addItem("One directly after the other", TIMING_CONTIGUOUS)
        self.timing.addItem("By the time in each file (gaps allowed)", TIMING_EMBEDDED)
        self.timing.currentIndexChanged.connect(self._changed)
        self.fill = QLineEdit()
        self.fill.setPlaceholderText("none: reading a gap is an error")
        self.fill.setToolTip("Value returned for frames in a gap, e.g. 0 or nan")
        self.fill.setFixedWidth(260)
        self.fill.textChanged.connect(self._changed)
        placement = QHBoxLayout()
        placement.addWidget(QLabel("Segments follow:"))
        placement.addWidget(self.timing)
        placement.addSpacing(16)
        placement.addWidget(QLabel("Fill gaps with:"))
        placement.addWidget(self.fill)
        placement.addStretch(1)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tree, 1)
        layout.addLayout(buttons)
        layout.addLayout(placement)
        return panel

    def _build_tabs(self) -> QWidget:
        tabs = QTabWidget()

        # Overrides
        self.samplerate = QLineEdit()
        self.samplerate.setToolTip("Replaces the sample rate in the file headers")
        self.start = QLineEdit()
        self.start.setToolTip(
            "Time of the first frame, e.g. 2025-05-03T04:12:10.250+02:00. "
            "Without an offset it is read in the time zone below."
        )
        self.timezone = QComboBox()
        self.timezone.setEditable(True)
        self.timezone.addItem("")
        self.timezone.addItems(sorted(zoneinfo.available_timezones()))
        self.timezone.setToolTip(
            "Applied to times without an offset, in files and in this sidecar. "
            "Empty means UTC."
        )
        overrides = QWidget()
        form = QFormLayout(overrides)
        form.addRow("Sample rate (Hz):", self.samplerate)
        form.addRow("Start of recording:", self.start)
        form.addRow("Time zone:", self.timezone)
        self.samplerate.textChanged.connect(self._changed)
        self.start.textChanged.connect(self._changed)
        self.timezone.currentTextChanged.connect(self._changed)
        tabs.addTab(overrides, "Overrides")

        # Channels
        self.channels = QTableWidget(0, 3)
        self.channels.setHorizontalHeaderLabels(["Name", "Scale", "Unit"])
        self.channels.horizontalHeader().setStretchLastSection(True)
        self.channels.setColumnWidth(0, 260)
        self.channels.setToolTip(
            "Scale converts a full-scale-normalized sample to a value in Unit"
        )
        self.channels.itemChanged.connect(self._changed)
        tabs.addTab(self.channels, "Channels")

        # Metadata
        self._metadata: dict[str, QLineEdit] = {}
        metadata = QWidget()
        form = QFormLayout(metadata)
        for key in _TEXT_METADATA:
            self._metadata[key] = QLineEdit()
            form.addRow(f"{key.capitalize()}:", self._metadata[key])
        self._metadata["microphones"] = QLineEdit()
        self._metadata["microphones"].setPlaceholderText("separate with commas")
        form.insertRow(3, "Microphones:", self._metadata["microphones"])
        self.notes = QPlainTextEdit()
        self.notes.setMaximumHeight(90)
        form.addRow("Notes:", self.notes)
        location = QGroupBox("Location")
        location_form = QFormLayout(location)
        self._location: dict[str, QLineEdit] = {}
        for key in ("description", *_LOCATION_NUMBERS):
            self._location[key] = QLineEdit()
            unit = {"latitude": " (°N)", "longitude": " (°E)", "elevation": " (m)"}
            location_form.addRow(
                f"{key.capitalize()}{unit.get(key, '')}:", self._location[key]
            )
        form.addRow(location)
        for edit in (*self._metadata.values(), *self._location.values()):
            edit.textChanged.connect(self._changed)
        self.notes.textChanged.connect(self._changed)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(metadata)
        tabs.addTab(scroll, "Metadata")

        # Free-form metadata
        self.usermetadata = QPlainTextEdit()
        self.usermetadata.setPlaceholderText(
            "Anything else, as YAML, for example:\n\nexperiment: playback-07\ntrial: 3"
        )
        self.usermetadata.textChanged.connect(self._changed)
        tabs.addTab(self.usermetadata, "Your own fields")
        return tabs

    def _build_actions(self) -> None:
        def action(text: str, slot, shortcut=None) -> QAction:
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(shortcut)
            return act

        self.new_action = action("&New", self.new, QKeySequence.StandardKey.New)
        self.open_action = action(
            "&Open sidecar…", self.choose_sidecar, QKeySequence.StandardKey.Open
        )
        self.save_action = action("&Save", self.save, QKeySequence.StandardKey.Save)
        self.save_as_action = action(
            "Save &as…", self.choose_save_path, QKeySequence.StandardKey.SaveAs
        )
        self.inspect_action = action(
            "&Inspect result", self.inspect_result, QKeySequence("Ctrl+I")
        )

    # --- the draft: segments --------------------------------------------

    @property
    def segments(self) -> list[list[Path]]:
        """The files of each segment, in order."""
        return [list(s.files) for s in self._draft.segments]

    def selected_rows(self) -> list[int]:
        """Indices of the segments that are selected, directly or by a file."""
        rows = set()
        for item in self.tree.selectedItems():
            top = item.parent() or item
            rows.add(self.tree.indexOfTopLevelItem(top))
        return sorted(rows)

    def choose_files(self) -> None:
        start = str(self._directory()) if self._directory() else ""
        names, _ = QFileDialog.getOpenFileNames(
            self, "Add audio files", start, _AUDIO_FILTER
        )
        if names:
            self.add_files(names)

    def start_draft(
        self,
        paths: Sequence[str | Path] = (),
        *,
        segments: Sequence[Sequence[str | Path]] = (),
    ) -> None:
        """Drop what is being edited for a new sidecar holding ``paths``.

        ``segments`` are files that are arranged already: each a list of
        files that were recorded at the same time.
        """
        self._path = None
        self._load(None)
        if paths:
            self.add_files(paths)
        if segments:
            self._draft.segments.extend(
                _SegmentDraft([Path(f).resolve() for f in files]) for files in segments
            )
            self._segments_changed()
        if paths or segments:
            self._set_dirty(False)

    def add_files(self, paths: Sequence[str | Path]) -> None:
        """Append each file as a segment of its own, in natural name order."""
        new = sorted((Path(p).resolve() for p in paths), key=_natural_key)
        self._draft.segments.extend(_SegmentDraft([p]) for p in new)
        self._segments_changed()

    def remove(self, rows: Sequence[int]) -> None:
        for row in sorted(rows, reverse=True):
            del self._draft.segments[row]
        self._segments_changed()

    def move(self, row: int, delta: int) -> int:
        """Move a segment ``delta`` places; returns its new index."""
        target = max(0, min(len(self._draft.segments) - 1, row + delta))
        if target != row:
            self._draft.segments.insert(target, self._draft.segments.pop(row))
            self._segments_changed()
        return target

    def _move_selected(self, delta: int) -> None:
        rows = self.selected_rows()
        if len(rows) == 1:
            target = self.move(rows[0], delta)
            self.tree.setCurrentItem(self.tree.topLevelItem(target))

    def stack(self, rows: Sequence[int]) -> None:
        """Combine segments into one whose files are simultaneous."""
        rows = sorted(rows)
        if len(rows) < 2:
            return
        merged = _SegmentDraft(
            [f for row in rows for f in self._draft.segments[row].files],
            self._draft.segments[rows[0]].start,
        )
        for row in reversed(rows):
            del self._draft.segments[row]
        self._draft.segments.insert(rows[0], merged)
        self._segments_changed()

    def unstack(self, rows: Sequence[int]) -> None:
        """Split segments into one segment per file."""
        for row in sorted(rows, reverse=True):
            segment = self._draft.segments[row]
            if len(segment.files) > 1:
                self._draft.segments[row : row + 1] = [
                    _SegmentDraft([f], segment.start if i == 0 else "")
                    for i, f in enumerate(segment.files)
                ]
        self._segments_changed()

    def sort_by_name(self) -> None:
        self._draft.segments.sort(key=lambda s: _natural_key(s.files[0]))
        self._segments_changed()

    def sort_by_time(self) -> None:
        """Order by the time embedded in each first file; files without go last."""
        latest = dt.datetime.max
        self._draft.segments.sort(
            key=lambda s: self._file_facts(s.files[0]).start or latest
        )
        self._segments_changed()

    def set_segment_start(self, row: int, text: str) -> None:
        self._draft.segments[row].start = text.strip()
        self._segments_changed()

    def _segments_changed(self) -> None:
        self._set_dirty(True)
        self._refresh()

    # --- showing the draft ----------------------------------------------

    def _file_facts(self, path: Path) -> _FileFacts:
        if path not in self._facts:
            try:
                with AudioFile(path) as af:
                    # Shown as the file states it, without a time zone.
                    start = af.start_datetime
                    self._facts[path] = _FileFacts(
                        af.nframes,
                        af.nchannels,
                        af.samplerate,
                        start.replace(tzinfo=None) if start else None,
                    )
            except Exception as e:  # anything a broken file can throw
                self._facts[path] = _FileFacts(error=str(e))
        return self._facts[path]

    def _file_cells(self, path: Path) -> list[str]:
        facts = self._file_facts(path)
        if facts.error:
            return ["", "cannot be read", "", facts.error]
        return [
            "",
            format_duration(facts.nframes / facts.samplerate),
            str(facts.nchannels),
            facts.start.isoformat(sep=" ") if facts.start else "none",
        ]

    def _refresh(self) -> None:
        """Rebuild the segment list and the channel table from the draft."""
        selected = self.selected_rows()
        self._loading = True
        self.tree.clear()
        for i, segment in enumerate(self._draft.segments):
            if len(segment.files) == 1:
                cells = self._file_cells(segment.files[0])
                item = QTreeWidgetItem(
                    [segment.files[0].name, segment.start, *cells[1:]]
                )
            else:
                facts = [self._file_facts(f) for f in segment.files]
                item = QTreeWidgetItem(
                    [
                        f"{len(segment.files)} files stacked",
                        segment.start,
                        "",
                        str(sum(f.nchannels for f in facts)),
                        "",
                    ]
                )
                for f in segment.files:
                    child = QTreeWidgetItem([f.name, *self._file_cells(f)])
                    child.setFlags(child.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    child.setToolTip(0, str(f))
                    item.addChild(child)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(0, str(segment.files[0]))
            item.setToolTip(
                1,
                "Double-click to give this segment its own start time; "
                "empty lets its position follow from the setting below.",
            )
            self.tree.addTopLevelItem(item)
            item.setExpanded(True)
            if i in selected:
                item.setSelected(True)
        for column in range(len(_COLUMNS)):
            self.tree.resizeColumnToContents(column)
        self.tree.setColumnWidth(1, max(self.tree.columnWidth(1), 230))
        self._resize_channel_table()
        self._loading = False
        self._update_buttons()
        self._check_timer.start()

    def _resize_channel_table(self) -> None:
        count = 0
        if self._draft.segments:
            count = sum(
                self._file_facts(f).nchannels for f in self._draft.segments[0].files
            )
        self.channels.setRowCount(count)
        self.channels.setVerticalHeaderLabels([str(i) for i in range(count)])
        for row in range(count):
            for column in range(3):
                if self.channels.item(row, column) is None:
                    self.channels.setItem(row, column, QTableWidgetItem(""))
            self.channels.item(row, 0).setToolTip(f"Default name: ch{row}")

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._loading:
            return
        row = self.tree.indexOfTopLevelItem(item)
        if row >= 0 and column == 1:
            self.set_segment_start(row, item.text(1))
        else:
            self._refresh()  # undo an edit of a cell that is not editable

    def _update_buttons(self) -> None:
        rows = self.selected_rows()
        count = len(self._draft.segments)
        self._remove_button.setEnabled(bool(rows))
        self._up_button.setEnabled(len(rows) == 1 and rows[0] > 0)
        self._down_button.setEnabled(len(rows) == 1 and rows[0] < count - 1)
        self._stack_button.setEnabled(len(rows) > 1)
        self._unstack_button.setEnabled(
            any(len(self._draft.segments[r].files) > 1 for r in rows)
        )
        self._sort_name_button.setEnabled(count > 1)
        self._sort_time_button.setEnabled(count > 1)

    # --- the draft: form fields -----------------------------------------

    def _changed(self, *_: object) -> None:
        if self._loading:
            return
        self._set_dirty(True)
        self._check_timer.start()

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty
        self.changed.emit()

    @property
    def path(self) -> Path | None:
        """The sidecar file being edited; ``None`` for one not saved yet."""
        return self._path

    @property
    def valid(self) -> bool:
        """Whether the draft, as last checked, describes a recording."""
        return self._valid

    @property
    def dirty(self) -> bool:
        """Whether there are changes that are not saved."""
        return self._dirty

    @property
    def title(self) -> str:
        """Name of what is being edited."""
        return self._path.name if self._path else "New sidecar"

    def _directory(self) -> Path | None:
        if self._path is not None:
            return self._path.parent
        if self._draft.segments:
            return self._draft.segments[0].files[0].parent
        return None

    @staticmethod
    def _number(name: str, text: str) -> float | None:
        text = text.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            raise ValueError(f"{name} must be a number; got {text!r}") from None

    @staticmethod
    def _datetime(name: str, text: str) -> dt.datetime | None:
        text = text.strip()
        if not text:
            return None
        try:
            return dt.datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(
                f"{name} must be a date and time such as "
                f"2025-05-03T04:12:10+02:00; got {text!r}"
            ) from None

    def _channel_descriptions(self) -> tuple[Channel, ...] | None:
        rows = []
        for row in range(self.channels.rowCount()):
            name, scale, unit = (
                self.channels.item(row, column).text().strip() for column in range(3)
            )
            rows.append((name, self._number(f"Scale of channel {row}", scale), unit))
        if not any(name or scale is not None or unit for name, scale, unit in rows):
            return None
        return tuple(
            Channel(name or f"ch{i}", scale, unit or None)
            for i, (name, scale, unit) in enumerate(rows)
        )

    def _descriptive_metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {}
        for key in _TEXT_METADATA:
            if text := self._metadata[key].text().strip():
                metadata[key] = text
        microphones = [
            m.strip()
            for m in self._metadata["microphones"].text().split(",")
            if m.strip()
        ]
        if microphones:
            metadata["microphones"] = microphones
        if notes := self.notes.toPlainText().strip():
            metadata["notes"] = notes
        location: dict[str, Any] = {}
        if text := self._location["description"].text().strip():
            location["description"] = text
        for key in _LOCATION_NUMBERS:
            value = self._number(f"Location {key}", self._location[key].text())
            if value is not None:
                location[key] = value
        if location:
            metadata["location"] = location
        return metadata

    def _user_metadata(self) -> dict[str, Any]:
        text = self.usermetadata.toPlainText()
        if not text.strip():
            return {}
        yaml = _import_yaml()
        try:
            data = yaml.load(text, Loader=_strict_loader())
        except yaml.YAMLError as e:
            raise ValueError(f"Your own fields are not valid YAML: {e}") from None
        if not isinstance(data, dict):
            raise ValueError("Your own fields must be `name: value` lines")
        return data

    def sidecar(self, path: str | Path | None = None) -> Sidecar:
        """The draft as a :class:`~sound.Sidecar`.

        File names are absolute, or relative to the sidecar at ``path`` when
        that is given. Raises ``ValueError`` naming the first invalid field.
        """
        if not self._draft.segments:
            raise ValueError("Add at least one audio file.")

        def name(file: Path) -> str:
            return str(file) if path is None else relative_file_name(file, path)

        fill = self._number("Fill value", self.fill.text())
        return Sidecar(
            segments=tuple(
                Segment(
                    tuple(name(f) for f in s.files),
                    self._datetime(f"Start of segment {i}", s.start),
                )
                for i, s in enumerate(self._draft.segments)
            ),
            timing=self.timing.currentData(),
            fill=fill,
            samplerate=self._number("Sample rate", self.samplerate.text()),
            start=self._datetime("Start of recording", self.start.text()),
            timezone=self.timezone.currentText().strip() or None,
            channels=self._channel_descriptions(),
            metadata=self._descriptive_metadata(),
            usermetadata=self._user_metadata(),
        )

    # --- checking the draft ---------------------------------------------

    def check(self) -> bool:
        """Say what the draft amounts to, or what is wrong with it."""
        self._check_timer.stop()
        try:
            with sound_from_sidecar(self.sidecar(), Path.cwd()) as sound:
                shape = describe(sound, chunks=False).find("Recording")
                parts = [
                    shape.value,
                    shape.find("duration").value.split(" (")[0],
                    f"{sound.nchannels} channel{'' if sound.nchannels == 1 else 's'}",
                    shape.find("sample rate").value.split(" (")[0],
                    "starts " + shape.find("start").value.split(" (")[0]
                    if sound.start_datetime
                    else "start unknown",
                ]
                with contextlib.suppress(KeyError):
                    parts.append(shape.find("recorded").value.split("; ")[1])
        except Exception as e:  # whatever the files or fields get wrong
            self._valid = False
            self.result.setText(f"⚠ {e}")
            self.result.setStyleSheet("color: #b00020;")
        else:
            self._valid = True
            self.result.setText("✓ " + " · ".join(parts))
            self.result.setStyleSheet("")
        self.save_action.setEnabled(self._valid)
        self.save_as_action.setEnabled(self._valid)
        self.inspect_action.setEnabled(self._valid)
        self.changed.emit()
        return self._valid

    def inspect_result(self) -> None:
        """Open the inspector on the recording that the draft describes."""
        if not self.check():
            return
        with sound_from_sidecar(self.sidecar(), Path.cwd()) as sound:
            info = describe(sound)
        self._inspector = InspectorWindow()
        self._inspector.panel.show_info(info, self.title)
        self._inspector.show()

    # --- files ----------------------------------------------------------

    def new(self) -> None:
        if self.confirm_discard():
            self.start_draft()

    def choose_sidecar(self) -> None:
        if not self.confirm_discard():
            return
        start = str(self._directory()) if self._directory() else ""
        name, _ = QFileDialog.getOpenFileName(
            self, "Open sidecar", start, _SIDECAR_FILTER
        )
        if name:
            self.open_sidecar(name)

    def open_sidecar(self, path: str | Path) -> bool:
        """Load the sidecar at ``path``; returns whether it could be read.

        If not, what is being edited stays and the line at the bottom says why.
        """
        path = Path(path)
        try:
            sidecar = load_sidecar(path)
        except (OSError, ValueError) as e:
            self.result.setText(f"⚠ Could not open {path}: {e}")
            self.result.setStyleSheet("color: #b00020;")
            return False
        self._path = path
        self._load(sidecar)
        return True

    def _load(self, sidecar: Sidecar | None) -> None:
        """Fill every widget from ``sidecar`` (``None`` empties the panel)."""
        blank = sidecar is None
        sidecar = sidecar or Sidecar(segments=(Segment(("-",)),))
        self._loading = True
        directory = self._path.parent if self._path else Path.cwd()
        self._facts.clear()
        self._draft = _Draft(
            []
            if blank
            else [
                _SegmentDraft(
                    [(directory / f).resolve() for f in s.files],
                    s.start.isoformat() if s.start else "",
                )
                for s in sidecar.segments
            ]
        )
        self.timing.setCurrentIndex(self.timing.findData(sidecar.timing))
        self.fill.setText("" if sidecar.fill is None else f"{sidecar.fill:g}")
        self.samplerate.setText(
            "" if sidecar.samplerate is None else repr(float(sidecar.samplerate))
        )
        self.start.setText(sidecar.start.isoformat() if sidecar.start else "")
        self.timezone.setCurrentText(sidecar.timezone or "")
        metadata = dict(sidecar.metadata)
        for key in _TEXT_METADATA:
            self._metadata[key].setText(metadata.get(key, ""))
        self._metadata["microphones"].setText(
            ", ".join(metadata.get("microphones", []))
        )
        self.notes.setPlainText(metadata.get("notes", ""))
        location = metadata.get("location", {})
        for key, edit in self._location.items():
            value = location.get(key, "")
            edit.setText(value if isinstance(value, str) else f"{value:g}")
        if sidecar.usermetadata:
            yaml = _import_yaml()
            text = yaml.safe_dump(
                dict(sidecar.usermetadata), sort_keys=False, allow_unicode=True
            )
            self.usermetadata.setPlainText(text)
        else:
            self.usermetadata.setPlainText("")
        self.channels.setRowCount(0)
        self._loading = False
        self._refresh()
        self._loading = True
        for row, channel in enumerate(sidecar.channels or ()):
            if row < self.channels.rowCount():
                self.channels.item(row, 0).setText(channel.name)
                self.channels.item(row, 1).setText(
                    "" if channel.scale is None else f"{channel.scale:g}"
                )
                self.channels.item(row, 2).setText(channel.unit or "")
        self._loading = False
        self._set_dirty(False)
        self.check()

    def save(self) -> bool:
        """Save to the current file, asking for one first if there is none."""
        if self._path is None:
            return self.choose_save_path()
        return self.save_as(self._path)

    def choose_save_path(self) -> bool:
        suggestion = self._path
        if suggestion is None and self._draft.segments:
            suggestion = default_sidecar_path(self.segments)
        name, _ = QFileDialog.getSaveFileName(
            self, "Save sidecar", str(suggestion or ""), _SIDECAR_FILTER
        )
        return bool(name) and self.save_as(name)

    def save_as(self, path: str | Path) -> bool:
        """Write the draft to ``path``; returns whether it was written.

        An existing sidecar keeps its comments and layout: only the entries
        that changed are rewritten.
        """
        path = Path(path)
        try:
            sidecar = self.sidecar(path)
            save_sidecar(sidecar, path)
        except (OSError, ValueError) as e:
            self.result.setText(f"⚠ Not saved: {e}")
            self.result.setStyleSheet("color: #b00020;")
            return False
        self._path = path
        self._set_dirty(False)
        self.saved.emit(path)
        return True

    def confirm_discard(self) -> bool:
        """Whether unsaved changes may be dropped (asks if there are any)."""
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "This sidecar has changes that are not saved. Discard them?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard


class EditorWindow(QMainWindow):
    """Main window editing one sidecar in an :class:`EditorPanel`."""

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self.resize(1000, 800)
        self.panel = EditorPanel(path)
        self.setCentralWidget(self.panel)

        panel = self.panel
        close = QAction("&Close", self)
        close.setShortcut(QKeySequence.StandardKey.Close)
        close.triggered.connect(self.close)
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addActions([panel.new_action, panel.open_action])
        file_menu.addSeparator()
        file_menu.addActions([panel.save_action, panel.save_as_action])
        file_menu.addSeparator()
        file_menu.addAction(close)
        self.menuBar().addMenu("&View").addAction(panel.inspect_action)

        panel.changed.connect(self._show_title)
        panel.saved.connect(
            lambda saved: self.statusBar().showMessage(f"Saved {saved}", 5000)
        )
        self._show_title()

    def _show_title(self) -> None:
        star = " *" if self.panel.dirty else ""
        self.setWindowTitle(f"{self.panel.title}{star} — Sidecar Editor")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.panel.confirm_discard():
            event.accept()
        else:
            event.ignore()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the editor; an optional first argument is a sidecar or audio file."""
    argv = list(sys.argv if argv is None else argv)
    app = application(argv)
    window = EditorWindow(argv[1] if len(argv) > 1 else None)
    window.show()
    return app.exec()
