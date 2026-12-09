"""Browser: a recording as a spectrogram and oscillogram that can be zoomed.

:class:`BrowserPanel` is the widget, :class:`BrowserWindow` that widget as a
window of its own. Nothing is computed beforehand or kept on disk: each view
is built from the windows of sound needed for the pixels on screen, coarse at
first and refined while the view stays the same (see :mod:`soundexplorer._scan`).
That makes a recording of many hours as quick to open as a short one.

Scroll to zoom at the pointer, drag to move, Home for the whole recording.
Shift-drag selects: a stretch of time and a band of frequencies in the
spectrogram, a stretch of time alone in the oscillogram. Ctrl-drag selects a
stretch of time alone wherever it is done. The sides and corners of what is
selected can be dragged to change it; small squares mark the sides. Enter
zooms to what is selected, and Escape or a Shift-click or Ctrl-click lets go
of it. Space plays what is selected, or from the left of the view onwards if
nothing is, and pauses it. When what is heard leaves the view on the right,
the view goes on to what comes next.
Frequencies are zoomed with Ctrl and the wheel, or with the wheel on the
frequency axis, which can also be dragged to move them and double-clicked to
see all again. Shift-Enter zooms to what is selected in frequency as well.
The Channel button says which channels are shown, one below the other. All of
them are drawn to the same scale, so that they can be compared, and what is
selected is selected in all. The channel that is played is the one last
clicked in; its name is lit. With Stereo in the settings it and the one below
it are played, on the left and on the right.
How the picture is made is set in a panel on the right, which is hidden until
the Settings button is pressed.

Annotations of the recording are drawn in the spectrogram. What is selected
is kept as one, with a label and a note, with Ctrl+L; the right mouse button
on one selects what it marks, changes its label and note, or takes it away.
Annotations that are parts of others, as other programs make them, are shown
as they are: the one that others are parts of as a bar over its band, and
pointing at one says its level, what it is a part of and its flags.

Other programs build on the panel: what they may use of it is under
"for tools" in :class:`BrowserPanel`.
"""

from __future__ import annotations

