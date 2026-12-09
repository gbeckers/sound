"""The Annotation section of the settings panel: how edges are found.

Every recording has its own noise and background, so the settings with which
:func:`soundlab.snap` and :func:`soundlab.split` find edges are those of the
recording: they are kept in its annotations file. A recording that has none
of its own uses the defaults, which are kept between sessions.

:class:`SnapForm` shows the settings in use and says whose they are. It does
not keep them: it says what was chosen with :attr:`SnapForm.edited`, and
:class:`~soundlab.tools.LabTools` decides, so that it is the one place they
are kept.
"""

from __future__ import annotations

import dataclasses

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ._snapsettings import SnapSettings

_WINDOWS = (64, 128, 256, 512, 1024, 2048)
_HOPS = (4, 8, 16, 32, 64, 128)


def _decibels(top: float, *, off: bool = False) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0.0 if off else 1.0, top)
    spin.setDecimals(1)
    spin.setSingleStep(1.0)
    spin.setSuffix(" dB")
    if off:  # at the lowest it says "Off", and is None
        spin.setSpecialValueText("Off")
    return spin


def _milliseconds(top: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0.0, top)
    spin.setDecimals(2)
    spin.setSingleStep(0.5)
    spin.setSuffix(" ms")
    return spin


def _frames(values: tuple[int, ...]) -> QComboBox:
    combo = QComboBox()
    for value in values:
        combo.addItem(str(value), value)
    return combo


def _choose(combo: QComboBox, value: int) -> None:
    """Choose ``value``, adding it in order if it is not offered."""
    index = combo.findData(value)
    if index < 0:
        index = sum(1 for i in range(combo.count()) if combo.itemData(i) < value)
        combo.insertItem(index, str(value), value)
    combo.setCurrentIndex(index)