import dataclasses
import math
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import (
    QEvent,
    QEventLoop,
    QPointF,
    QRectF,
    QSettings,
    QSignalBlocker,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QHelpEvent,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyle,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from sound import (
    Annotation,
    Sound,
    annotations_path,
    file_samplerate,
    format_duration,
    open_sound,
    raven_selections_path,
    read_annotation_file,
    write_annotations,
    write_raven_selections,
)

from ._measure import measure, measuring_scan
from ._player import Feed, Player
from ._qt import application
from ._scan import Scan, Snapshot
from .inspector import _FILE_FILTER

__all__ = [
    "BrowserPanel",
    "BrowserWindow",
    "Selection",
    "Source",
    "SpectrogramView",
    "ViewSettings",
    "application",
    "browse",
    "colormap_colors",
    "main",
    "take_options",
]

_HINT = "Open an audio file or sidecar with File ▸ Open, or drop one here."
_LEFT, _RIGHT, _BOTTOM, _TOP = 52, 10, 24, 6
_WAVE_HEIGHT, _WAVE_GAP = 64, 6
# Between the channels, if more than one is shown.
_LANE_GAP = 12
# What stands out on all colormaps: edges placed by hand, flags, focal songs.
_HAND = QColor(255, 150, 30)
# Where a box would be split: unlike the colormaps and the edges by hand.
_PREVIEW = QColor(40, 220, 255)
# How near in pixels the pointer must be to a side of the selection to take
# hold of it, and the size of the squares that mark the sides.
_GRAB, _HANDLE = 5, 7
# Fewest frames per column: zooming in stops here.
_MIN_SPAN = 4.0
# How many times less than all frequencies can be shown.
_MOST_BAND_ZOOM = 200.0
# A new view replaces the stretched old one once its first round is done, or
# after this many seconds if the disk is slow.
_PATIENCE = 0.3
_TIME_STEPS = (
    (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5)
    + (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800)
    + (3600, 7200, 10800, 21600, 43200, 86400)
)


@dataclass(frozen=True)
class _Colormap:
    """Colours for levels from the lowest to the highest."""

    label: str
    colors: np.ndarray  # 256 of them, as 0xFFRRGGBB
    gap: int  # where nothing was recorded
    ink: QColor  # what can be read on the lowest colour


def _colormap(label: str, gap: int, *anchors: tuple[int, int, int]) -> _Colormap:
    """A colormap through ``anchors``, which are evenly spaced."""
    points = np.array(anchors, dtype=float)
    at = np.linspace(0, len(points) - 1, 256)
    r, g, b = (
        np.interp(at, np.arange(len(points)), points[:, i]).astype(np.uint32)
        for i in range(3)
    )
    dark = sum(anchors[0]) < 384
    return _Colormap(
        label,
        np.uint32(0xFF000000) | (r << 16) | (g << 8) | b,
        gap,
        QColor(255, 255, 255) if dark else QColor(0, 0, 0),
    )


# The first is the default. A gap must not look like any level.
_COLORMAPS = {
    "magma": _colormap(
        "Magma",
        0xFF3A3A3A,
        (0, 0, 4),
        (28, 16, 68),
        (79, 18, 123),
        (129, 37, 129),
        (181, 54, 122),
        (229, 80, 100),
        (251, 135, 97),
        (254, 194, 135),
        (252, 253, 191),
    ),
    "inferno": _colormap(
        "Inferno",
        0xFF3A3A3A,
        (0, 0, 4),
        (31, 12, 72),
        (85, 15, 109),
        (136, 34, 106),
        (186, 54, 85),
        (227, 89, 51),
        (249, 140, 10),
        (249, 201, 50),
        (252, 255, 164),
    ),
    "viridis": _colormap(
        "Viridis",
        0xFF3A3A3A,
        (68, 1, 84),
        (71, 44, 122),
        (59, 81, 139),
        (44, 113, 142),
        (33, 144, 141),
        (39, 173, 129),
        (92, 200, 99),
        (170, 220, 50),
        (253, 231, 37),
    ),
    "grey": _colormap("Grey on white", 0xFFB9CDE0, (255, 255, 255), (0, 0, 0)),
    "grey_r": _colormap("Grey on black", 0xFF2B4257, (0, 0, 0), (255, 255, 255)),
}


def colormap_colors(name: str) -> np.ndarray:
    """The 256 colours of the colormap ``name``, lowest level first, as
    ``0xAARRGGBB`` numbers: for a picture drawn as the spectrogram is.

    ``name`` is what :attr:`ViewSettings.colormap` holds.
    """
    return _COLORMAPS[name].colors


def _duration(seconds: float) -> str:
    """A round duration in words: ``"20 ms"``, ``"5 s"``, ``"2 h"``."""
    for unit, name in ((86400, "d"), (3600, "h"), (60, "min"), (1, "s")):
        if seconds >= unit:
            return f"{seconds / unit:g} {name}"
    return f"{seconds * 1000:g} ms"


def _round_duration(most: float) -> float:
    """The longest round duration that is not longer than ``most`` seconds."""
    if most >= 2 * 86400:
        return 86400.0 * math.floor(most / 86400)
    fitting = [step for step in _TIME_STEPS if step <= most]
    if fitting:
        return fitting[-1]
    decade = 10.0 ** math.floor(math.log10(most))
    return max(m for m in (1, 2, 5) if m * decade <= most * (1 + 1e-9)) * decade


def _clock(seconds: float, step: float) -> str:
    """``seconds`` as H:MM, H:MM:SS or H:MM:SS.mmm, whichever ``step`` needs."""
    ms = round(seconds * 1000)
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    if step >= 60:
        return f"{h:d}:{m:02d}"
    if step >= 1:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{h:d}:{m:02d}:{s:02d}.{ms:03d}"


def _nice_step(least: float) -> float:
    """The smallest of 1, 2, 5 × a power of ten that is at least ``least``."""
    power = 10.0 ** math.floor(math.log10(least))
    return next(m * power for m in (1, 2, 5, 10) if m * power >= least)


class _Worker(threading.Thread):
    """Runs scans one at a time; a new one makes it drop the one it is on.

    All reading of a sound happens here, so the sound is never read by two
    threads at once.
    """

    def __init__(self) -> None:
        super().__init__(daemon=True, name="sound-browser-scan")
        self._wake = threading.Condition()
        self._next: Scan | None = None
        self._closing = False
        #: Why the last scan stopped, if it failed.
        self.error = ""
        self.start()

    def submit(self, scan: Scan) -> None:
        with self._wake:
            self._next = scan
            self._wake.notify()

    def stop(self) -> None:
        """End the thread; returns once it reads no more."""
        with self._wake:
            self._closing = True
            self._wake.notify()
        self.join()

    def run(self) -> None:
        while True:
            with self._wake:
                while self._next is None and not self._closing:
                    self._wake.wait()
                scan, self._next = self._next, None
                if self._closing or scan is None:
                    return
            try:
                self.error = ""
                scan.run(lambda: self._next is not None or self._closing)
            except Exception as e:  # anything a broken file can throw
                self.error = str(e)


@dataclass(frozen=True)
class ViewSettings:
    """How a recording is shown and played.

    Everything the user can set that is not a matter of which sound, channel
    or stretch of time is looked at; :class:`BrowserPanel` keeps these between
    sessions under the names of the fields. A :class:`SpectrogramView` makes
    its picture by them; those that begin with ``play`` are for the panel.
    """

    #: Frames in a window.
    nfft: int = 1024
    #: How many times its length a window is made with zeros.
    padding: int = 1
    #: What a pixel shows of the windows read for it: ``"mean"`` or ``"max"``.
    statistic: str = "mean"
    #: A key of ``_COLORMAPS``.
    colormap: str = "magma"
    #: Whether the highest colour is the highest level in view, with the
    #: lowest ``db_range`` below it. Otherwise the colours run from ``db_low``
    #: to ``db_high``, in decibels relative to a full-scale sine, and mean the
    #: same wherever one looks.
    auto_levels: bool = True
    db_range: int = 70
    db_high: int = 0
    db_low: int = -90
    #: The same for channels that say what they measured, with a scale and a
    #: unit: there the levels are relative to what :class:`_Calibration` says.
    db_high_calibrated: int = 100
    db_low_calibrated: int = 0
    #: Whether a bar of a round duration lies over the spectrogram.
    scale_bar: bool = True
    #: Whether what is selected is described and measured under the picture.
    selection_info: bool = True
    #: Whether its times and frequencies are written at the selection.
    selection_labels: bool = True
    #: Whether lines cross where the pointer is, with the frequency and the
    #: level there written beside it.
    guides: bool = False
    #: Whether the annotations of the recording are drawn in the spectrogram.
    annotations: bool = True
    #: How many times as fast as it was recorded a sound is played.
    play_speed: float = 1.0
    #: Decibels by which it is made louder.
    play_gain: int = 0
    #: Whether only the selected frequencies are heard.
    play_filtered: bool = True
    #: Whether two of the channels shown are played, left and right.
    play_stereo: bool = False


# The settings that change the colours of a picture, but not what is read.
_COLOURING = (
    "statistic",
    "colormap",
    "auto_levels",
    "db_range",
    "db_high",
    "db_low",
    "db_high_calibrated",
    "db_low_calibrated",
)


@dataclass(frozen=True)
class _Calibration:
    """What the samples of a channel stand for, for levels of what it measured.

    A channel can say so with a scale and a unit: a full-scale sample is
    ``scale`` of ``unit``. Levels are then relative to ``reference``: 20 µPa,
    the reference for sound in air, if the unit is Pa, and 1 of the unit
    otherwise, as an effective (RMS) value.
    """

    scale: float
    unit: str
    #: What a level is relative to, as it is written: ``"20 µPa"``.
    reference: str
    #: Decibels to add to a level relative to a full-scale sine.
    offset: float

    def amount(self, sample: float) -> str:
        """A full-scale-normalized sample as what it measured: ``"0.98 Pa"``."""
        return f"{sample * self.scale:.3g} {self.unit}"


def _calibration(sound: Sound | None, channel: int) -> _Calibration | None:
    """The calibration of a channel of ``sound``, if it states one."""
    if sound is None or not 0 <= channel < sound.nchannels:
        return None
    described = sound.channels[channel]
    scale, unit = described.scale, (described.unit or "").strip()
    if not scale or not unit or not math.isfinite(scale):
        return None
    value, reference = (20e-6, "20 µPa") if unit == "Pa" else (1.0, f"1 {unit}")
    # A full-scale sine is as large as the scale, and 1/√2 of that RMS.
    offset = 20 * math.log10(abs(scale) / math.sqrt(2) / value)
    return _Calibration(abs(scale), unit, reference, offset)


@dataclass(frozen=True)
class Selection:
    """A part of a sound: frames ``[start, stop)`` between two frequencies."""

    start: float
    stop: float
    low: float  # Hz
    high: float


@dataclass
class _Picture:
    """A rendered scan of one channel, and the frames it shows."""

    image: QImage
    pixels: np.ndarray  # what the image is a view on
    start: float
    stop: float
    low: np.ndarray
    high: np.ndarray
    amplitude: float
    #: Decibels re a full-scale sine of each column and frequency bin, the
    #: lowest bin first, and the columns in which nothing was recorded.
    level: np.ndarray
    gap: np.ndarray


class SpectrogramView(QWidget):
    """Oscillogram and spectrogram of one or more channels of a Sound.

    :attr:`changed` is emitted whenever the view, what is known about it or
    the place of the pointer changes; :meth:`describe` says what is shown.
    :attr:`listened` is emitted when :attr:`played` becomes other channels.
    """

    changed = Signal()
    listened = Signal()
    #: Emitted when a drag with the mouse has made a selection (``True``) or
    #: moved a side of one (``False``), when the button is let go.
    selection_made = Signal(bool)
    #: Emitted with the place of a click that did not move the view.
    clicked = Signal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sound: Sound | None = None
        #: The channels shown, from top to bottom; see :meth:`set_channels`.
        self.channels: tuple[int, ...] = (0,)
        #: The one of them last clicked in, which decides what is played; see
        #: :attr:`played`.
        self.channel = 0
        self.settings = ViewSettings()
        self.start = 0.0
        self.stop = 0.0
        #: The frequencies shown, as (lowest, highest) in Hz; ``None`` is all
        #: of them. See :meth:`set_band`.
        self.band: tuple[float, float] | None = None
        self.pointer = ""
        #: The frame that is heard, shown as a line; see :meth:`set_playhead`.
        self.playhead: float | None = None
        #: What the user has selected; change it with :meth:`select`.
        self.selection: Selection | None = None
        #: The annotations that are drawn; see :meth:`set_annotations`.
        self.annotations: tuple[Annotation, ...] = ()
        # The ids of those that others are parts of.
        self._wholes: frozenset[str] = frozenset()
        #: The one of them that is drawn as chosen, by its index.
        self.highlighted: int | None = None
        #: A box drawn dashed, such as the one a selection was found in.
        self.rough: Selection | None = None
        #: Parts a box would be split into, drawn in a colour of their own,
        #: and the channel they are of (``None``: of all); see
        #: :meth:`set_preview`.
        self.preview: tuple[Selection, ...] = ()
        self.preview_channel: int | None = None
        #: The channel whose lane alone the selection is drawn in; ``None``:
        #: all lanes, as the selection is of all channels.
        self.selection_channel: int | None = None
        #: How annotations are drawn by their level, for a program that knows
        #: the levels (see :meth:`set_levels`): those of ``span_levels``
        #: as a bar along the top of the spectrogram over a light band, such
        #: as songs; those of ``hatched_levels`` hatched, such as noise; those
        #: of ``hidden_levels`` not at all. A flag is marked in a box by the
        #: letter ``flag_marks`` gives it, or else by its first.
        self.span_levels: frozenset[str] = frozenset()
        self.hatched_levels: frozenset[str] = frozenset()
        self.hidden_levels: frozenset[str] = frozenset()
        self.flag_marks: dict[str, str] = {}
        # While selecting: where it began (x, y, frame, frequency or None for
        # all frequencies), and whether the pointer has left that place.
        self._selecting: tuple[float, float, float, float | None] | None = None
        self._selecting_moved = False
        # Which of the channels shown a drag began in, counted from the top.
        self._lane = 0
        # Where the pointer is, for a line through all channels.
        self._pointer_x: float | None = None
        self._pointer_y: float | None = None
        # While a side or corner of the selection is dragged: what was
        # selected, the sides in time and frequency that follow the pointer,
        # and how far in pixels they were from it when taken.
        self._adjusting: (
            tuple[Selection, str | None, str | None, float, float] | None
        ) = None
        self.scan: Scan | None = None
        self._worker: _Worker | None = None
        self._pictures: dict[int, _Picture] = {}  # by channel
        self._shown: tuple[Scan, int] | None = None
        self._scan_began = 0.0
        self._drag: tuple[float, float, float] | None = None
        # Where the left button was pressed, while it is.
        self._pressed_at: tuple[float, float] | None = None
        # A drag along a frequency axis: where it began, and the band then.
        self._drag_band: tuple[float, float, float] | None = None

        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._poll = QTimer(self)
        self._poll.setInterval(30)
        self._poll.timeout.connect(self._refresh)
        self._resized = QTimer(self)
        self._resized.setSingleShot(True)
        self._resized.setInterval(80)
        self._resized.timeout.connect(self._rescan)

    # --- what is shown ---------------------------------------------------

    def set_sound(self, sound: Sound | None) -> None:
        """Show ``sound`` from beginning to end; ``None`` shows nothing.

        The view reads the sound from a thread of its own until another sound
        is set, and does not close it.
        """
        if self._worker is not None:
            self._worker.stop()
            self._worker = None
        self._poll.stop()
        self.sound = sound
        self.scan = self._shown = None
        self._pictures = {}
        self.selection = self._selecting = self._adjusting = self.playhead = None
        self.rough = self.highlighted = self.selection_channel = None
        self.preview, self.preview_channel = (), None
        self.channels, self.channel = (0,), 0
        self.start, self.stop = 0.0, float(sound.nframes if sound else 0)
        # The frequencies stay as they were, as far as this sound has them.
        if sound is not None and self.band is not None:
            low, high = self.band
            self.band = None
            self.set_band(low, high)
        if sound is not None and sound.nframes > 0:
            self._worker = _Worker()
            self._rescan()
        self.update()
        self.changed.emit()

    def set_view(self, start: float, stop: float) -> None:
        """Show frames ``[start, stop)``, moved and widened to what is possible."""
        if self.sound is None:
            return
        nframes = float(self.sound.nframes)
        length = min(max(stop - start, _MIN_SPAN * self._columns(), 1.0), nframes)
        start = min(max(start, 0.0), nframes - length)
        if (start, start + length) != (self.start, self.stop):
            self.start, self.stop = start, start + length
            self._rescan()
            self.update()
            self.changed.emit()

    @property
    def low(self) -> float:
        """The lowest frequency shown, in Hz."""
        return self.band[0] if self.band else 0.0

    @property
    def high(self) -> float:
        """The highest frequency shown, in Hz."""
        if self.band:
            return self.band[1]
        return self.sound.samplerate / 2 if self.sound else 0.0

    def set_band(self, low: float, high: float) -> None:
        """Show the frequencies from ``low`` to ``high`` Hz.

        Moved and widened to what is possible, as :meth:`set_view` does with
        time. It stays so for the sounds that are shown after this one.
        """
        if self.sound is None:
            return
        nyquist = self.sound.samplerate / 2
        span = min(max(high - low, nyquist / _MOST_BAND_ZOOM), nyquist)
        low = min(max(low, 0.0), nyquist - span)
        band = None if span >= nyquist else (low, low + span)
        if band != self.band:
            self.band = band
            if self.settings.auto_levels:
                self._render()  # the highest level in view may be another
            self.update()
            self.changed.emit()

    def zoom_band(self, factor: float, at: float | None = None) -> None:
        """Show ``factor`` times as many frequencies, keeping ``at`` Hz in place."""
        at = (self.low + self.high) / 2 if at is None else at
        self.set_band(at - (at - self.low) * factor, at + (self.high - at) * factor)

    def pan_band(self, fraction: float) -> None:
        """Move the frequencies shown up by ``fraction`` of their span."""
        shift = (self.high - self.low) * fraction
        self.set_band(self.low + shift, self.high + shift)

    def show_all_frequencies(self) -> None:
        self.set_band(0.0, math.inf)

    def zoom(self, factor: float, at: float | None = None) -> None:
        """Show ``factor`` times as much, keeping frame ``at`` where it is."""
        at = (self.start + self.stop) / 2 if at is None else at
        self.set_view(at - (at - self.start) * factor, at + (self.stop - at) * factor)

    def pan(self, fraction: float) -> None:
        """Move the view by ``fraction`` of its length."""
        shift = (self.stop - self.start) * fraction
        self.set_view(self.start + shift, self.stop + shift)

    def show_all(self) -> None:
        if self.sound is not None:
            self.set_view(0.0, float(self.sound.nframes))

    def select(
        self,
        start: float,
        stop: float,
        low: float = 0.0,
        high: float = math.inf,
    ) -> None:
        """Select the frames and frequencies between the given, in any order.

        What lies outside the sound is left out; nothing is selected if no
        time or no band remains.
        """
        if self.sound is None:
            return
        nyquist = self.sound.samplerate / 2
        start, stop = sorted(
            min(max(f, 0.0), self.sound.nframes) for f in (start, stop)
        )
        low, high = sorted(min(max(f, 0.0), nyquist) for f in (low, high))
        if stop > start and high > low:
            self.selection = Selection(start, stop, low, high)
        else:
            self.selection = None
        self.update()
        self.changed.emit()

    def set_playhead(self, frame: float | None) -> None:
        """Draw a line at ``frame``, or none."""
        old, self.playhead = self.playhead, frame
        if self.stop <= self.start:
            return
        for at in (old, frame):  # only where the line was and is
            if at is not None and self.start <= at <= self.stop:
                self.update(int(self._x_of(at)) - 2, 0, 5, self.height())

    def clear_selection(self) -> None:
        if self.selection is not None:
            self.selection = None
            self.unsetCursor()
            self.update()
            self.changed.emit()

    def zoom_to_selection(self, band: bool = False) -> None:
        """Show the selected time, with a little on both sides.

        With ``band`` also the selected frequencies, if they are not all.
        """
        selection = self.selection
        nyquist = self.sound.samplerate / 2 if self.sound else 0.0
        if band and selection and (selection.low > 0 or selection.high < nyquist):
            margin = 0.05 * (selection.high - selection.low)
            self.set_band(selection.low - margin, selection.high + margin)
        if self.selection is not None:
            margin = 0.05 * (self.selection.stop - self.selection.start)
            self.set_view(self.selection.start - margin, self.selection.stop + margin)

    def set_channel(self, channel: int) -> None:
        """Show one channel alone."""
        self.set_channels((channel,))

    def set_channels(self, channels: Sequence[int]) -> None:
        """Show these channels, one below the other.

        The one that is played stays the same if it is among them.
        """
        channels = tuple(channels) or (0,)
        if channels == self.channels:
            return
        played = self.played
        self.channels = channels
        self._pictures = {c: p for c, p in self._pictures.items() if c in channels}
        self._rescan()
        self.update()
        if self.channel not in channels:
            self.channel = channels[0]
        if self.played != played:
            self.listened.emit()
        self.changed.emit()

    def listen(self, channel: int) -> None:
        """Make ``channel``, one of those shown, the one that is played."""
        if channel != self.channel and channel in self.channels:
            played = self.played
            self.channel = channel
            self.update()
            if self.played != played:
                self.listened.emit()

    @property
    def played(self) -> tuple[int, ...]:
        """The channels that are played: one, or the left and the right one.

        They are two if the settings ask for stereo and more than one channel
        is shown: the one last clicked in and the one below it, or the one
        above it if it is the lowest. The upper one is heard on the left.
        """
        if not self.settings.play_stereo or len(self.channels) < 2:
            return (self.channel,)
        upper = min(self.channels.index(self.channel), len(self.channels) - 2)
        return self.channels[upper : upper + 2]

    @property
    def _picture(self) -> _Picture | None:
        """The picture of the first channel shown."""
        return self._pictures.get(self.channels[0])

    def apply(self, settings: ViewSettings) -> None:
        """Make the picture as ``settings`` say, reading again only if needed."""
        played = self.played
        old, self.settings = self.settings, settings
        if (settings.nfft, settings.padding) != (old.nfft, old.padding):
            self._rescan()
        elif any(getattr(settings, n) != getattr(old, n) for n in _COLOURING):
            self._render()
        self.update()
        if self.played != played:
            self.listened.emit()

    # --- scanning --------------------------------------------------------

    def _columns(self) -> int:
        return max(1, self.width() - _LEFT - _RIGHT)

    def _rescan(self) -> None:
        if self.sound is None or self._worker is None or self.stop <= self.start:
            return
        self.scan = Scan(
            self.sound,
            self.start,
            self.stop,
            self._columns(),
            channels=self.channels,
            nfft=self.settings.nfft,
            padding=self.settings.padding,
        )
        self._scan_began = time.monotonic()
        self._worker.submit(self.scan)
        self._poll.start()

    def _refresh(self) -> None:
        """Show what the scan has found since the last look."""
        scan = self.scan
        if scan is None:
            self._poll.stop()
            return
        failed = self._worker is not None and self._worker.error
        version, done = scan.version, scan.done
        ready = scan.first_round_done or (
            time.monotonic() - self._scan_began > _PATIENCE
        )
        if ready and self._shown != (scan, version):
            self._render()
        if done or failed:
            self._poll.stop()
            self.changed.emit()

    def _render(self) -> None:
        scan = self.scan
        if scan is None:
            return
        version = scan.version
        pictures = self._paint_pictures(scan, scan.snapshots())
        if pictures:
            self._pictures = pictures
            self._shown = (scan, version)
            self.update()
            self.changed.emit()

    def _paint_pictures(self, scan: Scan, snaps: list[Snapshot]) -> dict[int, _Picture]:
        """A picture of each channel of ``scan``, all to the same scale."""
        snap = snaps[0]  # which columns hold data is the same for all
        have = snap.count > 0
        if not have.any():
            return {}
        # A column that is not reached yet borrows from the nearest that is.
        columns = np.arange(scan.width)
        filled = np.flatnonzero(have)
        right = np.clip(np.searchsorted(filled, columns), 0, len(filled) - 1)
        left = np.clip(right - 1, 0, len(filled) - 1)
        nearest = np.where(
            np.abs(filled[left] - columns) <= np.abs(filled[right] - columns),
            filled[left],
            filled[right],
        )
        source = np.where(snap.visited, columns, nearest)
        gap = ~have[source]

        settings = self.settings
        levels = []
        for snap in snaps:
            power = (snap.peak if settings.statistic == "max" else snap.mean)[source]
            levels.append(10.0 * np.log10(np.maximum(power, 1e-20)))
        # Channels are to one scale with those that measure the same: those
        # with the same reference by what they measured, the others by what
        # the recording can hold.
        calibrations = [_calibration(scan.sound, c) for c in scan.channels]
        offsets = [c.offset if c else 0.0 for c in calibrations]
        scales = [c.scale if c else 1.0 for c in calibrations]
        groups = [c.reference if c else None for c in calibrations]
        # Of the frequencies that are shown.
        nbins = levels[0].shape[1]
        nyquist = scan.sound.samplerate / 2
        first = min(int(self.low / nyquist * nbins), nbins - 1)
        last = max(math.ceil(self.high / nyquist * nbins), first + 1)
        highest = [float(level[~gap, first:last].max()) for level in levels]
        largest = [
            float(max(np.abs(snap.low).max(), np.abs(snap.high).max(), 1e-9))
            for snap in snaps
        ]
        bounds, amplitudes = {}, {}
        for group in set(groups):
            members = [i for i, g in enumerate(groups) if g == group]
            if settings.auto_levels:
                ceiling = max(highest[i] + offsets[i] for i in members)
                floor = ceiling - settings.db_range
            elif group is None:
                ceiling = float(settings.db_high)
                floor = min(float(settings.db_low), ceiling - 1.0)
            else:
                ceiling = float(settings.db_high_calibrated)
                floor = min(float(settings.db_low_calibrated), ceiling - 1.0)
            bounds[group] = (floor, ceiling)
            amplitudes[group] = max(largest[i] * scales[i] for i in members)
        colormap = _COLORMAPS[settings.colormap]
        pictures = {}
        for i, (channel, snap, level) in enumerate(
            zip(scan.channels, snaps, levels, strict=True)
        ):
            floor, ceiling = bounds[groups[i]]
            floor, ceiling = floor - offsets[i], ceiling - offsets[i]
            amplitude = amplitudes[groups[i]] / scales[i]
            index = (level - floor) * (255.0 / (ceiling - floor))
            index = np.clip(index, 0, 255).astype(np.uint8)
            pixels = colormap.colors[index]
            pixels[gap] = colormap.gap
            pixels = np.ascontiguousarray(pixels.T[::-1])  # highest bin first
            height, width = pixels.shape
            image = QImage(
                pixels.data, width, height, 4 * width, QImage.Format.Format_RGB32
            )
            pictures[channel] = _Picture(
                image,
                pixels,
                scan.start,
                scan.stop,
                snap.low[source],
                snap.high[source],
                amplitude,
                level.astype(np.float32),
                gap,
            )
        return pictures

    def finish(self, timeout: float = 30.0) -> bool:
        """Wait until the view is as good as it gets; returns whether it is."""
        if self._resized.isActive():
            self._resized.stop()
            self._rescan()
        deadline = time.monotonic() + timeout
        while self.scan is not None and time.monotonic() < deadline:
            if self.scan.done:
                self._refresh()
                return True
            if self._worker is None or self._worker.error:
                break
            QApplication.processEvents()
            time.sleep(0.002)
        return False

    # --- describing ------------------------------------------------------

    def describe(self) -> str:
        """One line on what is shown and how good it is."""
        sound, scan = self.sound, self.scan
        if sound is None or scan is None:
            return ""
        if self._worker is not None and self._worker.error:
            return f"⚠ {self._worker.error}"
        seconds = (self.stop - self.start) / sound.samplerate
        per_pixel = seconds / scan.width
        if per_pixel >= 1:
            resolution = f"{per_pixel:.3g} s per pixel"
        else:
            resolution = f"{per_pixel * 1000:.3g} ms per pixel"
        if scan.exact:
            quality = "all of it read"
        else:
            share = 100 * scan.nwindows * scan.nfft / scan.span
            quality = (
                f"sampled: {scan.nwindows} windows per pixel, "
                f"{share:.2g} % of the sound"
            )
        parts = [self.pointer] if self.pointer else []
        selection = self.selection
        # Not what is already written at the selection itself.
        if selection is not None and not self.settings.selection_labels:
            length = (selection.stop - selection.start) / sound.samplerate
            text = f"selected {format_duration(length)}"
            if selection.low > 0 or selection.high < sound.samplerate / 2:
                text += f", {selection.low / 1000:.2f}–{selection.high / 1000:.2f} kHz"
            parts.append(text)
        parts += [f"{format_duration(seconds)} shown", resolution, quality]
        if not scan.done:
            parts.append(f"refining {100 * scan.snapshot().progress:.0f} %")
        return " · ".join(parts)

    # --- geometry --------------------------------------------------------

    def _lanes(self) -> list[tuple[QRectF, QRectF]]:
        """Where the oscillogram and the spectrogram of each channel are."""
        n = len(self.channels)
        room = self.height() - _TOP - _BOTTOM - (n - 1) * _LANE_GAP
        height = max(n, room) / n
        wave = float(_WAVE_HEIGHT)
        if n > 1:  # less of it, to leave the room to the spectrograms
            wave = min(wave, max(16.0, round(0.15 * height)))
        lanes = []
        for lane in range(n):
            top = round(_TOP + lane * (height + _LANE_GAP))
            bottom = round(_TOP + lane * (height + _LANE_GAP) + height)
            plot_top = top + wave + _WAVE_GAP
            lanes.append(
                (
                    QRectF(_LEFT, top, self._columns(), wave),
                    QRectF(_LEFT, plot_top, self._columns(), max(1, bottom - plot_top)),
                )
            )
        return lanes

    def _lane_at(self, y: float) -> int:
        """Which of the channels shown is at height ``y``, or nearest to it."""
        lanes = self._lanes()
        for lane, (_, plot) in enumerate(lanes):
            if y <= plot.bottom() + _LANE_GAP / 2:
                return lane
        return len(lanes) - 1

    def _wave_rect(self, lane: int = 0) -> QRectF:
        return self._lanes()[lane][0]

    def _plot_rect(self, lane: int = 0) -> QRectF:
        return self._lanes()[lane][1]

    def _x_of(self, frame: float) -> float:
        return _LEFT + (frame - self.start) / (self.stop - self.start) * self._columns()

    def _frame_at(self, x: float) -> float:
        return self.start + (x - _LEFT) / self._columns() * (self.stop - self.start)

    def _frequency_at(self, y: float, lane: int = 0) -> float:
        plot = self._plot_rect(lane)
        share = (plot.bottom() - y) / plot.height()
        return self.low + share * (self.high - self.low)

    def _y_of(self, frequency: float, lane: int = 0) -> float:
        plot = self._plot_rect(lane)
        share = (frequency - self.low) / (self.high - self.low)
        return plot.bottom() - share * plot.height()

    def _selection_rect(self, lane: int = 0) -> tuple[float, float, float, float]:
        """Left, right, top and bottom of the selection in a spectrogram."""
        assert self.sound is not None and self.selection is not None
        return (
            self._x_of(self.selection.start),
            self._x_of(self.selection.stop),
            self._y_of(self.selection.high, lane),
            self._y_of(self.selection.low, lane),
        )

    def _sides_at(self, x: float, y: float) -> tuple[str | None, str | None]:
        """The sides of the selection that can be taken hold of at a place.

        Of time ``"start"`` or ``"stop"`` and of frequency ``"low"`` or
        ``"high"``, or ``None``; both at a corner. In an oscillogram there
        are only sides of time.
        """
        if self.sound is None or self.selection is None or self.stop <= self.start:
            return None, None
        lane = self._lane_at(y)
        wave, plot = self._lanes()[lane]
        x0, x1, y0, y1 = self._selection_rect(lane)
        if not (plot.left() <= x <= plot.right() and x0 - _GRAB <= x <= x1 + _GRAB):
            return None, None
        time = None
        if min(abs(x - x0), abs(x - x1)) <= _GRAB:  # the nearest of the two
            time = "start" if abs(x - x0) < abs(x - x1) else "stop"
        if wave.top() <= y <= wave.bottom():
            return time, None
        top, bottom = max(y0, plot.top()) - _GRAB, min(y1, plot.bottom()) + _GRAB
        if not top <= y <= bottom:
            return None, None
        frequency = None
        if min(abs(y - y0), abs(y - y1)) <= _GRAB:
            frequency = "high" if abs(y - y0) < abs(y - y1) else "low"
        return time, frequency

    def _origin(self) -> float:
        """Seconds on the clock at frame 0: time of day, or 0 if unknown."""
        began = self.sound.start_datetime if self.sound else None
        if began is None:
            return 0.0
        midnight = began.replace(hour=0, minute=0, second=0, microsecond=0)
        return (began - midnight) / timedelta(seconds=1)

    # --- painting --------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.window())
        lanes = self._lanes()
        colormap = _COLORMAPS[self.settings.colormap]
        for wave, plot in lanes:
            painter.fillRect(wave, palette.base())
            painter.fillRect(plot, QColor.fromRgb(int(colormap.colors[0])))
        sound = self.sound
        if sound is None or self.stop <= self.start:
            return
        stacked = len(lanes) > 1
        for lane, (wave, plot) in enumerate(lanes):
            channel = self.channels[lane]
            picture = self._pictures.get(channel)
            if picture is not None:
                x0, x1 = self._x_of(picture.start), self._x_of(picture.stop)
                painter.save()
                painter.setClipRect(plot)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                # Its rows are all frequencies, the highest first.
                image, nyquist = picture.image, sound.samplerate / 2
                rows = image.height() / nyquist
                painter.drawImage(
                    QRectF(x0, plot.top(), x1 - x0, plot.height()),
                    image,
                    QRectF(
                        0,
                        (nyquist - self.high) * rows,
                        image.width(),
                        (self.high - self.low) * rows,
                    ),
                )
                painter.restore()
                # Oscillograms that are to one scale: it is said once.
                said = self._wave_label(channel, picture)
                above = self.channels[lane - 1] if lane else None
                self._paint_wave(
                    painter,
                    wave,
                    picture,
                    x0,
                    x1,
                    label=""
                    if above is not None and said == self._wave_label(above)
                    else said,
                )
            if self.settings.annotations and self.annotations:
                self._paint_annotations(painter, plot, lane, colormap)
            if self.rough is not None:
                self._paint_rough(painter, plot, lane, colormap)
            if self.selection is not None and self.selection_channel in (
                None,
                channel,
            ):
                self._paint_selection(painter, wave, plot, lane, colormap)
                # Said once, where it was last worked on.
                if self.settings.selection_labels and channel == self.channel:
                    self._paint_selection_labels(painter, plot, lane, colormap)
            if self.preview:  # over the selection, that it is of
                self._paint_preview(painter, plot, lane)
            if lane == 0 and self.settings.scale_bar:
                self._paint_scale_bar(painter, plot, colormap)
            if stacked:
                self._paint_name(painter, plot, channel, colormap)
                x = self._pointer_x
                if (
                    not self.settings.guides
                    and x is not None
                    and plot.left() <= x <= plot.right()
                ):
                    line = QColor(colormap.ink)
                    line.setAlpha(110)
                    painter.fillRect(
                        QRectF(round(x), plot.top(), 1, plot.height()), line
                    )
            if self.playhead is not None and self.start <= self.playhead <= self.stop:
                x = round(self._x_of(self.playhead))
                painter.fillRect(
                    QRectF(x, wave.top(), 1, wave.height()), palette.highlight()
                )
                painter.fillRect(QRectF(x, plot.top(), 1, plot.height()), colormap.ink)
            painter.setPen(palette.windowText().color())
            self._paint_frequency_axis(painter, plot, unit=plot is lanes[-1][1])
        self._paint_time_axis(painter, lanes[-1][1])
        if self.settings.guides:
            self._paint_guides(painter, lanes, colormap)

    # --- annotations -----------------------------------------------------

    def set_annotations(self, annotations: Sequence[Annotation]) -> None:
        """Draw these annotations in the spectrogram, if the settings say so."""
        self.annotations = tuple(annotations)
        self._wholes = frozenset(a.parent for a in self.annotations if a.parent)
        self.update()

    def _is_span(self, annotation: Annotation) -> bool:
        """Whether it is drawn as a bar over its band: it holds others.

        By its level, if :meth:`set_levels` says so, or because other
        annotations name it as what they are a part of.
        """
        return annotation.level in self.span_levels or (
            bool(annotation.id) and annotation.id in self._wholes
        )

    def describe_annotation(self, index: int) -> str:
        """What an annotation is, in words: its level and label, what it is
        a part of, its flags and its note. ``""`` if there is none such."""
        if not 0 <= index < len(self.annotations):
            return ""
        annotation = self.annotations[index]

        def name(a: Annotation) -> str:
            label = f"“{a.label}”" if a.label else ""
            return " ".join(w for w in (a.level or "annotation", label) if w)

        parts = [name(annotation)]
        if annotation.parent:
            whole = next(
                (a for a in self.annotations if a.id == annotation.parent), None
            )
            parts.append(
                f"part of {name(whole)}" if whole else "part of one that is gone"
            )
        count = sum(1 for a in self.annotations if a.parent == annotation.id != "")
        if count:
            parts.append(f"{count} part{'' if count == 1 else 's'}")
        if annotation.flags:
            parts.append(", ".join(sorted(annotation.flags)))
        if annotation.note:
            parts.append(annotation.note)
        return " · ".join(parts)

    def _annotation_rect(self, annotation: Annotation, lane: int) -> QRectF | None:
        """Where ``annotation`` is in the spectrogram of a lane, if it is in view.

        Cut off at the sides of the spectrogram. ``None`` if it is of another
        channel than the lane shows, or wholly out of view.
        """
        sound = self.sound
        if sound is None or self.stop <= self.start:
            return None
        if annotation.channel not in (None, self.channels[lane]):
            return None
        plot = self._plot_rect(lane)
        left = max(self._x_of(annotation.start), plot.left())
        right = min(self._x_of(annotation.stop), plot.right())
        top, bottom = plot.top(), plot.bottom()
        if annotation.low is not None and annotation.high is not None:
            top = max(self._y_of(annotation.high * sound.samplerate, lane), top)
            bottom = min(self._y_of(annotation.low * sound.samplerate, lane), bottom)
        if right < left or bottom < top:
            return None
        # Always something to see and to point at.
        return QRectF(left, top, max(right - left, 1.0), max(bottom - top, 1.0))

    def annotation_at(self, x: float, y: float) -> int | None:
        """The annotation that is drawn at a place in the widget, by its index.

        Of several, the one that takes the least room: the others can be
        pointed at beside it.
        """
        if not self.settings.annotations or self.sound is None:
            return None
        lane = self._lane_at(y)
        found, least = None, math.inf
        for index, annotation in enumerate(self.annotations):
            if annotation.level in self.hidden_levels:
                continue
            box = self._annotation_rect(annotation, lane)
            if box is not None and box.adjusted(-2, -2, 2, 2).contains(x, y):
                area = box.width() * box.height()
                if area < least:
                    found, least = index, area
        return found

    def set_levels(
        self,
        *,
        span: Iterable[str] = (),
        hatched: Iterable[str] = (),
        hidden: Iterable[str] = (),
        flag_marks: dict[str, str] | None = None,
    ) -> None:
        """Say how annotations of each level are drawn; see the attributes.

        Without this, only what the annotations say themselves is shown: one
        that others are parts of is drawn as a span.
        """
        self.span_levels = frozenset(span)
        self.hatched_levels = frozenset(hatched)
        self.hidden_levels = frozenset(hidden)
        self.flag_marks = dict(flag_marks or {})
        self.update()

    def _paint_annotations(
        self, painter: QPainter, plot: QRectF, lane: int, colormap: _Colormap
    ) -> None:
        line = QColor(colormap.ink)
        line.setAlpha(200)
        backdrop = QColor.fromRgb(int(colormap.colors[0]))
        backdrop.setAlpha(170)
        metrics = painter.fontMetrics()
        painter.save()
        painter.setClipRect(plot)
        # Spans first, so that what lies in them is drawn over them.
        order = sorted(
            range(len(self.annotations)),
            key=lambda i: not self._is_span(self.annotations[i]),
        )
        for index in order:
            annotation = self.annotations[index]
            if annotation.level in self.hidden_levels:
                continue
            box = self._annotation_rect(annotation, lane)
            if box is None:
                continue
            chosen = index == self.highlighted
            if self._is_span(annotation):
                self._paint_span(painter, plot, box, annotation, chosen, colormap)
                continue
            if annotation.edges == "hand":
                pen = QPen(_HAND, 2 if chosen else 1)
            elif annotation.edges:
                pen = QPen(colormap.ink if chosen else line, 2 if chosen else 1)
            elif chosen:
                pen = QPen(colormap.ink, 2)
            else:
                pen = QPen(line, 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            if annotation.level in self.hatched_levels:
                hatch = QColor(colormap.ink)
                hatch.setAlpha(70)
                painter.setBrush(QBrush(hatch, Qt.BrushStyle.BDiagPattern))
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(box.adjusted(0.5, 0.5, -0.5, -0.5))
            if annotation.flags:
                self._paint_flags(painter, box, annotation, backdrop, colormap)
            if not annotation.label:
                continue
            # Its name, inside it at the top, as far as there is room.
            text = metrics.elidedText(
                annotation.label, Qt.TextElideMode.ElideRight, int(box.width()) - 6
            )
            if not text or text == "…" or box.height() < metrics.height() + 2:
                continue
            tag = QRectF(
                box.left() + 1,
                box.top() + 1,
                metrics.horizontalAdvance(text) + 6,
                metrics.height() + 1,
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(backdrop)
            painter.drawRect(tag)
            painter.setPen(colormap.ink)
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _paint_span(
        self,
        painter: QPainter,
        plot: QRectF,
        box: QRectF,
        annotation: Annotation,
        chosen: bool,
        colormap: _Colormap,
    ) -> None:
        """A bar along the top of the spectrogram, with the label, over a band."""
        focal = "focal" in annotation.flags
        fill = QColor(_HAND if focal else colormap.ink)
        fill.setAlpha(40 if focal else 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRect(box)
        metrics = painter.fontMetrics()
        bar = QRectF(box.left(), plot.top(), box.width(), metrics.height() + 2)
        colour = QColor(_HAND if focal else colormap.ink)
        colour.setAlpha(230 if chosen else 140)
        painter.setBrush(colour)
        painter.drawRect(bar)
        if chosen:
            painter.setPen(QPen(colormap.ink, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(box.adjusted(1, 1, -1, -1))
        marks = "".join(self._mark(f) for f in sorted(annotation.flags))
        text = annotation.label + (f" {marks}" if marks else "")
        text = metrics.elidedText(
            text, Qt.TextElideMode.ElideRight, int(bar.width()) - 6
        )
        if text and text != "…":
            ink = QColor.fromRgb(int(colormap.colors[0]))
            painter.setPen(ink)
            painter.drawText(
                bar.adjusted(3, 0, -3, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                text,
            )

    def _mark(self, flag: str) -> str:
        return self.flag_marks.get(flag) or flag[:1].upper()

    def _paint_flags(
        self,
        painter: QPainter,
        box: QRectF,
        annotation: Annotation,
        backdrop: QColor,
        colormap: _Colormap,
    ) -> None:
        """The flags of a box, as letters at its bottom, as far as there is room."""
        metrics = painter.fontMetrics()
        marks = "".join(self._mark(f) for f in sorted(annotation.flags))
        width = metrics.horizontalAdvance(marks) + 4
        if width > box.width() - 2 or box.height() < 2 * metrics.height() + 4:
            return
        tag = QRectF(
            box.right() - width - 1,
            box.bottom() - metrics.height() - 2,
            width,
            metrics.height() + 1,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(backdrop)
        painter.drawRect(tag)
        painter.setPen(_HAND)
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, marks)

    def _paint_rough(
        self, painter: QPainter, plot: QRectF, lane: int, colormap: _Colormap
    ) -> None:
        """The rough box, dotted, in the lane of the channel last clicked in."""
        rough = self.rough
        if rough is None or self.channels[lane] != self.channel:
            return
        x0, x1 = self._x_of(rough.start), self._x_of(rough.stop)
        y0, y1 = self._y_of(rough.high, lane), self._y_of(rough.low, lane)
        line = QColor(colormap.ink)
        line.setAlpha(160)
        painter.save()
        painter.setClipRect(plot)
        painter.setPen(QPen(line, 1, Qt.PenStyle.DotLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(x0 + 0.5, y0 + 0.5, x1 - x0 - 1, y1 - y0 - 1))
        painter.restore()

    def _paint_preview(self, painter: QPainter, plot: QRectF, lane: int) -> None:
        """The parts a box would be split into: lightly filled, with their
        edges as lines that stand out of the band, to be seen in a narrow one."""
        if self.preview_channel not in (None, self.channels[lane]):
            return
        fill = QColor(_PREVIEW)
        fill.setAlpha(45)
        painter.save()
        painter.setClipRect(plot)
        painter.setPen(QPen(_PREVIEW, 2))
        out = 6  # pixels the lines stand out of the band
        for part in self.preview:
            x0, x1 = self._x_of(part.start), self._x_of(part.stop)
            y0, y1 = self._y_of(part.high, lane), self._y_of(part.low, lane)
            painter.fillRect(QRectF(x0 + 1, y0, max(x1 - x0 - 2, 0), y1 - y0), fill)
            for x in (x0, x1):
                painter.drawLine(QPointF(x, y0 - out), QPointF(x, y1 + out))
        painter.restore()

    def set_preview(self, parts: Sequence[Selection], channel: int | None) -> None:
        """Draw ``parts`` as where a box would be split, of ``channel``
        (``None``: of all); none if empty."""
        parts = tuple(parts)
        if (parts, channel) != (self.preview, self.preview_channel):
            self.preview, self.preview_channel = parts, channel
            self.update()

    def set_selection_channel(self, channel: int | None) -> None:
        """Draw the selection only in the lane of ``channel``; ``None``: in all."""
        if channel != self.selection_channel:
            self.selection_channel = channel
            self.update()

    def set_rough(self, rough: Selection | None) -> None:
        """Draw ``rough`` as a dotted box, or none."""
        if rough != self.rough:
            self.rough = rough
            self.update()

    def set_highlighted(self, index: int | None) -> None:
        """Draw the annotation with this index as chosen, or none."""
        if index != self.highlighted:
            self.highlighted = index
            self.update()

    # --- the guides ------------------------------------------------------

    def level_at(self, frame: float, frequency: float, channel: int) -> float | None:
        """The level that the picture shows at a time and frequency, in dB.

        Decibels relative to a sine as large as the recording can hold. It is
        the level of one pixel: of the frequency bin that ``frequency`` is
        in, as the mean or the highest, by the settings, of the windows read
        for that pixel's time. ``None`` where the picture shows nothing.
        """
        picture, sound = self._pictures.get(channel), self.sound
        if picture is None or sound is None or picture.stop <= picture.start:
            return None
        columns, nbins = picture.level.shape
        share = (frame - picture.start) / (picture.stop - picture.start)
        if not 0 <= share <= 1 or not 0 <= frequency <= sound.samplerate / 2:
            return None
        column = min(int(share * columns), columns - 1)
        if picture.gap[column]:
            return None
        row = round(frequency / (sound.samplerate / 2) * (nbins - 1))
        return float(picture.level[column, row])

    def calibration(self, channel: int) -> _Calibration | None:
        """What a channel says its samples stand for; see :class:`_Calibration`."""
        return _calibration(self.sound, channel)

    def _guides(self) -> tuple[float, float, int, QRectF, str] | None:
        """Where the guides cross: x, y, lane, and the box and text beside it.

        ``None`` if the pointer is not in a spectrogram.
        """
        x, y = self._pointer_x, self._pointer_y
        if not self.settings.guides or x is None or y is None or self.sound is None:
            return None
        lane = self._lane_at(y)
        plot = self._plot_rect(lane)
        if not plot.contains(x, y) or self.stop <= self.start:
            return None
        frequency = self._frequency_at(y, lane)
        text = f"{frequency / 1000:.2f} kHz"
        channel = self.channels[lane]
        level = self.level_at(self._frame_at(x), frequency, channel)
        calibration = self.calibration(channel)
        if level is not None and calibration is not None:
            text += f" · {level + calibration.offset:.1f} dB re {calibration.reference}"
        elif level is not None:
            text += f" · {level:.1f} dB"
        metrics = self.fontMetrics()
        width = metrics.horizontalAdvance(text) + 10
        height = metrics.height() + 4
        # Right above the crossing, or where there is room for it.
        left = x + 8 if x + 8 + width <= plot.right() else x - 8 - width
        top = y - 8 - height if y - 8 - height >= plot.top() else y + 8
        return x, y, lane, QRectF(left, top, width, height), text

    def _paint_guides(
        self,
        painter: QPainter,
        lanes: list[tuple[QRectF, QRectF]],
        colormap: _Colormap,
    ) -> None:
        found = self._guides()
        if found is None:
            return
        x, y, lane, box, text = found
        line = QColor(colormap.ink)
        line.setAlpha(140)
        for _, plot in lanes:  # the time, through all channels
            painter.fillRect(QRectF(round(x), plot.top(), 1, plot.height()), line)
        plot = lanes[lane][1]
        painter.fillRect(QRectF(plot.left(), round(y), plot.width(), 1), line)
        backdrop = QColor.fromRgb(int(colormap.colors[0]))
        backdrop.setAlpha(190)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(backdrop)
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(colormap.ink)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_name(
        self, painter: QPainter, plot: QRectF, channel: int, colormap: _Colormap
    ) -> None:
        """The name of a channel in a corner; lit if it is played.

        Of two that are played, it also says on which side each is heard.
        """
        assert self.sound is not None
        name = self.sound.channel_names[channel]
        played = self.played
        if len(played) == 2 and channel in played:
            name += " · left" if channel == played[0] else " · right"
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(name) + 16
        box = QRectF(plot.right() - width - 10, plot.top() + 10, width, 22)
        box.setHeight(min(box.height(), max(1.0, plot.height() - 12)))
        palette = self.palette()
        if channel in played:
            backdrop = palette.highlight().color()
            ink = palette.highlightedText().color()
        else:
            backdrop = QColor.fromRgb(int(colormap.colors[0]))
            backdrop.setAlpha(170)
            ink = QColor(colormap.ink)
        painter.save()
        painter.setClipRect(plot)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(backdrop)
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(ink)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
        painter.restore()

    def _paint_wave(
        self,
        painter: QPainter,
        wave: QRectF,
        picture: _Picture,
        x0: float,
        x1: float,
        label: str = "",
    ) -> None:
        n = len(picture.low)
        xs = x0 + (np.arange(n) + 0.5) * (x1 - x0) / n
        middle, half = wave.center().y(), wave.height() / 2 - 2
        highs = middle - picture.high / picture.amplitude * half
        lows = middle - picture.low / picture.amplitude * half
        outline = [QPointF(x, y) for x, y in zip(xs, highs, strict=True)]
        outline += [QPointF(x, y) for x, y in zip(xs[::-1], lows[::-1], strict=True)]
        color = self.palette().text().color()
        painter.save()
        painter.setClipRect(wave)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(color)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF(outline))
        painter.restore()
        if not label:
            return
        label = self._fitted_wave_label(label, picture, wave.height())
        painter.setPen(self.palette().windowText().color())
        painter.drawText(
            QRectF(0, wave.top(), _LEFT - 6, wave.height()),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
            label,
        )

    def _fitted_wave_label(self, label: str, picture: _Picture, height: float) -> str:
        """``label`` as there is room for it beside an oscillogram.

        A calibrated amount that is too long, such as ``1.2e+05 µPa``, goes
        on two lines, and where there is no room for those it gives way to
        decibels relative to full scale: better that than half a number.
        """
        metrics, room = self.fontMetrics(), _LEFT - 8
        if metrics.horizontalAdvance(label) <= room:
            return label
        value, _, unit = label.partition(" ")
        if (
            unit
            and height >= 2 * metrics.lineSpacing()
            and max(metrics.horizontalAdvance(t) for t in (value, unit)) <= room
        ):
            return f"{value}\n{unit}"
        return f"{20 * math.log10(picture.amplitude):.0f} dB"

    def _wave_label(self, channel: int, picture: _Picture | None = None) -> str:
        """What the height of the oscillogram of ``channel`` stands for.

        The largest sample in view: in decibels relative to full scale, or,
        for a channel that says what it measured, as that.
        """
        picture = picture or self._pictures.get(channel)
        if picture is None:
            return ""
        calibration = self.calibration(channel)
        if calibration is None:
            return f"{20 * math.log10(picture.amplitude):.0f} dB"
        # Short, for the room there is beside it.
        return f"{picture.amplitude * calibration.scale:.2g} {calibration.unit}"

    def _paint_time_axis(self, painter: QPainter, plot: QRectF) -> None:
        assert self.sound is not None
        rate = self.sound.samplerate
        seconds = (self.stop - self.start) / rate
        least = 110 * seconds / plot.width()
        step = next((s for s in _TIME_STEPS if s >= least), None)
        if step is None:
            step = 86400.0 * math.ceil(least / 86400)
        origin = self._origin()
        clock = self.sound.start_datetime is not None
        first = origin + self.start / rate
        tick = math.ceil(first / step) * step
        while tick <= first + seconds:
            x = self._x_of((tick - origin) * rate)
            painter.drawLine(QPointF(x, plot.bottom()), QPointF(x, plot.bottom() + 4))
            text = _clock(tick % 86400 if clock else tick, step)
            # Under its tick, but whole and clear of the unit at the sides.
            width = painter.fontMetrics().horizontalAdvance(text)
            left = min(max(x - width / 2, plot.left()), self.width() - width - 2)
            painter.drawText(
                QRectF(left, plot.bottom() + 5, width + 1, _BOTTOM - 5),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                text,
            )
            tick += step

    def _paint_selection(
        self,
        painter: QPainter,
        wave: QRectF,
        plot: QRectF,
        lane: int,
        colormap: _Colormap,
    ) -> None:
        x0, x1, y0, y1 = self._selection_rect(lane)
        painter.save()
        painter.setClipRect(plot)
        fill = QColor(colormap.ink)
        fill.setAlpha(25)
        painter.setBrush(fill)
        painter.setPen(colormap.ink)
        # Half a pixel in, so that the outline is one pixel wide.
        painter.drawRect(QRectF(x0 + 0.5, y0 + 0.5, x1 - x0 - 1, y1 - y0 - 1))
        if self._selecting is None:
            # A square on each side, in the middle of what is seen of it, if
            # there is room for the squares.
            left, right = max(x0, plot.left()), min(x1, plot.right())
            top, bottom = max(y0, plot.top()), min(y1, plot.bottom())
            x, y = (left + right) / 2, (top + bottom) / 2
            handles = []
            if right - left >= 4 * _HANDLE:
                handles += [(x, y0), (x, y1)]
            if bottom - top >= 4 * _HANDLE:
                handles += [(side, y) for side in (x0, x1) if left <= side <= right]
            painter.setBrush(colormap.ink)
            painter.setPen(QColor.fromRgb(int(colormap.colors[0])))
            half = _HANDLE / 2
            for x, y in handles:
                # Whole also where a side is at the edge of the picture.
                x = min(max(x, plot.left() + half), plot.right() - half)
                y = min(max(y, plot.top() + half), plot.bottom() - half)
                painter.drawRect(
                    QRectF(
                        round(x - _HANDLE / 2) + 0.5,
                        round(y - _HANDLE / 2) + 0.5,
                        _HANDLE - 1,
                        _HANDLE - 1,
                    )
                )
        painter.setClipRect(wave)
        fill = self.palette().highlight().color()
        fill.setAlpha(90)
        painter.fillRect(QRectF(x0, wave.top(), x1 - x0, wave.height()), fill)
        painter.restore()

    def _selection_labels(self, lane: int = 0) -> list[tuple[QRectF, str]]:
        """What to write at the selection in a spectrogram, and where.

        When it begins and ends, how long it is, and its highest and lowest
        frequency if it is a band: each near the side that it is of, outside
        the selection if there is room, where it is in the picture and not
        over another. What finds no such place is left out.
        """
        assert self.sound is not None and self.selection is not None
        selection, rate = self.selection, self.sound.samplerate
        plot = self._plot_rect(lane)
        x0, x1, y0, y1 = self._selection_rect(lane)
        if x1 <= plot.left() or x0 >= plot.right():
            return []
        origin, clock = self._origin(), self.sound.start_datetime is not None

        def time(frame: float) -> str:
            seconds = frame / rate
            return _clock((origin + seconds) % 86400 if clock else seconds, 0.001)

        # Where a text can be: before or after a place, above or below one.
        left, right = max(x0, plot.left()), min(x1, plot.right())
        middle = (left + right) / 2
        wanted: list[tuple[str, list[tuple[str, float, str, float]]]] = []
        if x0 >= plot.left():
            places = [("<", x0, "v", y1), (">", x0, "v", y1)]
            places += [("<", x0, "^", y1), (">", x0, "^", y1)]
            wanted.append((time(selection.start), places))
        if x1 <= plot.right():
            places = [(">", x1, "v", y1), ("<", x1, "v", y1)]
            places += [(">", x1, "^", y1), ("<", x1, "^", y1)]
            wanted.append((time(selection.stop), places))
        metrics = self.fontMetrics()
        height = metrics.height() + 2.0
        low, high = selection.low / 1000, selection.high / 1000
        if selection.low <= 0 and selection.high >= rate / 2:
            pass  # all frequencies: nothing to say
        elif y1 - y0 < 2 * height + 8:  # too flat for one above the other
            places = [(">", left, "^", y0), (">", left, "v", y1)]
            places += [("|", middle, "^", y0), ("|", middle, "v", y1)]
            places += [("<", right, "^", y0), ("<", right, "v", y1)]
            # Or beyond the times, if those are above or below it.
            places += [("|", middle, "v", y1 + height + 3)]
            places += [("|", middle, "^", y0 - height - 3)]
            wanted.append((f"{low:.2f} – {high:.2f} kHz", places))
        else:
            places = [("<", left, "v", y0), (">", right, "v", y0)]
            places += [(">", left, "v", y0)]
            wanted.append((f"{high:.2f} kHz", places))
            places = [("<", left, "^", y1), (">", right, "^", y1)]
            places += [(">", left, "^", y1)]
            wanted.append((f"{low:.2f} kHz", places))
        # In words below a minute, so that it is not taken for a time.
        seconds = (selection.stop - selection.start) / rate
        if seconds < 1:
            length = f"{seconds * 1000:.1f} ms"
        elif seconds < 60:
            length = f"{seconds:.3f} s"
        else:
            length = format_duration(seconds)
        places = [("|", middle, "^", y0), ("|", middle, "v", y0)]
        places += [("|", middle, "v", y1), (">", left, "^", y0)]
        # Or beyond what is said of the frequencies of a flat one.
        places += [("|", middle, "^", y0 - height - 3)]
        places += [("|", middle, "v", y1 + height + 3)]
        wanted.append((length, places))

        placed: list[tuple[QRectF, str]] = []
        for text, places in wanted:
            width = metrics.horizontalAdvance(text) + 10.0
            for side, x, level, y in places:
                x = {"<": x - 3 - width, ">": x + 3, "|": x - width / 2}[side]
                y = y - 3 - height if level == "^" else y + 3
                box = QRectF(round(x), round(y), width, height)
                if plot.contains(box) and not any(
                    box.intersects(other) for other, _ in placed
                ):
                    placed.append((box, text))
                    break
        return placed

    def _paint_selection_labels(
        self, painter: QPainter, plot: QRectF, lane: int, colormap: _Colormap
    ) -> None:
        backdrop = QColor.fromRgb(int(colormap.colors[0]))
        backdrop.setAlpha(170)
        painter.save()
        painter.setClipRect(plot)
        for box, text in self._selection_labels(lane):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(backdrop)
            painter.drawRoundedRect(box, 3, 3)
            painter.setPen(colormap.ink)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _scale_bar(self) -> tuple[float, float]:
        """Seconds that the scale bar stands for, and its length in pixels."""
        assert self.sound is not None
        seconds = (self.stop - self.start) / self.sound.samplerate
        duration = _round_duration(seconds / 5)
        return duration, duration / seconds * self._columns()

    def _paint_scale_bar(
        self, painter: QPainter, plot: QRectF, colormap: _Colormap
    ) -> None:
        duration, length = self._scale_bar()
        text = _duration(duration)
        metrics = painter.fontMetrics()
        width = max(length, metrics.horizontalAdvance(text))
        box = QRectF(
            plot.left() + 10, plot.top() + 10, width + 16, metrics.height() + 20
        )
        backdrop = QColor.fromRgb(int(colormap.colors[0]))
        backdrop.setAlpha(170)
        painter.save()
        painter.setClipRect(plot)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(backdrop)
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(colormap.ink)
        painter.drawText(
            QRectF(box.left(), box.top() + 4, box.width(), metrics.height()),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )
        left, y = box.center().x() - length / 2, box.bottom() - 8
        painter.fillRect(QRectF(left, y - 1, length, 2), colormap.ink)
        for x in (left, left + length - 1):
            painter.fillRect(QRectF(x, y - 4, 1, 8), colormap.ink)
        painter.restore()

    def _paint_frequency_axis(
        self, painter: QPainter, plot: QRectF, unit: bool = True
    ) -> None:
        assert self.sound is not None
        low, high = self.low, self.high
        step = _nice_step(30 * (high - low) / plot.height())
        frequency = math.ceil(low / step - 1e-9) * step
        while frequency <= high + 1e-9 * step:
            y = plot.bottom() - (frequency - low) / (high - low) * plot.height()
            painter.drawLine(QPointF(_LEFT - 4, y), QPointF(_LEFT, y))
            painter.drawText(
                QRectF(0, y - 10, _LEFT - 6, 20),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{frequency / 1000:g}",
            )
            frequency += step
        if not unit:
            return
        painter.drawText(
            QRectF(0, plot.bottom() + 5, _LEFT - 6, _BOTTOM - 5),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
            "kHz",
        )

    # --- events ----------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        if self.scan is not None and self.scan.width != self._columns():
            self._resized.start()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta()
        position = event.position()
        control = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if control or position.x() < _LEFT:
            # Frequencies: with Ctrl, or on their axis. Some systems turn the
            # wheel sideways when a key is held.
            lane = self._lane_at(position.y())
            plot = self._plot_rect(lane)
            y = min(max(position.y(), plot.top()), plot.bottom())
            turned = delta.y() or delta.x()
            if turned and self.sound is not None:
                self.zoom_band(0.75 ** (turned / 120), self._frequency_at(y, lane))
        elif delta.x() or event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.pan(-(delta.x() or delta.y()) / 1200)
        elif delta.y():
            self.zoom(0.75 ** (delta.y() / 120), self._frame_at(event.position().x()))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.sound is None:
            return
        x, y = event.position().x(), event.position().y()
        self._pressed_at = (x, y)
        lane = self._lane = self._lane_at(y)
        self.listen(self.channels[lane])
        modifiers = event.modifiers()
        time_only = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        if x < _LEFT and not modifiers:  # on a frequency axis
            self._drag_band = (y, self.low, self.high)
            return
        if time_only or modifiers & Qt.KeyboardModifier.ShiftModifier:
            plot = self._plot_rect(lane)
            x = min(max(x, plot.left()), plot.right())
            # With Ctrl and from an oscillogram all frequencies are selected.
            band = not time_only and y >= plot.top()
            frequency = self._frequency_at(y, lane) if band else None
            self._selecting = (x, y, self._frame_at(x), frequency)
            self._selecting_moved = False
            return
        time, side = self._sides_at(x, y)
        if self.selection is not None and (time or side):
            x0, x1, y0, y1 = self._selection_rect(lane)
            dx = (x0 if time == "start" else x1) - x
            dy = (y0 if side == "high" else y1) - y
            self._adjusting = (self.selection, time, side, dx, dy)
        else:
            self._drag = (x, self.start, self.stop)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._selecting is not None and not self._selecting_moved:
            self.clear_selection()  # a Shift-click or Ctrl-click
        made = self._selecting is not None and self._selecting_moved
        adjusted = self._adjusting is not None and self.selection != self._adjusting[0]
        x, y = event.position().x(), event.position().y()
        pressed, self._pressed_at = self._pressed_at, None
        click = (
            self._drag is not None
            and pressed is not None
            and abs(x - pressed[0]) < 3
            and abs(y - pressed[1]) < 3
        )
        was_selecting = self._selecting is not None
        self._drag = self._drag_band = self._selecting = self._adjusting = None
        if was_selecting:
            self.update()  # the squares are back
        self._point(x, y)
        if (made or adjusted) and self.selection is not None:
            self.selection_made.emit(made)
        elif click:
            self.clicked.emit(x, y)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.position().x() < _LEFT:  # on a frequency axis
            self.show_all_frequencies()

    def _point(self, x: float, y: float) -> None:
        """Show with the cursor what a drag from here would do."""
        time, frequency = self._sides_at(x, y)
        if x < _LEFT and self.sound is not None:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif time and frequency:
            falling = (time == "start") == (frequency == "high")
            self.setCursor(
                Qt.CursorShape.SizeFDiagCursor
                if falling
                else Qt.CursorShape.SizeBDiagCursor
            )
        elif time:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif frequency:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.unsetCursor()

    def _drag_side(self, x: float, y: float) -> None:
        """Move the sides that were taken hold of to the pointer.

        A side that is dragged past the one across becomes that one.
        """
        assert self._adjusting is not None and self.sound is not None
        was, time, frequency, dx, dy = self._adjusting
        plot = self._plot_rect(self._lane)
        start, stop, low, high = was.start, was.stop, was.low, was.high
        if time is not None:
            at = self._frame_at(min(max(x + dx, plot.left()), plot.right()))
            at = min(max(at, 0.0), float(self.sound.nframes))
            start, stop = (was.stop if time == "start" else was.start), at
        if frequency is not None:
            at = min(max(y + dy, plot.top()), plot.bottom())
            at = self._frequency_at(at, self._lane)
            at = min(max(at, 0.0), self.sound.samplerate / 2)
            low, high = (was.high if frequency == "low" else was.low), at
        if start != stop and low != high:  # else it would be let go of
            self.select(start, stop, low, high)

    def _drag_selection(self, x: float, y: float) -> None:
        assert self._selecting is not None
        x0, y0, frame, frequency = self._selecting
        if not self._selecting_moved and abs(x - x0) < 3 and abs(y - y0) < 3:
            return
        self._selecting_moved = True
        plot = self._plot_rect(self._lane)
        x = min(max(x, plot.left()), plot.right())
        if frequency is None:
            self.select(frame, self._frame_at(x))
        else:
            high = self._frequency_at(y, self._lane)
            self.select(frame, self._frame_at(x), frequency, high)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.sound is None or self.stop <= self.start:
            return
        position = event.position()
        if self._selecting is not None:
            self._drag_selection(position.x(), position.y())
        elif self._adjusting is not None:
            self._drag_side(position.x(), position.y())
        elif self._drag_band is not None:
            y, low, high = self._drag_band
            height = self._plot_rect(self._lane).height()
            shift = (position.y() - y) / height * (high - low)
            self.set_band(low + shift, high + shift)
        elif self._drag is None:
            self._point(position.x(), position.y())
        if self._drag is not None:
            x, start, stop = self._drag
            shift = (x - position.x()) / self._columns() * (stop - start)
            self.set_view(start + shift, stop + shift)
        self._point_line(position.x(), position.y())
        lane = self._lane_at(position.y())
        plot = self._plot_rect(lane)
        frame = min(max(self._frame_at(position.x()), self.start), self.stop)
        seconds = frame / self.sound.samplerate
        step = (self.stop - self.start) / self.sound.samplerate / self._columns()
        when = self.sound.start_datetime
        if when is not None:
            at = when + timedelta(seconds=seconds)
            self.pointer = f"{at:%Y-%m-%d} " + _clock(
                (self._origin() + seconds) % 86400, step
            )
        else:
            self.pointer = _clock(seconds, step)
        if plot.top() <= position.y() <= plot.bottom():
            frequency = self._frequency_at(position.y(), lane)
            self.pointer += f", {frequency / 1000:.2f} kHz"
        self.changed.emit()

    def _point_line(self, x: float | None, y: float | None = None) -> None:
        """Move the lines that follow the pointer: through all channels, or
        the guides."""
        before = self._guides()
        old, self._pointer_x, self._pointer_y = self._pointer_x, x, y
        if self.settings.guides:
            for found in (before, self._guides()):  # only where they were and are
                if found is not None:
                    at_x, at_y, _, box, _ = found
                    self.update(int(at_x) - 2, 0, 5, self.height())
                    self.update(0, int(at_y) - 2, self.width(), 5)
                    self.update(box.toAlignedRect().adjusted(-2, -2, 2, 2))
        elif len(self.channels) > 1:
            for at in (old, x):  # only where the line was and is
                if at is not None:
                    self.update(int(at) - 2, 0, 5, self.height())

    def event(self, event: QEvent) -> bool:
        # Pointing at an annotation says what it is.
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            index = self.annotation_at(event.pos().x(), event.pos().y())
            text = "" if index is None else self.describe_annotation(index)
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._point_line(None)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        control = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        if control and key == Qt.Key.Key_Up:
            self.zoom_band(0.5)
        elif control and key == Qt.Key.Key_Down:
            self.zoom_band(2.0)
        elif key == Qt.Key.Key_PageUp:
            self.pan_band(0.2)
        elif key == Qt.Key.Key_PageDown:
            self.pan_band(-0.2)
        elif key == Qt.Key.Key_Left:
            self.pan(-0.2)
        elif key == Qt.Key.Key_Right:
            self.pan(0.2)
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(0.5)
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Minus):
            self.zoom(2.0)
        elif key == Qt.Key.Key_Home:
            self.show_all()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.zoom_to_selection(band=bool(shift))
        elif key == Qt.Key.Key_Escape:
            self.clear_selection()
        else:
            super().keyPressEvent(event)


class Source:
    """Where the readers of a panel get the recording from.

    The picture, the measurements, the player and the saver each read in a
    thread of their own. Of a file each opens a Sound for itself, and closes
    it. A Sound that was handed over is read by all of them, and is left open:
    it is not the panel's to close.

    A tool that reads the recording itself does the same: :meth:`open` once,
    and :meth:`close` on this same source when it is done or when the panel
    shows something else.
    """

    def __init__(self, path: Path | None = None, sound: Sound | None = None) -> None:
        self.path, self.sound = path, sound

    def open(self) -> Sound:
        """A Sound to read the recording from, for one reader."""
        if self.sound is not None:
            return self.sound
        assert self.path is not None
        return open_sound(self.path)

    def close(self, sound: Sound) -> None:
        """Let go of a Sound that :meth:`open` gave."""
        if sound is not self.sound:
            sound.close()

    @property
    def name(self) -> str:
        """What to call the recording, in a title."""
        if self.path is not None:
            return self.path.name
        path = getattr(self.sound, "path", None)
        return Path(path).name if path else type(self.sound).__name__

    @property
    def save_stem(self) -> Path:
        """Folder and beginning of the name of a file to save a part in."""
        path = self.path or getattr(self.sound, "path", None)
        if not path:
            return Path.cwd() / "sound"
        path = Path(path)
        stem = path.name.removesuffix(".sound.yaml")
        return path.with_name(Path(stem).stem if stem == path.name else stem)


class _TickMenu(QMenu):
    """A menu that stays open while things in it are ticked."""

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        action = self.activeAction()
        if action is not None and action.isCheckable() and action.isEnabled():
            action.trigger()
        else:
            super().mouseReleaseEvent(event)


class SelectionInfo(QLabel):
    """Two lines on what is selected in a view: where it is, and measurements.

    The measurements are read from the file by a thread of this widget, from
    a Sound of its own, so that they wait for nothing and nothing for them.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # As for the status line: its text must not ask for room.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setToolTip(
            "Levels are in decibels relative to a sine as large as the "
            "recording can hold.\nThe level is that of the selected "
            "frequencies; the largest sample is of all frequencies.\n"
            "For a channel whose sidecar gives it a scale and a unit, they "
            "are of what was measured:\nthe level relative to what is "
            "written after it, the largest sample in the unit."
        )
        self.hide()
        self._key: tuple | None = None
        self._source: Source | None = None
        self._sound: Sound | None = None
        self._worker: _Worker | None = None
        self._scan: Scan | None = None
        self._where = ""
        self._delay = QTimer(self)  # not for every pixel of a drag
        self._delay.setSingleShot(True)
        self._delay.setInterval(150)
        self._delay.timeout.connect(self._start)
        self._poll = QTimer(self)
        self._poll.setInterval(40)
        self._poll.timeout.connect(self._look)

    def show_for(self, source: Source | None, view: SpectrogramView) -> None:
        """Describe what is selected in ``view``, which shows ``source``."""
        sound, selection, settings = view.sound, view.selection, view.settings
        key = None
        if source and sound and selection and settings.selection_info:
            key = (source, selection, view.channels, settings.nfft, settings.padding)
        if key == self._key:
            return
        self._key = key
        self._scan = None
        self._poll.stop()
        if key is None or sound is None or selection is None:
            self._delay.stop()
            self.hide()
            return
        rate = sound.samplerate
        origin = view._origin()
        clock = sound.start_datetime is not None
        begin, end = (
            _clock((origin + frame / rate) % 86400 if clock else frame / rate, 0.001)
            for frame in (selection.start, selection.stop)
        )
        length = (selection.stop - selection.start) / rate
        self._where = (
            f"Selected {begin} – {end} · {format_duration(length)} · "
            f"frames {round(selection.start)}–{round(selection.stop)}"
        )
        if selection.low > 0 or selection.high < rate / 2:
            self._where += (
                f" · {selection.low / 1000:.2f} – {selection.high / 1000:.2f} kHz"
            )
        self.setText(f"{self._where}\nMeasuring…")
        self.show()
        self._delay.start()

    def _start(self) -> None:
        if self._key is None:
            return
        source, selection, channels, nfft, padding = self._key
        try:
            if self._sound is None or self._source is not source:
                self.close_sound(keep=True)
                self._sound, self._source = source.open(), source
            self._scan = measuring_scan(
                self._sound,
                selection.start,
                selection.stop,
                channels=channels,
                nfft=nfft,
                padding=padding,
            )
        except Exception as e:  # anything a broken file can throw
            self.setText(f"{self._where}\n⚠ {e}")
            return
        if self._worker is None:
            self._worker = _Worker()
        self._worker.submit(self._scan)
        self._poll.start()

    def _look(self) -> None:
        scan, worker = self._scan, self._worker
        if scan is None or worker is None or self._key is None:
            self._poll.stop()
        elif worker.error:
            self._poll.stop()
            self.setText(f"{self._where}\n⚠ {worker.error}")
        elif scan.done:
            self._poll.stop()
            selection = self._key[1]
            lines = []
            for channel, snap in zip(scan.channels, scan.snapshots(), strict=True):
                found = measure(scan, snap, selection.low, selection.high)
                if found is None:
                    lines = ["Nothing was recorded here."]
                    break
                calibration = _calibration(scan.sound, channel)
                if calibration is None:
                    level = f"{found.band_level:.1f} dB"
                    largest = f"{found.peak_level:.1f} dB"
                else:
                    level = (
                        f"{found.band_level + calibration.offset:.1f} dB "
                        f"re {calibration.reference}"
                    )
                    largest = calibration.amount(10 ** (found.peak_level / 20))
                text = (
                    f"Peak frequency {found.peak_frequency / 1000:.2f} kHz · "
                    f"level {level} · largest sample {largest}"
                )
                if found.share < 1:
                    text += f" · estimated from {100 * found.share:.2g} % of it"
                if len(scan.channels) > 1:  # a line for each, by its name
                    text = f"{scan.sound.channel_names[channel]}: {text}"
                lines.append(text)
            self.setText("\n".join([self._where, *lines]))

    def finish(self, timeout: float = 30.0) -> bool:
        """Wait for the measurements; returns whether they are there."""
        if self._delay.isActive():
            self._delay.stop()
            self._start()
        deadline = time.monotonic() + timeout
        while self._poll.isActive() and time.monotonic() < deadline:
            self._look()
            time.sleep(0.002)
        return self._key is not None and not self._poll.isActive()

    def close_sound(self, keep: bool = False) -> None:
        """Let go of the file; with ``keep`` what is described stays."""
        if self._worker is not None:
            self._worker.stop()  # ends the reading first
            self._worker = None
        if self._sound is not None and self._source is not None:
            self._source.close(self._sound)
        self._sound = self._source = None
        if not keep:
            self._key = self._scan = None
            self._delay.stop()
            self._poll.stop()
            self.hide()


class _Stopped(Exception):
    """Saving was stopped by the user."""


class _Saver(threading.Thread):
    """Writes a stretch of a recording to a new file, away from the window.

    It reads from what ``source`` gives it. ``done`` and ``total`` say how far it
    is; when it has ended, ``error`` says what went wrong, if anything, and
    ``stopped`` whether that was :meth:`stop`.
    """

    def __init__(
        self,
        source: Source,
        target: Path,
        start: int,
        stop: int,
        *,
        fill: float | None,
        overwrite: bool,
    ) -> None:
        super().__init__(daemon=True)
        self.source, self.target = source, target
        self.frames = (start, stop)
        self.fill, self.overwrite = fill, overwrite
        self.done, self.total = 0, stop - start
        self.error = ""
        self.stopped = False
        self._stop_asked = threading.Event()

    def stop(self) -> None:
        self._stop_asked.set()

    def _progress(self, done: int, total: int) -> None:
        self.done = done
        if self._stop_asked.is_set():
            raise _Stopped

    def run(self) -> None:
        try:
            sound = self.source.open()
            try:
                sound.write(
                    self.target,
                    *self.frames,
                    fill=self.fill,
                    overwrite=self.overwrite,
                    progress=self._progress,
                )
            finally:
                self.source.close(sound)
        except _Stopped:
            self.stopped = True
        except Exception as e:  # anything a file or a disk can throw
            self.error = str(e) or type(e).__name__


class BrowserPanel(QStackedWidget):
    """One recording to look at, with what to do with it in a bar above it.

    A widget for any window: it shows either the recording or a message.
    :attr:`changed` is emitted whenever it shows something else, and
    :attr:`saved` with its path when a file has been written. The settings
    of the picture are in a panel on the right that :attr:`settings_action`
    shows and hides; :meth:`restore` makes them last between sessions.

    For tools
    ---------
    A program that adds to the panel, as ``soundlab`` adds its annotation
    mode, uses these and nothing whose name starts with ``_``:

    - what is shown: :attr:`sound`, :attr:`source` (see :class:`Source`),
      :attr:`view` (the :class:`SpectrogramView`, with what it draws and
      says), :meth:`show_channels`, and the signal :attr:`changed`;
    - the annotations: :attr:`annotations`, :attr:`annotations_file`,
      :attr:`annotations_error`, :meth:`store_annotations`,
      :meth:`remove_annotation`, :meth:`select_annotation`, :meth:`undo`,
      :meth:`redo`, and the signal :attr:`annotations_changed`;
    - settings that an annotations file keeps for the tool, which the panel
      does not look into: :attr:`annotation_settings`,
      :meth:`set_annotation_settings`, :meth:`refuse_annotations`, and the
      signal :attr:`annotation_settings_changed`;
    - room in the panel: :meth:`add_below_view`, :meth:`add_settings`,
      :meth:`add_status` and :meth:`refresh_status`;
    - what lasts between sessions: :attr:`store`, and the signals
      :attr:`restored` and :attr:`settings_changed`.
    """

    changed = Signal()
    saved = Signal(Path)
    #: Emitted when the annotations are other ones: read, written or undone.
    annotations_changed = Signal()
    #: Emitted when :attr:`annotation_settings` are other ones.
    annotation_settings_changed = Signal()
    #: Emitted when the settings of the picture have been changed.
    settings_changed = Signal()
    #: Emitted when :meth:`restore` has taken what a store keeps.
    restored = Signal()

    def __init__(self, hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path: Path | None = None  # of a file; not of a Sound that was given
        self.source: Source | None = None
        self.sound: Sound | None = None
        self.title = ""
        self._store: QSettings | None = None

        self.view = SpectrogramView()
        self.info = SelectionInfo()
        self.status = QLabel()
        self.channel = QPushButton()
        self.channel.setMenu(_TickMenu(self.channel))
        self.channel.setToolTip(
            "The channels that are shown, one below the other.\n"
            "Of several, the one last clicked in is the one that is played;\n"
            "with Stereo in the settings, it and the one below it are."
        )
        self._channel_actions: list[QAction] = []
        self.view.listened.connect(self._listen)

        self.player = Player(self)
        self._play_sound: Sound | None = None  # the player reads one of its own
        self._play_band: tuple[float, float] | None = None
        self.play_action = QAction(self)
        self.play_action.setShortcut(QKeySequence(Qt.Key.Key_Space))
        self.play_action.triggered.connect(self.toggle_play)
        self.stop_action = QAction("Stop", self)
        self.stop_action.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaStop)
        )
        self.stop_action.setToolTip("Stop playing")
        self.stop_action.triggered.connect(self.player.stop)
        transport = []
        for act in (self.play_action, self.stop_action):
            # Only with the keyboard in this panel: Space means much elsewhere.
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.addAction(act)
            button = QToolButton()
            button.setDefaultAction(act)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            transport.append(button)
        self.player.moved.connect(self._follow_player)
        self.player.changed.connect(self._sync_player)

        self.save_action = QAction("&Save selection as…", self)
        self.save_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.save_action.setToolTip(
            "Write the selected time, of all channels and all frequencies, "
            "to a new WAVE file"
        )
        self.save_action.triggered.connect(self.choose_save)
        self.save_action.setEnabled(False)
        self._saver: _Saver | None = None
        self._saving: QProgressDialog | None = None
        self._saved = ""  # what the status line says of the last file written
        self._saved_selection: Selection | None = None
        self._save_poll = QTimer(self)
        self._save_poll.setInterval(50)
        self._save_poll.timeout.connect(self._look_at_saving)

        #: The file that the annotations of the recording are kept in, if it
        #: is a recording that has a file; and what they are.
        self.annotations_file: Path | None = None
        self.annotations: list[Annotation] = []
        #: The settings that the annotations file keeps of the recording, by
        #: name (its ``snap``); ``None`` if it keeps none. They are those of
        #: the program that finds edges in the sound: they are kept as they
        #: are, and written back with the annotations.
        self.annotation_settings: Mapping[str, Any] | None = None
        # Other keys of the annotations file, written back as they were.
        self._annotations_extra: Mapping[str, Any] = {}
        #: Why the annotations file is not used, or ``""``. It is not written
        #: then: it is someone's work.
        self.annotations_error = ""
        # What tools add to the status line: see :meth:`add_status`.
        self._status_notes: list[Callable[[], str]] = []
        #: Kept apart from the others: annotations are then read from and
        #: written to ``<stem>.<variant>.annot.json``. See
        #: :func:`sound.annotations_path`; set it before a recording is opened.
        self.variant: str | None = None
        # What the annotations were before each change, and after each undo.
        self._undone: list[list[Annotation]] = []
        self._redone: list[list[Annotation]] = []
        self.undo_action = QAction("&Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.undo)
        self.redo_action = QAction("&Redo", self)
        self.redo_action.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        self.redo_action.triggered.connect(self.redo)
        for act in (self.undo_action, self.redo_action):
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            act.setEnabled(False)
            self.addAction(act)
        self.annotate_action = QAction("&Annotate selection…", self)
        self.annotate_action.setShortcut(QKeySequence("Ctrl+L"))
        self.annotate_action.setToolTip(
            "Keep what is selected, with a label and a note, in the "
            "annotations file beside the recording"
        )
        self.annotate_action.triggered.connect(self.choose_annotation)
        self.annotate_action.setEnabled(False)
        self.raven_action = QAction("Export annotations for &Raven…", self)
        self.raven_action.setToolTip(
            "Write the annotations as a selection table, in seconds and "
            "hertz, that Raven opens on the recording"
        )
        self.raven_action.triggered.connect(self.choose_raven_export)
        self.raven_action.setEnabled(False)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._show_view_menu)

        self.settings_action = QAction("Settings", self)
        self.settings_action.setCheckable(True)
        self.settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self.settings_action.setToolTip(
            "Show or hide the settings of the picture, on the right (Ctrl+,)"
        )
        self.settings_action.toggled.connect(self._show_settings)
        self.addAction(self.settings_action)
        settings_button = QToolButton()
        settings_button.setDefaultAction(self.settings_action)

        controls = QHBoxLayout()
        for button in transport:
            controls.addWidget(button)
        controls.addSpacing(12)
        controls.addWidget(QLabel("Channel"))
        controls.addWidget(self.channel)
        controls.addStretch(1)
        controls.addWidget(settings_button)

        self.settings_panel = self._build_settings()
        self._settings_width = self.settings_panel.minimumWidth()
        self.settings_panel.hide()
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.view)
        self.splitter.addWidget(self.settings_panel)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(0, 1)  # the window's width is the view's
        self.splitter.setStretchFactor(1, 0)
        self.splitter.splitterMoved.connect(self._divider_moved)

        # The text changes while reading; its width must not ask for room, or
        # it resizes the view, which starts the reading again, without end.
        self.status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.view.changed.connect(self._view_changed)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(controls)
        layout.addWidget(self.splitter, 1)
        # What tools put below the picture: see :meth:`add_below_view`.
        self._below_view = QVBoxLayout()
        self._below_view.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self._below_view)
        layout.addWidget(self.info)
        layout.addWidget(self.status)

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

    def _view_changed(self) -> None:
        text = self.view.describe()
        # What was saved, for as long as that is what is selected.
        if self._saved and self.view.selection == self._saved_selection:
            text = f"{self._saved} · {text}"
        if self.player.error:
            text = f"⚠ {self.player.error} · {text}"
        if self.annotations_error:
            text = f"⚠ {self.annotations_error} · {text}"
        for note in reversed(self._status_notes):
            said = note()
            if said:
                text = f"{said} · {text}"
        self.status.setText(text)
        self.info.show_for(self.source, self.view)
        self.annotate_action.setEnabled(
            self.sound is not None
            and self.view.selection is not None
            and self.annotations_file is not None
            and not self.annotations_error
        )
        self.raven_action.setEnabled(self.sound is not None and bool(self.annotations))
        self.undo_action.setEnabled(bool(self._undone))
        self.redo_action.setEnabled(bool(self._redone))
        self.save_action.setEnabled(
            self.sound is not None
            and self.view.selection is not None
            and self._saver is None
        )

    def _fill_channels(self, names: Sequence[str]) -> None:
        """Offer the channels of a sound to choose from; the first is shown."""
        menu = self.channel.menu()
        menu.clear()
        everything = menu.addAction("All channels")
        everything.setEnabled(len(names) > 1)
        everything.triggered.connect(lambda: self.show_channels(range(len(names))))
        menu.addSeparator()
        self._channel_actions = []
        for name in names:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.triggered.connect(self._channels_ticked)
            self._channel_actions.append(action)
        self.show_channels([0])

    def _channels_ticked(self) -> None:
        ticked = [i for i, a in enumerate(self._channel_actions) if a.isChecked()]
        # The last one cannot be taken away: its tick is put back.
        self.show_channels(ticked or self.view.channels)

    def show_channels(self, channels: Iterable[int]) -> None:
        """Show these channels of the sound, one below the other."""
        actions = self._channel_actions
        shown = sorted({c for c in channels if 0 <= c < len(actions)})
        if not shown:
            return
        for index, action in enumerate(actions):
            action.setChecked(index in shown)
        if len(shown) == len(actions) > 1:
            text = "All channels"
        elif len(shown) <= 3:
            text = ", ".join(actions[c].text() for c in shown)
        else:
            text = f"{len(shown)} channels"
        self.channel.setText(text)
        self.view.set_channels(shown)
        self._view_changed()

    def _listen(self) -> None:
        if self.player.feed is not None:
            self.player.feed.channels = self.view.played  # heard from here on

    # --- annotations -----------------------------------------------------

    def _load_annotations(self) -> None:
        """Take the annotations of the recording that is shown from their file."""
        self.annotations, self.annotations_error = [], ""
        self.annotation_settings, self._annotations_extra = None, {}
        path = self.source.path if self.source else None
        path = path or getattr(self.sound, "path", None)  # of a Sound that was given
        self.annotations_file = annotations_path(path, self.variant) if path else None
        if self.annotations_file is not None and self.annotations_file.exists():
            try:
                read = read_annotation_file(self.annotations_file)
                self.annotations = list(read.annotations)
                self.annotation_settings = read.snap
                self._annotations_extra = read.extra
            except (OSError, ValueError) as e:
                # Not written over then: it is someone's work.
                self.annotations_error = f"Annotations cannot be read: {e}"
        self._undone, self._redone = [], []
        self.view.set_annotations(self.annotations)
        self.annotations_changed.emit()
        self.annotation_settings_changed.emit()

    def set_annotation_settings(self, settings: Mapping[str, Any] | None) -> bool:
        """Keep other settings of the recording in its annotations file.

        They are the settings by name of the program that finds edges (the
        ``snap`` of the file), or ``None`` for none. They are written at
        once, without what can be undone: they say how annotations are to be
        made, not what they are. Returns whether they were kept; not if the
        file could not be read, since it is not written over then.
        """
        if self.annotations_error:
            return False
        settings = None if settings is None else dict(settings)
        file = self.annotations_file
        if file is not None and (
            settings is not None or self.annotations or file.exists()
        ):
            try:
                write_annotations(
                    file,
                    self.annotations,
                    snap=settings,
                    extra=self._annotations_extra,
                )
            except (OSError, ValueError) as e:
                QMessageBox.warning(
                    self, "Annotations", f"The settings were not saved.\n\n{e}"
                )
                return False
        self.annotation_settings = settings
        self.annotation_settings_changed.emit()
        return True

    def refuse_annotations(self, reason: str) -> None:
        """Do not use the annotations file of the recording, and say why.

        For a tool that finds in the file what it cannot work with, such as
        settings that are not its own: the annotations are not shown and the
        file is not written, as when it cannot be read.
        """
        self.annotations = []
        self.annotation_settings, self._annotations_extra = None, {}
        self.annotations_error = f"Annotations cannot be read: {reason}"
        self._undone, self._redone = [], []
        self.view.set_annotations(self.annotations)
        self.annotations_changed.emit()
        self.annotation_settings_changed.emit()
        self._view_changed()

    def store_annotations(
        self, annotations: Sequence[Annotation], *, undoing: bool = False
    ) -> bool:
        """Write ``annotations`` to the file and show them; returns whether.

        They replace those there are, in the order given. What there was
        before can be had back with :meth:`undo`, unless this is an undo or
        redo itself (``undoing``).
        """
        if self.annotations_file is None or self.annotations_error:
            return False
        try:
            write_annotations(
                self.annotations_file,
                annotations,
                snap=self.annotation_settings,
                extra=self._annotations_extra,
            )
        except (OSError, ValueError) as e:
            QMessageBox.warning(
                self, "Annotations", f"The annotations were not saved.\n\n{e}"
            )
            return False
        if not undoing:
            self._undone.append(self.annotations)
            self._redone = []
        self.annotations = list(annotations)
        self.view.set_annotations(self.annotations)
        self.annotations_changed.emit()
        self._view_changed()
        return True

    def undo(self) -> bool:
        """Take back the last change to the annotations; returns whether."""
        if not self._undone:
            return False
        before, now = self._undone[-1], self.annotations
        if not self.store_annotations(before, undoing=True):
            return False
        self._undone.pop()
        self._redone.append(now)
        self._view_changed()
        return True

    def redo(self) -> bool:
        """Make again the change last taken back by :meth:`undo`."""
        if not self._redone:
            return False
        after, now = self._redone[-1], self.annotations
        if not self.store_annotations(after, undoing=True):
            return False
        self._redone.pop()
        self._undone.append(now)
        self._view_changed()
        return True

    def annotate(self, label: str = "", note: str = "") -> bool:
        """Keep what is selected as an annotation; returns whether it was.

        It is written at once to the annotations file beside the recording,
        which is made if there was none. The annotation is of all channels.
        """
        selection, sound = self.view.selection, self.sound
        if sound is None or selection is None:
            return False
        annotation = Annotation.of(
            sound,
            selection.start,
            selection.stop,
            selection.low,
            selection.high,
            label=label,
            note=note,
        )
        kept = sorted([*self.annotations, annotation], key=lambda a: (a.start, a.stop))
        return self.store_annotations(kept)

    def remove_annotation(self, index: int) -> bool:
        """Take an annotation out of the file; returns whether it was."""
        if not 0 <= index < len(self.annotations):
            return False
        kept = self.annotations[:index] + self.annotations[index + 1 :]
        return self.store_annotations(kept)

    def select_annotation(self, index: int) -> None:
        """Select what an annotation marks."""
        if self.sound is None or not 0 <= index < len(self.annotations):
            return
        a, rate = self.annotations[index], self.sound.samplerate
        if a.low is None or a.high is None:
            self.view.select(a.start, a.stop)
        else:
            self.view.select(a.start, a.stop, a.low * rate, a.high * rate)

    def edit_annotation(self, index: int, label: str, note: str) -> bool:
        """Give an annotation another label and note; returns whether it was.

        What it marks stays as it is, and so do columns of the file that are
        not the browser's.
        """
        if not 0 <= index < len(self.annotations):
            return False
        kept = list(self.annotations)
        kept[index] = dataclasses.replace(kept[index], label=label.strip(), note=note)
        return self.store_annotations(kept)

    def _ask_annotation(
        self, title: str, label: str = "", note: str = ""
    ) -> tuple[str, str] | None:
        """Ask for a label and a note; ``None`` if the user would rather not."""
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        label_box = QComboBox()
        label_box.setEditable(True)
        # Those used before in this recording, the last one first.
        used = dict.fromkeys(a.label for a in reversed(self.annotations) if a.label)
        label_box.addItems(list(used))
        label_box.setCurrentText(label)
        note_line = QLineEdit(note)
        form = QFormLayout()
        form.addRow("Label", label_box)
        form.addRow("Note", note_line)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addLayout(form)
        layout.addWidget(buttons)
        label_box.setFocus()
        label_box.lineEdit().selectAll()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return label_box.currentText(), note_line.text()

    def choose_annotation(self) -> None:
        """Ask for a label and a note for what is selected, and keep it."""
        if not self.annotate_action.isEnabled():
            return
        answer = self._ask_annotation("Annotate selection")
        if answer is not None:
            self.annotate(*answer)

    def choose_edit(self, index: int) -> None:
        """Ask for another label and note for an annotation, and keep them."""
        if not 0 <= index < len(self.annotations) or self.annotations_error:
            return
        annotation = self.annotations[index]
        answer = self._ask_annotation(
            "Edit annotation", annotation.label, annotation.note
        )
        if answer is not None and answer != (annotation.label, annotation.note):
            self.edit_annotation(index, *answer)

    def export_raven(self, target: str | Path) -> bool:
        """Write the annotations as a selection table of Raven; returns whether.

        As :func:`sound.write_raven_selections` does it: in seconds and hertz
        by the sample rate that the files state, which is what Raven reads.
        """
        if self.sound is None or not self.annotations:
            return False
        target = Path(target)
        try:
            write_raven_selections(target, self.annotations, self.sound)
        except OSError as e:
            QMessageBox.warning(
                self, "Export annotations for Raven", f"Nothing was written.\n\n{e}"
            )
            return False
        count = len(self.annotations)
        said = (
            f"Exported {count} annotation{'' if count == 1 else 's'} to {target.name}"
        )
        rate = file_samplerate(self.sound)
        if rate != self.sound.samplerate:
            # Not the seconds and hertz that are shown here.
            said += f", by the {rate:,.6g} Hz of the files as Raven reads them"
        self._saved, self._saved_selection = said, self.view.selection
        self._view_changed()
        return True

    def choose_raven_export(self) -> None:
        """Ask where to write the selection table for Raven, and write it."""
        if self.annotations_file is None or not self.annotations:
            return
        suggestion = raven_selections_path(self.annotations_file)
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Export annotations for Raven",
            str(suggestion),
            "Raven selection tables (*.txt)",
        )
        if name:
            self.export_raven(name)

    def _show_view_menu(self, position) -> None:
        """The menu of the right mouse button in the picture."""
        if self.sound is None:
            return
        menu = QMenu(self.view)
        index = self.view.annotation_at(position.x(), position.y())
        if index is not None:
            annotation = self.annotations[index]
            name = f"“{annotation.label}”" if annotation.label else "annotation"
            menu.addAction(f"Select {name}", lambda: self.select_annotation(index))
            menu.addAction("Edit label and note…", lambda: self.choose_edit(index))
            menu.addAction(f"Remove {name}", lambda: self.remove_annotation(index))
            menu.addSeparator()
            menu.addAction(self.view.describe_annotation(index)).setEnabled(False)
            menu.addSeparator()
        menu.addAction(self.annotate_action)
        menu.exec(self.view.mapToGlobal(position))

    # --- saving ----------------------------------------------------------

    def choose_save(self) -> None:
        """Ask where to save what is selected, and save it there."""
        view, sound = self.view, self.sound
        if sound is None or self.source is None or view.selection is None:
            return
        # Named after the recording and when the selection starts.
        seconds = view.selection.start / sound.samplerate
        if sound.start_datetime is not None:
            seconds = (view._origin() + seconds) % 86400
        when = _clock(seconds, 1).replace(":", "")
        stem = self.source.save_stem
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Save selection as",
            str(stem.with_name(f"{stem.name}_{when.zfill(6)}.wav")),
            "WAVE files (*.wav)",
        )
        if not name:
            return
        target = Path(name)
        if not target.suffix:
            target = target.with_suffix(".wav")
        fill = None
        start, stop = self._frames_selected()
        covered = sum(
            max(0, min(e.stop, stop) - max(e.start, start)) for e in sound.coverage
        )
        if covered < stop - start:
            answer = QMessageBox.question(
                self,
                "Save selection as",
                "In a part of what is selected nothing was recorded.\n\n"
                "Write silence there?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            fill = 0
        # The dialog has asked about a file that exists; not about a sidecar.
        self.save_selection(target, overwrite=target.exists(), fill=fill)

    def _frames_selected(self) -> tuple[int, int]:
        assert self.view.selection is not None
        return math.floor(self.view.selection.start), math.ceil(
            self.view.selection.stop
        )

    def save_selection(
        self, target: str | Path, *, overwrite: bool = False, fill: float | None = None
    ) -> bool:
        """Start writing the selected time to ``target``; returns whether it did.

        All channels and all frequencies are written, as
        :meth:`sound.Sound.write` does it. The writing goes on while a window
        shows how far it is; :attr:`saved` is emitted when the file is there.
        """
        if self.sound is None or self.source is None or self.view.selection is None:
            return False
        if self._saver is not None:
            return False
        start, stop = self._frames_selected()
        self._saved = ""
        self._saved_selection = self.view.selection
        self._saver = _Saver(
            self.source, Path(target), start, stop, fill=fill, overwrite=overwrite
        )
        self._saving = QProgressDialog(
            f"Saving to {Path(target).name}…", "Stop", 0, 1000, self
        )
        self._saving.setWindowTitle("Save selection as")
        self._saving.setWindowModality(Qt.WindowModality.WindowModal)
        self._saving.setMinimumDuration(400)  # not for what is done at once
        self._saving.setAutoClose(False)
        self._saving.setAutoReset(False)
        self._saving.canceled.connect(self._saver.stop)
        self._saver.start()
        self._save_poll.start()
        self._view_changed()
        return True

    def _look_at_saving(self) -> None:
        saver, dialog = self._saver, self._saving
        if saver is None:
            self._save_poll.stop()
            return
        if saver.is_alive():
            if dialog is not None and not dialog.wasCanceled():
                dialog.setValue(round(1000 * saver.done / saver.total))
            return
        self._save_poll.stop()
        self._saver = self._saving = None
        if dialog is not None:
            dialog.canceled.disconnect()
            dialog.close()
            dialog.deleteLater()
        if saver.error:
            QMessageBox.warning(
                self, "Save selection as", f"Nothing was saved.\n\n{saver.error}"
            )
        elif not saver.stopped:
            seconds = saver.total / (self.sound.samplerate if self.sound else 1)
            self._saved = f"Saved {format_duration(seconds)} to {saver.target.name}"
            sidecar = saver.target.with_name(saver.target.stem + ".sound.yaml")
            if sidecar.exists():
                self._saved += f" and {sidecar.name}"
            self.saved.emit(saver.target)
        self._view_changed()

    def finish_saving(self, timeout: float = 30.0) -> bool:
        """Wait until what is being saved is saved; returns whether it was."""
        saver = self._saver
        if saver is None:
            return False
        saver.join(timeout)
        self._look_at_saving()
        return not (saver.is_alive() or saver.error or saver.stopped)

    # --- playing ---------------------------------------------------------

    def toggle_play(self) -> None:
        """Play what is selected, or else from the view on; pause; or go on.

        Without a selection it plays from the left of the view to the end of
        the sound, and the view goes along: see :meth:`_follow_player`.
        """
        player, view = self.player, self.view
        if self.sound is None or self.source is None:
            return
        if player.active:
            player.resume() if player.paused else player.pause()
            return
        if view.selection is not None:
            start, stop = view.selection.start, view.selection.stop
        else:
            start, stop = view.start, float(self.sound.nframes)
        # The frequencies to hear, if they are not all of them.
        self._play_band = None
        selection, settings = view.selection, view.settings
        if selection is not None and (
            selection.low > 0 or selection.high < self.sound.samplerate / 2
        ):
            self._play_band = (selection.low, selection.high)
        try:
            if self._play_sound is None:
                self._play_sound = self.source.open()
            feed = Feed(
                self._play_sound,
                math.floor(start),
                math.ceil(stop),
                view.played,
                band=self._play_band if settings.play_filtered else None,
                gain=settings.play_gain,
            )
        except Exception as e:  # anything a broken file can throw
            player.error = str(e)
            self._sync_player()
            return
        player.play(feed, settings.play_speed)

    def _follow_player(self) -> None:
        """Move the line to what is heard, and the view when it leaves that.

        The view goes on to what comes after it when the line passes its right
        side, as the pages of a book. It stays where it is if the line was not
        in it: who looks elsewhere while listening is left there.
        """
        view, feed, frame = self.view, self.player.feed, self.player.frame
        before = view.playhead
        if (
            feed is not None
            and frame is not None
            and before is not None
            and view.start <= before < view.stop <= frame < feed.pieces[-1][1]
        ):
            span = view.stop - view.start
            # From where it ended, unless a gap in the recording was skipped.
            start = view.stop if frame < view.stop + span else frame
            view.set_view(start, start + span)
        view.set_playhead(frame)

    def _sync_player(self) -> None:
        """Make the buttons and the line in the picture follow the player."""
        player = self.player
        playing = player.active and not player.paused
        self.play_action.setText("Pause" if playing else "Play")
        self.play_action.setIcon(
            self.style().standardIcon(
                QStyle.StandardPixmap.SP_MediaPause
                if playing
                else QStyle.StandardPixmap.SP_MediaPlay
            )
        )
        if playing:
            tip = "Pause (Space)"
        elif player.active:
            tip = "Go on playing (Space)"
        else:
            tip = (
                "Play what is selected, or from the left of the view onwards "
                "if nothing is selected (Space)"
            )
        self.play_action.setToolTip(tip)
        self.play_action.setEnabled(self.sound is not None)
        self.stop_action.setEnabled(player.active)
        self.view.set_playhead(player.frame)
        self._view_changed()

    # --- settings --------------------------------------------------------

    def _build_settings(self) -> QWidget:
        """The panel of settings: one box of widgets for each kind of setting."""
        self.nfft = QComboBox()
        for n in (256, 512, 1024, 2048, 4096):
            self.nfft.addItem(str(n), n)
        self.nfft.setToolTip(
            "Samples in each window that a spectrum is taken of: more shows "
            "frequency more finely and time less so."
        )
        self.padding = QComboBox()
        self.padding.addItem("None", 1)
        for times in (2, 4):
            self.padding.addItem(f"{times} × window", times)
        self.padding.setToolTip(
            "Zeros added to each window, to the length given, before its "
            "spectrum is taken. This draws the spectrum more smoothly along "
            "frequency; it does not tell frequencies apart any better, and "
            "takes that many times the work."
        )
        self.statistic = QComboBox()
        self.statistic.addItem("Mean", "mean")
        self.statistic.addItem("Maximum", "max")
        self.statistic.setToolTip(
            "What a pixel shows of the windows read for it: their mean, which "
            "is the background, or their maximum, which brings out short sounds."
        )
        self.colormap = QComboBox()
        for key, colormap in _COLORMAPS.items():
            self.colormap.addItem(colormap.label, key)
        self.auto_levels = QComboBox()
        self.auto_levels.addItem("Follow the view", True)
        self.auto_levels.addItem("Fixed", False)
        self.auto_levels.setToolTip(
            "Follow the view: the highest colour is the highest level in "
            "view, so every view uses all colours.\n"
            "Fixed: the colours stand for the same levels wherever you look, "
            "so that views can be compared."
        )
        self.db_range = QSpinBox()
        self.db_range.setRange(20, 140)
        self.db_range.setToolTip(
            "Decibels between the highest level in view and the lowest colour."
        )
        self.db_high = QSpinBox()
        self.db_high.setRange(-150, 20)
        self.db_high.setToolTip(
            "The level of the highest colour, in decibels relative to a "
            "sine that is as large as the recording can hold."
        )
        self.db_low = QSpinBox()
        self.db_low.setMinimum(-200)
        self.db_low.setToolTip(
            "The level of the lowest colour, in decibels relative to a "
            "sine that is as large as the recording can hold."
        )
        self.db_high_calibrated = QSpinBox()
        self.db_high_calibrated.setRange(-150, 300)
        self.db_low_calibrated = QSpinBox()
        self.db_low_calibrated.setMinimum(-200)
        for spin, which in (
            (self.db_high_calibrated, "highest"),
            (self.db_low_calibrated, "lowest"),
        ):
            spin.setToolTip(
                f"The level of the {which} colour for channels whose sidecar "
                "gives them a scale and a unit:\nin decibels relative to "
                "20 µPa if the unit is Pa, and to 1 of the unit otherwise."
            )
        for spin in (
            self.db_range,
            self.db_high,
            self.db_low,
            self.db_high_calibrated,
            self.db_low_calibrated,
        ):
            spin.setSingleStep(5)
            spin.setSuffix(" dB")
        self.play_speed = QComboBox()
        for text, speed in (
            ("2 ×", 2.0),
            ("1 ×", 1.0),
            ("1/2", 0.5),
            ("1/4", 0.25),
            ("1/8", 0.125),
            ("1/10", 0.1),
            ("1/16", 0.0625),
            ("1/32", 0.03125),
        ):
            self.play_speed.addItem(text, speed)
        self.play_speed.setToolTip(
            "How fast sound is played. Slower is also lower: at 1/2 everything "
            "is an octave down, which brings what is too high to hear within "
            "hearing.\nCounts from the next time that playing starts."
        )
        self.play_gain = QSpinBox()
        self.play_gain.setRange(-40, 100)
        self.play_gain.setSingleStep(5)
        self.play_gain.setSuffix(" dB")
        self.play_gain.setToolTip(
            "How much louder sound is played than it was recorded. What gets "
            "louder than the full scale is cut off, which is heard as "
            "distortion."
        )
        self.play_filtered = QCheckBox("Selected band only")
        self.play_filtered.setToolTip(
            "With frequencies selected in the spectrogram, play only those, "
            "so that soft sounds are not drowned by what is above and below."
        )
        self.play_stereo = QCheckBox("Stereo")
        self.play_stereo.setToolTip(
            "With more than one channel shown, play two of them: the one "
            "last clicked in and the one below it, the upper one on the left "
            "and the lower one on the right.\nOtherwise one channel is played, "
            "on both sides."
        )
        self.selection_info = QCheckBox("Selection details")
        self.selection_info.setToolTip(
            "Under the picture: where what is selected begins and ends, and "
            "measurements of it. They can be copied."
        )
        self.selection_labels = QCheckBox("Selection labels")
        self.selection_labels.setToolTip(
            "In the spectrogram, at the sides of what is selected: when it "
            "begins and ends, how long it is, and its highest and lowest "
            "frequency.\nWith several channels shown, in the one last "
            "clicked in."
        )
        self.annotations_shown = QCheckBox("Annotations")
        self.annotations_shown.setToolTip(
            "The annotations of the recording, each drawn around what it "
            "marks, with its label.\nPoint at one and press the right mouse "
            "button to select what it marks or to remove it."
        )
        self.guides = QCheckBox("Pointer guides")
        self.guides.setToolTip(
            "Two lines that cross where the pointer is in the spectrogram, "
            "with the frequency and the level there beside it.\nThe level is "
            "that of the pixel under the pointer, in decibels relative to a "
            "sine as large as the recording can hold:\nthe mean or the "
            "highest, as set above, of what was read for that pixel.\n"
            "For a channel whose sidecar gives it a scale and a unit it is the "
            "level of what was measured:\nrelative to 20 µPa if the unit is "
            "Pa, and to 1 of the unit otherwise."
        )
        self.scale_bar = QCheckBox("Scale bar")
        self.scale_bar.setToolTip(
            "A bar of a round duration over the spectrogram, to see at a "
            "glance how much time the view holds."
        )

        # By the names of the fields of ViewSettings.
        self._widgets: dict[str, QComboBox | QSpinBox | QCheckBox] = {
            # ``annotations`` is what the panel holds of the recording.
            name: getattr(self, "annotations_shown" if name == "annotations" else name)
            for name in vars(ViewSettings())
        }
        inside = QWidget()
        boxes = QVBoxLayout(inside)
        for title, rows in (
            (
                "Spectrogram",
                (
                    ("Window", self.nfft),
                    ("Zero padding", self.padding),
                    ("Show", self.statistic),
                ),
            ),
            (
                "Colours",
                (
                    ("Colormap", self.colormap),
                    ("Levels", self.auto_levels),
                    ("Range", self.db_range),
                    ("Highest", self.db_high),
                    ("Lowest", self.db_low),
                    ("Highest, calibrated", self.db_high_calibrated),
                    ("Lowest, calibrated", self.db_low_calibrated),
                ),
            ),
            (
                "Playing",
                (
                    ("Speed", self.play_speed),
                    ("Gain", self.play_gain),
                    (None, self.play_filtered),
                    (None, self.play_stereo),
                ),
            ),
            (
                "Also show",
                (
                    (None, self.scale_bar),
                    (None, self.selection_labels),
                    (None, self.selection_info),
                    (None, self.annotations_shown),
                    (None, self.guides),
                ),
            ),
        ):
            box = QGroupBox(title)
            form = QFormLayout(box)
            if title == "Colours":
                self._levels_form = form
            for label, widget in rows:
                if label is None:
                    form.addRow(widget)
                else:
                    form.addRow(label, widget)
            boxes.addWidget(box)
        boxes.addStretch(1)
        self._settings_boxes = boxes  # tools add theirs: see add_settings
        width = inside.sizeHint().width()  # with every row there is

        self._show(self.view.settings)
        for widget in self._widgets.values():
            if isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self._settings_edited)
            elif isinstance(widget, QSpinBox):
                widget.valueChanged.connect(self._settings_edited)
            else:
                widget.toggled.connect(self._settings_edited)

        panel = QScrollArea()  # there will be more settings than fit a window
        panel.setWidget(inside)
        panel.setWidgetResizable(True)
        panel.setFrameShape(QFrame.Shape.NoFrame)
        panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel.setMinimumWidth(width)
        return panel

    def _show(self, settings: ViewSettings) -> None:
        """Put ``settings`` in the widgets; what a widget cannot show it keeps."""
        for name, widget in self._widgets.items():
            value = getattr(settings, name)
            with QSignalBlocker(widget):
                if isinstance(widget, QComboBox):
                    index = widget.findData(value)
                    if index >= 0:
                        widget.setCurrentIndex(index)
                elif isinstance(widget, QSpinBox):
                    widget.setValue(value)
                else:
                    widget.setChecked(value)
        self._settings_edited()

    def _settings_edited(self) -> None:
        # The lowest colour stays below the highest.
        with QSignalBlocker(self.db_low):
            self.db_low.setMaximum(self.db_high.value() - 5)
        with QSignalBlocker(self.db_low_calibrated):
            self.db_low_calibrated.setMaximum(self.db_high_calibrated.value() - 5)
        found = {}
        for name, widget in self._widgets.items():
            if isinstance(widget, QComboBox):
                found[name] = widget.currentData()
            elif isinstance(widget, QSpinBox):
                found[name] = widget.value()
            else:
                found[name] = widget.isChecked()
        settings = ViewSettings(**found)
        self._show_level_rows(settings)
        self.view.apply(settings)
        self.settings_changed.emit()
        self._view_changed()  # the status line may say other things
        feed = self.player.feed
        if feed is not None:  # heard from here on; the speed stays as it is
            feed.gain = settings.play_gain
            band = self._play_band if settings.play_filtered else None
            if band != feed.band:
                feed.band = band
        if self._store is not None:
            for name, value in found.items():
                self._store.setValue(name, value)

    def _show_level_rows(self, settings: ViewSettings | None = None) -> None:
        """Show the levels that can be set for the recording that is shown.

        Fixed levels are set apart for channels that say what they measured
        and for those that do not; each only if the recording has such.
        """
        settings = settings or self.view.settings
        sound = self.sound
        calibrated = [
            _calibration(sound, c) is not None
            for c in range(sound.nchannels if sound else 0)
        ]
        fixed = not settings.auto_levels
        form = self._levels_form
        form.setRowVisible(self.db_range, settings.auto_levels)
        for spin in (self.db_high, self.db_low):
            form.setRowVisible(spin, fixed and not all(calibrated or [False]))
        for spin in (self.db_high_calibrated, self.db_low_calibrated):
            form.setRowVisible(spin, fixed and any(calibrated))

    def _show_settings(self, shown: bool) -> None:
        self.settings_panel.setVisible(shown)
        if shown:
            width = self._settings_width
            self.splitter.setSizes([max(self.splitter.width() - width, 1), width])
        if self._store is not None:
            self._store.setValue("panel/open", shown)

    def _divider_moved(self) -> None:
        self._settings_width = self.splitter.sizes()[1]
        if self._store is not None:
            self._store.setValue("panel/width", self._settings_width)

    def restore(self, store: QSettings) -> None:
        """Take settings and panel as ``store`` has them, and keep them there.

        Without this the panel starts with the defaults and remembers nothing.
        """
        self._store = None  # nothing is written back while reading

        def stored(name: str, default):
            try:
                return store.value(name, default, type=type(default))
            except (TypeError, ValueError):  # not written by us
                return default

        defaults = vars(ViewSettings())
        self._show(ViewSettings(**{n: stored(n, d) for n, d in defaults.items()}))
        self._settings_width = max(
            int(stored("panel/width", self._settings_width)),
            self.settings_panel.minimumWidth(),
        )
        shown = bool(stored("panel/open", False))
        self.settings_action.setChecked(shown)
        self._store = store
        self.restored.emit()

    # --- for tools -------------------------------------------------------

    @property
    def store(self) -> QSettings | None:
        """Where settings are kept between sessions, if :meth:`restore` was
        given one: a tool keeps its own there, under names of its own."""
        return self._store

    def add_below_view(self, widget: QWidget) -> None:
        """Put ``widget`` under the picture, over the selection details."""
        self._below_view.addWidget(widget)

    def add_settings(self, widget: QWidget) -> None:
        """Put ``widget``, a box of settings of a tool, last in the settings
        panel."""
        boxes = self._settings_boxes
        boxes.insertWidget(boxes.count() - 1, widget)  # before the stretch
        inside = self.settings_panel.widget()
        self.settings_panel.setMinimumWidth(inside.sizeHint().width())
        self._settings_width = max(
            self._settings_width, self.settings_panel.minimumWidth()
        )

    def add_status(self, note: Callable[[], str]) -> None:
        """Have the status line begin with what ``note`` returns, when it is
        not ``""``. Call :meth:`refresh_status` when it would say other things."""
        self._status_notes.append(note)
        self._view_changed()

    def refresh_status(self) -> None:
        """Make the status line and the actions say what is so now."""
        self._view_changed()

    # --- what is shown ---------------------------------------------------

    def open(self, path: str | Path) -> bool:
        """Show the audio file or sidecar at ``path``; returns whether it could."""
        self._close_sound()
        self.path = Path(path)
        self.source = Source(path=self.path)
        self.title = self.source.name
        try:
            sound = self.source.open()
        except Exception as e:  # anything a broken file can throw
            self.message.setText(f"Could not open {self.path}\n\n{e}")
            self.setCurrentIndex(0)
            self.changed.emit()
            return False
        self._show_sound(sound)
        return True

    def reload(self) -> bool:
        """Open the file again, for what has changed in it or in its sidecar.

        What is looked at stays as it is, if the recording is still as long
        and has the same channels: the stretch of time, the frequencies, the
        channels shown and what is selected. Returns whether it was opened.
        """
        if self.path is None:
            return False
        view, before = self.view, self.sound
        shape = before and (before.nframes, before.samplerate, before.nchannels)
        state = (view.start, view.stop, view.channels, view.channel, view.selection)
        if not self.open(self.path):
            return False
        after = self.sound
        if not shape or after is None:
            return True
        if shape == (after.nframes, after.samplerate, after.nchannels):
            start, stop, channels, channel, selection = state
            self.show_channels(channels)
            view.listen(channel)
            view.set_view(start, stop)
            if selection is not None:
                view.select(
                    selection.start, selection.stop, selection.low, selection.high
                )
        return True

    def show_sound(self, sound: Sound, title: str | None = None) -> None:
        """Show ``sound``, which stays open when the panel lets go of it.

        Everything the panel does reads from ``sound`` itself, in threads of
        its own. ``title`` is what to call it; without one it is the name of
        its file, or else of the kind of Sound it is.
        """
        self._close_sound()
        self.path = None
        self.source = Source(sound=sound)
        self.title = title or self.source.name
        self._show_sound(sound)

    def _show_sound(self, sound: Sound) -> None:
        self.sound = sound
        self._show_level_rows()
        self.view.set_sound(sound)
        self._load_annotations()
        self._fill_channels(sound.channel_names)
        self.setCurrentIndex(1)
        self._sync_player()
        self.changed.emit()

    def show_message(self, text: str) -> None:
        """Show ``text`` instead of a recording, and let go of the recording."""
        self._close_sound()
        self.path = self.source = None
        self._load_annotations()  # none
        self.title = ""
        self.message.setText(text)
        self.setCurrentIndex(0)
        self.changed.emit()

    def _close_sound(self) -> None:
        if self._saver is not None:  # what is being saved is not half saved
            self._saver.stop()
            self._saver.join()
            self._look_at_saving()
        self._saved = ""
        self.view.set_sound(None)  # ends the reading first
        self.player.stop()
        self.player.error = ""
        self.info.close_sound()
        if self.source is not None:
            for sound in (self._play_sound, self.sound):
                if sound is not None:
                    self.source.close(sound)
        self._play_sound = self.sound = None
        self._sync_player()


class BrowserWindow(QMainWindow):
    """Main window showing one recording in a :class:`BrowserPanel`.

    ``source`` is the path of an audio file or sidecar, or a Sound; a Sound
    is left open when the window closes. :attr:`closed` is emitted then.
    """

    closed = Signal()
    #: What the program is called in the title of the window.
    program_name = "Sound Browser"

    def __init__(
        self, source: str | Path | Sound | None = None, title: str | None = None
    ) -> None:
        super().__init__()
        self.resize(1200, 700)
        self.setAcceptDrops(True)
        self.panel = BrowserPanel(_HINT)
        self.setCentralWidget(self.panel)
        self._build_menus()
        self.panel.changed.connect(self._sync)
        self._sync()
        if isinstance(source, Sound):
            self.panel.show_sound(source, title)
        elif source is not None:
            self.panel.open(source)

    def _build_menus(self) -> None:
        def action(text: str, slot, shortcut=None) -> QAction:
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(shortcut)
            return act

        view = self.panel.view
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(
            action("&Open…", self.choose_file, QKeySequence.StandardKey.Open)
        )
        file_menu.addAction(self.panel.save_action)
        file_menu.addAction(self.panel.annotate_action)
        file_menu.addAction(self.panel.raven_action)
        file_menu.addSeparator()
        file_menu.addAction(action("&Quit", self.close, QKeySequence.StandardKey.Quit))

        view_menu = self.menuBar().addMenu("&View")
        self._view_actions = [
            action("Zoom &in", lambda: view.zoom(0.5), QKeySequence.StandardKey.ZoomIn),
            action(
                "Zoom &out", lambda: view.zoom(2.0), QKeySequence.StandardKey.ZoomOut
            ),
            action("&Whole recording", view.show_all, QKeySequence("Ctrl+0")),
            action(
                "Zoom to &selection",
                lambda: view.zoom_to_selection(),
                QKeySequence("Ctrl+E"),
            ),
            action(
                "Zoom to selection, also in &frequency",
                lambda: view.zoom_to_selection(band=True),
                QKeySequence("Ctrl+Shift+E"),
            ),
            action(
                "&All frequencies",
                view.show_all_frequencies,
                QKeySequence("Ctrl+Shift+0"),
            ),
        ]
        view_menu.addActions(self._view_actions)
        view_menu.addSeparator()
        view_menu.addAction(self.panel.settings_action)

        #: The menu of annotating; a tool puts its own actions in it too.
        self.annotate_menu = self.menuBar().addMenu("&Annotate")
        self.annotate_menu.addAction(self.panel.annotate_action)
        self.annotate_menu.addAction(self.panel.raven_action)
        self.annotate_menu.addSeparator()
        self.annotate_menu.addAction(self.panel.undo_action)
        self.annotate_menu.addAction(self.panel.redo_action)

        play_menu = self.menuBar().addMenu("&Play")
        play_menu.addAction(self.panel.play_action)
        play_menu.addAction(self.panel.stop_action)

    def _sync(self) -> None:
        """Make title and menus follow what the panel shows."""
        panel = self.panel
        self.setWindowTitle(
            f"{panel.title} — {self.program_name}" if panel.title else self.program_name
        )
        for act in self._view_actions:
            act.setEnabled(panel.sound is not None)

    def choose_file(self) -> None:
        source = self.panel.source
        start = str(source.save_stem.parent) if source else ""
        name, _ = QFileDialog.getOpenFileName(
            self, "Open audio file or sidecar", start, _FILE_FILTER
        )
        if name:
            self.panel.open(name)

    def closeEvent(self, event) -> None:
        self.panel.show_message(_HINT)
        event.accept()
        self.closed.emit()

    # --- drag and drop --------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        self.panel.open(event.mimeData().urls()[0].toLocalFile())


_open_windows: set[BrowserWindow] = set()  # those of browse(), while they are open


def _keeps_running() -> bool:
    """Whether Qt goes on by itself after this: in IPython or Jupyter it can.

    There the window can stay open while the session goes on, if the session
    runs Qt between its commands. That is what ``%gui qt`` asks for, and what
    is asked for here if it was not.
    """
    ipython = sys.modules.get("IPython")
    shell = ipython.get_ipython() if ipython is not None else None
    if shell is None:
        return False

    def running() -> bool:
        kernel = getattr(shell, "kernel", None)
        if kernel is not None:  # Jupyter
            return getattr(kernel, "eventloop", None) is not None
        return str(getattr(shell, "active_eventloop", None)).startswith("qt")

    if not running():
        try:
            shell.enable_gui("qt")
        except Exception:  # then the window is waited for instead
            return False
    return running()


def browse(
    source: str | Path | Sound,
    *,
    title: str | None = None,
    block: bool | None = None,
) -> BrowserWindow | None:
    """Open a browser window on ``source``; see :func:`soundexplorer.browse`."""
    if QApplication.instance() is None:
        if (
            sys.platform.startswith("linux")
            and not os.environ.get("QT_QPA_PLATFORM")
            and not os.environ.get("DISPLAY")
            and not os.environ.get("WAYLAND_DISPLAY")
        ):
            # Qt would end the whole session here, not raise.
            raise RuntimeError(
                "browse() opens a window on the computer that runs Python, "
                "and that computer has no display"
            )
        application(sys.argv[:1])
    if not isinstance(source, Sound) and not Path(source).exists():
        raise FileNotFoundError(str(source))
    window = BrowserWindow(source, title)
    window.panel.restore(QSettings("sound", "browser"))
    _open_windows.add(window)
    window.closed.connect(lambda: _open_windows.discard(window))
    window.show()
    window.raise_()
    if block is None:
        block = not _keeps_running()
    if not block:
        return window
    loop = QEventLoop()
    window.closed.connect(loop.quit)
    loop.exec()
    return None


def take_options(
    argv: Sequence[str], names: Iterable[str] = ("variant",)
) -> tuple[list[str], dict[str, str]]:
    """Take ``--NAME VALUE`` and ``--NAME=VALUE`` out of ``argv``, for each
    of ``names``: what is left of ``argv``, and the values by name."""
    rest: list[str] = []
    options: dict[str, str] = {}
    names = {f"--{name}": name for name in names}
    i = 0
    while i < len(argv):
        word = argv[i]
        name, is_, value = word.partition("=")
        if name in names and is_:
            options[names[name]] = value
        elif word in names and i + 1 < len(argv):
            options[names[word]] = argv[i + 1]
            i += 1
        else:
            rest.append(word)
        i += 1
    return rest, options


def main(argv: Sequence[str] | None = None) -> int:
    """Run the browser; an optional first argument is the file to show.

    ``--variant NAME`` keeps the annotations in ``<stem>.<NAME>.annot.json``,
    apart from those of others.
    """
    argv, options = take_options(list(sys.argv if argv is None else argv))
    app = application(argv)
    window = BrowserWindow()
    panel = window.panel
    panel.variant = options.get("variant") or None
    if len(argv) > 1:
        panel.open(argv[1])
    panel.restore(QSettings("sound", "browser"))
    window.show()
    return app.exec()