class SnapForm(QGroupBox):
    """Widgets for :class:`~soundlab.SnapSettings`, with whose they are.

    :attr:`edited` is emitted with the settings when one is changed,
    :attr:`reset` when the recording is to use the defaults again,
    :attr:`made_default` when its settings are to be the defaults, and
    :attr:`box_only` when the box being made is to have settings of its own
    (``True``) or those of the recording again.
    """

    edited = Signal(object)
    reset = Signal()
    made_default = Signal()
    box_only = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Annotation", parent)
        self.threshold_db = _decibels(60.0)
        self.threshold_db.setToolTip(
            "How far above the background a sound must rise to be found.\n"
            "Higher in a noisy recording, so that noise is not taken for "
            "sound; lower for a faint sound in a quiet one."
        )
        self.min_gap = _milliseconds(200.0)
        self.min_gap.setToolTip(
            "Sounds closer together than this are one: a shorter gap is taken "
            "for a dip within a sound.\nSmaller to split a fast trill; larger "
            "to keep a sound that flickers in noise whole."
        )
        self.min_duration = _milliseconds(200.0)
        self.min_duration.setToolTip(
            "Sounds shorter than this are not sounds: clicks and bits of noise."
        )
        self.dip_db = _decibels(40.0, off=True)
        self.dip_db.setToolTip(
            "Split a sound where its level dips this far below the sound on "
            "both sides, even if it does not fall to the background there,\n"
            "as between the elements of a fast trill whose gaps are filled "
            "with echo. The parts meet at the bottom of the dip.\n"
            "Off: only where the level falls below the threshold."
        )
        self.decay_db = _decibels(80.0, off=True)
        self.decay_db.setToolTip(
            "End a sound where it has fallen this far below its own peak, if "
            "that comes before the threshold:\nit cuts off a tail of echo. "
            "Starts are not moved.\nOff: a sound ends at the threshold."
        )
        self.window_size = _frames(_WINDOWS)
        self.window_size.setToolTip(
            "Samples in each window of the spectrum the level is taken from. "
            "Shorter finds edges more sharply in time;\nlonger tells a sound "
            "from noise at nearby frequencies better, and shortens the gaps "
            "it finds by up to its length."
        )
        self.hop = _frames(_HOPS)
        self.hop.setToolTip(
            "Samples from one window to the next: how finely in time the "
            "level is followed. At most the window."
        )
        self.smooth = _milliseconds(20.0)
        self.smooth.setToolTip(
            "Time over which the level is averaged before it is compared "
            "with the threshold; more is steadier in noise."
        )
        self.margin = QSpinBox()
        self.margin.setRange(1, 49)
        self.margin.setSuffix(" %")
        self.margin.setToolTip(
            "The part of a box at each end whose level is taken for the "
            "background,\nunless noise has been marked: then the nearest "
            "noise marked is."
        )

        self.whose = QLabel()
        self.whose.setWordWrap(True)
        self.only_box = QCheckBox("Only for this box")
        self.only_box.setToolTip(
            "Change the settings for the box being made alone, as for one "
            "trill that needs splitting at dips;\nthey are kept with its "
            "annotation, and the recording keeps its own"
        )
        self.only_box.toggled.connect(self.box_only)
        self.background = QLabel()
        self.background.setWordWrap(True)
        self.background.setToolTip(
            "What the level of the background is taken from, that a sound "
            "must rise above:\nthe nearest stretch marked as noise, in the "
            "box's band and channel, or else the margins of the box."
        )
        self.use_defaults = QPushButton("Use defaults")
        self.use_defaults.setToolTip(
            "Find edges in this recording with the defaults again, and keep "
            "no settings of its own in its annotations file"
        )
        self.use_defaults.clicked.connect(self.reset)
        self.make_default = QPushButton("Make default")
        self.make_default.setToolTip(
            "Find edges with these settings in recordings that have none of their own"
        )
        self.make_default.clicked.connect(self.made_default)
        buttons = QHBoxLayout()
        buttons.addWidget(self.use_defaults)
        buttons.addWidget(self.make_default)

        main = QFormLayout()
        main.addRow("Threshold", self.threshold_db)
        main.addRow("Shortest gap", self.min_gap)
        main.addRow("Shortest sound", self.min_duration)
        main.addRow("Split at dips", self.dip_db)
        main.addRow("Cut echo", self.decay_db)
        self.advanced = QWidget()
        more = QFormLayout(self.advanced)
        more.setContentsMargins(0, 0, 0, 0)
        more.addRow("Window", self.window_size)
        more.addRow("Step", self.hop)
        more.addRow("Smoothing", self.smooth)
        more.addRow("Background from", self.margin)
        self.advanced.hide()
        self.more = QToolButton()
        self.more.setText("Advanced")
        self.more.setCheckable(True)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more.setArrowType(Qt.ArrowType.RightArrow)
        self.more.setAutoRaise(True)
        self.more.toggled.connect(self._show_advanced)

        layout = QVBoxLayout(self)
        layout.addWidget(self.whose)
        layout.addWidget(self.only_box)
        layout.addLayout(main)
        layout.addWidget(self.more)
        layout.addWidget(self.advanced)
        layout.addWidget(self.background)
        layout.addLayout(buttons)

        self._widgets = (
            self.threshold_db,
            self.min_gap,
            self.min_duration,
            self.dip_db,
            self.decay_db,
            self.window_size,
            self.hop,
            self.smooth,
            self.margin,
        )
        for widget in self._widgets:
            if isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self._edited)
            else:
                widget.valueChanged.connect(self._edited)
        self._shown = SnapSettings()
        self.show_settings(SnapSettings(), own=False, defaults=SnapSettings())

    def _show_advanced(self, shown: bool) -> None:
        self.advanced.setVisible(shown)
        self.more.setArrowType(
            Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow
        )

    def show_settings(
        self,
        settings: SnapSettings,
        *,
        own: bool,
        defaults: SnapSettings,
        box: bool | None = None,
        background: str = "",
    ) -> None:
        """Show ``settings``, and whose they are.

        They are the recording's ``own`` or the defaults; or, with ``box``
        ``True``, those of the box being made alone. ``box`` is ``None`` when
        no box is being made. ``background`` says what the background of the
        box was taken from.
        """
        self._shown = settings
        with QSignalBlocker(self.only_box):
            self.only_box.setChecked(bool(box))
        self.only_box.setEnabled(box is not None)
        self.background.setText(
            f"Background: {background}."
            if background
            else "Background: the nearest noise marked, or the margins of a box."
        )
        for widget in self._widgets:
            widget.blockSignals(True)
        try:
            self.threshold_db.setValue(settings.threshold_db)
            self.min_gap.setValue(settings.min_gap * 1000)
            self.min_duration.setValue(settings.min_duration * 1000)
            self.dip_db.setValue(settings.dip_db or 0.0)
            self.decay_db.setValue(settings.decay_db or 0.0)
            _choose(self.window_size, settings.window)
            _choose(self.hop, settings.hop)
            self.smooth.setValue(settings.smooth * 1000)
            self.margin.setValue(round(settings.margin * 100))
        finally:
            for widget in self._widgets:
                widget.blockSignals(False)
        if box:
            whose = "Settings of this box alone, kept with its annotation."
        elif own:
            whose = "This recording's own settings, kept in its annotations file."
        else:
            whose = "The defaults: change one to give this recording its own."
        self.whose.setText(whose)
        self.use_defaults.setEnabled(own and not box)
        self.make_default.setEnabled(settings != defaults)

    def settings(self) -> SnapSettings:
        """The settings as the widgets have them.

        What a widget shows rounded is taken as it was shown, unless it was
        changed: a setting from a file with more digits than a widget shows
        is not changed by changing another.
        """
        shown = self._shown

        def kept(value: float, was: float | None, digits: int) -> float:
            same = was is not None and round(was, digits) == round(value, digits)
            return was if same else value  # type: ignore[return-value]

        window = int(self.window_size.currentData())
        hop = int(self.hop.currentData())
        if hop > window:  # the window grew short of it: the hop follows
            hop = window
            with QSignalBlocker(self.hop):
                _choose(self.hop, hop)
        dip = self.dip_db.value()
        decay = self.decay_db.value()
        return dataclasses.replace(
            shown,
            threshold_db=kept(self.threshold_db.value(), shown.threshold_db, 1),
            min_gap=kept(self.min_gap.value() / 1000, shown.min_gap, 5),
            min_duration=kept(self.min_duration.value() / 1000, shown.min_duration, 5),
            dip_db=kept(dip, shown.dip_db, 1) if dip > 0 else None,
            decay_db=kept(decay, shown.decay_db, 1) if decay > 0 else None,
            window=window,
            hop=hop,
            smooth=kept(self.smooth.value() / 1000, shown.smooth, 5),
            margin=kept(self.margin.value() / 100, shown.margin, 2),
        )

    def _edited(self) -> None:
        self.edited.emit(self.settings())
