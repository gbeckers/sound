"""Annotation mode: marking the parts of a sound quickly, from the keyboard.

It works in a :class:`~soundexplorer.browser.BrowserPanel` of the explorer,
through what that panel offers to tools; :class:`~soundlab.tools.LabTools`
puts it there. In annotation mode a box drawn in the spectrogram (Shift and drag) is a
*rough* box around a sound. Its edges are found in the sound at once (see
:func:`soundlab.snap`): the box drawn stays dotted, and the selection shows the
edges found. They can be dragged where they should be; Enter keeps the
annotation, with the label, level, flags and channel that are current.

Keys, while the picture has the keyboard:

=====================  ==================================================
Enter                  Keep the box as an annotation. A box that was
                       placed and not yet looked in (after Tab) is looked
                       in first; Enter again keeps it.
Shift + Enter          Look again in the annotation chosen: it becomes a
                       box being made again, with room around it, looked in
                       with the settings as they are now. Enter keeps it in
                       place of the annotation, with its label, flags and
                       note; Esc leaves the annotation as it was.
Tab                    Keep it, and place a box of the same size, band and
                       channel right after it, to be moved or kept.
Esc                    Let go of the box or the annotation chosen.
a letter or digit      The label: of the box, of the annotation chosen, and
                       of those that follow.
Shift + a letter       Put a flag on, or take it off; see :data:`FLAG_KEYS`.
Ctrl + 1, 2, 3         Mark songs, syllables, or noise; see :data:`LEVELS`.
Ctrl + R               Split the box into each of the sounds in it, as the
                       elements of a trill.
Ctrl + Shift + R       Show where Ctrl+R would split, or stop showing it.
[ and ]                Choose the annotation before or after, of the level
                       that is marked.
Delete                 Take the annotation chosen away.
=====================  ==================================================

A click on an annotation chooses it: its box is selected, so that its edges
can be dragged, and a label or flag is given to it. Ctrl+Z takes back any
change (see :meth:`BrowserPanel.undo
<soundexplorer.browser.BrowserPanel.undo>`).

Where Ctrl+R would split the box being made, or the annotation chosen, is
shown in the picture as it is changed, in a colour of its own, when it would
make more than one: so that the settings can be tried before it is split.

Edges are found with the settings of the recording
(:attr:`LabTools.settings <soundlab.tools.LabTools.settings>`), or with
settings of the box being made
alone (:meth:`Annotator.set_box_settings`), as the Annotation section of the
settings panel sets them. The background they are measured against is the
level of the nearest noise marked, or else of the margins of the box; what
it was is said with the edges found.

The levels and flags are for bird song, as the synevo project annotates it;
they are meant to come from a preset file later.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeyEvent, QKeySequence

from sound import Annotation, Box, Sound, find_parent, new_annotation_id
from soundexplorer.browser import BrowserPanel, Selection, Source, colormap_colors

from ._edges import Edges, floor_of, overlapping, snap, split, split_into
from ._exemplars import (
    NARROWEST,
    WIDEST,
    Exemplar,
    ExemplarStrip,
    strip_area,
    thumbnail_image,
    thumbnail_levels,
)
from ._snapsettings import SnapSettings

if TYPE_CHECKING:
    from .tools import LabTools

#: The levels, in the order of Ctrl+1, Ctrl+2, ...
LEVELS: Final = ("song", "syllable", "noise")
#: The level that an annotation of a level is a part of.
PARENT_LEVEL: Final = {"syllable": "song"}
#: Levels whose boxes are kept as they are drawn, not looked in.
UNSNAPPED: Final = frozenset({"noise"})
#: Levels drawn as a bar over a band (they hold others), and hatched.
SPANS: Final = frozenset({"song"})
HATCHED: Final = frozenset({"noise"})
#: The flags, by the letter that with Shift puts them on or off.
FLAG_KEYS: Final = {
    "O": "overlapped",
    "B": "uncertain-boundary",
    "L": "uncertain-label",
    "S": "shifted",
    "G": "graded",
    "Z": "buzz",
    "T": "uncertain-type",
    "I": "incomplete",
    "W": "other-bird?",
    "C": "continuous",
    "N": "window",
    "F": "focal",
}


@dataclass
class _Pending:
    """A box that is being made, before it is kept."""

    #: The box as drawn, in frames and Hz.
    rough: Selection
    #: The channel it is of; ``None`` for a recording of one channel.
    channel: int | None
    label: str = ""
    flags: frozenset[str] = field(default_factory=frozenset)
    #: Whether the sound has been looked in for edges; a box placed with Tab
    #: has not, until it is moved or Enter is pressed.
    looked: bool = False
    #: The edges found: the selection unless they were dragged.
    found: Edges | None = None
    #: The settings the edges were found with.
    snap: SnapSettings | None = None
    #: Settings of this box alone; ``None``: those of the recording.
    settings: SnapSettings | None = None
    #: The ``id`` of the annotation this box was made from again, which it
    #: replaces when it is kept; ``""`` for a new one.
    replaces: str = ""
    #: Where that annotation was, ``(start, stop)`` in frames.
    original: tuple[int, int] | None = None
    #: What the background of the last look was taken from, said, and as
    #: an annotation keeps it (``floor_from``).
    background: str = ""
    floor_from: str = ""
    #: The box looked in, in frames and fractions, as an annotation keeps it.
    box: Box | None = None


class Annotator(QObject):
    """Annotation mode of a :class:`~soundexplorer.browser.BrowserPanel`.

    ``tools`` says with which settings edges are found in the recording
    (:attr:`LabTools.settings <soundlab.tools.LabTools.settings>`), and when
    they are other ones. :attr:`changed` is emitted whenever what it would
    say in the status line changes; see :meth:`describe`.
    """

    changed = Signal()

    def __init__(self, panel: BrowserPanel, tools: LabTools) -> None:
        super().__init__(panel)
        self.panel = panel
        self.tools = tools
        self.active = False
        #: The level of what is marked; one of :data:`LEVELS`.
        self.level = "syllable"
        #: The label last given at each level, for the next box.
        self.labels: dict[str, str] = {}
        #: Who annotates; written with each annotation.
        self.annotator = ""
        #: The box being made, or ``None``.
        self.pending: _Pending | None = None
        #: The index of the annotation chosen, or ``None``.
        self.chosen: int | None = None
        self._chosen_id = ""  # by which it is found again after a change
        #: What was last done or found, said in the status line.
        self.message = ""
        self._sound: Sound | None = None
        self._sound_of: Sound | None = None  # the panel's sound it is a copy of
        self._source: Source | None = None  # where it was opened, to close it

        self.mode_action = QAction("Annotation &mode", self)
        self.mode_action.setCheckable(True)
        self.mode_action.setShortcut(QKeySequence("Ctrl+M"))
        self.mode_action.setToolTip(
            "Mark songs and syllables with the keyboard: Shift and drag a rough "
            "box, Enter to keep it (Ctrl+M)"
        )
        self.mode_action.toggled.connect(self.set_active)
        self.level_actions = []
        for number, level in enumerate(LEVELS, 1):
            act = QAction(f"Mark {level}s", self)
            act.setCheckable(True)
            act.setShortcut(QKeySequence(f"Ctrl+{number}"))
            act.triggered.connect(lambda _=False, level=level: self.set_level(level))
            self.level_actions.append(act)
        for act in (self.mode_action, *self.level_actions):
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            panel.addAction(act)
        #: Whether where Ctrl+R would split is shown: see :meth:`refresh_preview`.
        self.preview_action = QAction("Pre&view split", self)
        self.preview_action.setCheckable(True)
        self.preview_action.setChecked(True)
        self.preview_action.setShortcut(QKeySequence("Ctrl+Shift+R"))
        self.preview_action.setShortcutContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self.preview_action.setToolTip(
            "Show where Ctrl+R would split the box or the annotation chosen, "
            "as the settings are changed (Ctrl+Shift+R)"
        )
        panel.addAction(self.preview_action)
        #: The parts Ctrl+R would make, as last shown; see :meth:`refresh_preview`.
        self.preview: list[Annotation] = []
        self._preview_key: object = None
        # Changes come in runs, as while an arrow of a setting is held: the
        # parts are found once the run is over.
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(30)
        self._preview_timer.timeout.connect(self.refresh_preview)
        self.show_actions = []
        for level in LEVELS:
            act = QAction(f"Show {level}s", self)
            act.setCheckable(True)
            act.setChecked(True)
            act.toggled.connect(self._shown_levels)
            self.show_actions.append(act)
        self._sync_actions()

        #: The first annotation of each label, to compare with: see
        #: :mod:`soundexplorer._exemplars`. Shown below the picture while annotating.
        self.strip = ExemplarStrip()
        self.strip.chosen.connect(lambda index: self.choose(index))
        self.strip_area = strip_area(self.strip)
        self.strip_area.hide()
        self._strip_key: object = None
        self._thumbnails: dict[tuple, tuple] = {}

        view = panel.view
        view.set_levels(
            span=SPANS,
            hatched=HATCHED,
            flag_marks={flag: letter for letter, flag in FLAG_KEYS.items()},
        )
        view.selection_made.connect(self._selection_made)
        view.clicked.connect(self._clicked)
        view.installEventFilter(self)
        panel.annotations_changed.connect(self._annotations_changed)
        tools.snap_changed.connect(self._snap_changed)
        panel.changed.connect(self._panel_changed)
        self.changed.connect(self._sync_channel)
        self.changed.connect(self.refresh_strip)
        for signal in (
            self.changed,
            self.preview_action.toggled,
            tools.snap_changed,
            panel.changed,
        ):
            signal.connect(self._preview_timer.start)

    # --- state -----------------------------------------------------------

    @property
    def settings(self) -> SnapSettings:
        """The settings with which edges are found: those of the recording."""
        return self.tools.settings

    @property
    def box_settings(self) -> SnapSettings:
        """The settings with which edges are found in the box being made."""
        pending = self.pending
        if pending is not None and pending.settings is not None:
            return pending.settings
        return self.settings

    def set_box_settings(self, settings: SnapSettings | None) -> bool:
        """Give the box being made settings of its own, or ``None`` for those
        of the recording, and look in it again; returns whether there is a box.

        They are kept with its annotation, as those its edges were found
        with, and not with the recording.
        """
        pending = self.pending
        if pending is None:
            return False
        pending.settings = settings
        if pending.looked and self.panel.sound is not None:
            self._look()
        self.changed.emit()
        return True

    def _snap_changed(self) -> None:
        """Look again in the box being made, with the settings as they are now."""
        pending = self.pending
        if pending is None or not pending.looked or self.panel.sound is None:
            return
        if pending.settings is not None:
            return  # its own settings have not changed
        self._look()
        self.changed.emit()

    def set_active(self, active: bool) -> None:
        """Start or end annotation mode."""
        if active == self.active:
            return
        self.active = active
        if not active:
            self.cancel()
        self.message = "" if active else "Annotation mode ended"
        with _blocked(self.mode_action):
            self.mode_action.setChecked(active)
        self.strip_area.setVisible(active)
        self._sync_actions()
        self.changed.emit()

    def set_level(self, level: str) -> None:
        """Mark annotations of ``level`` from now on."""
        if level not in LEVELS:
            raise ValueError(f"a level is one of {LEVELS}; got {level!r}")
        self.level = level
        if self.pending is not None:
            self.pending.label = self.labels.get(level, "")
        self.message = f"Marking {level}s"
        self._sync_actions()
        self.changed.emit()

    def _sync_channel(self) -> None:
        """Draw the selection in the lane of the channel it is of, alone."""
        channel = None
        if self.active and self.pending is not None:
            channel = self.pending.channel
        elif self.active and self.chosen is not None:
            channel = self.panel.annotations[self.chosen].channel
        self.panel.view.set_selection_channel(channel)

    def _shown_levels(self) -> None:
        view = self.panel.view
        hidden = {
            level
            for level, act in zip(LEVELS, self.show_actions, strict=True)
            if not act.isChecked()
        }
        view.set_levels(
            span=view.span_levels,
            hatched=view.hatched_levels,
            hidden=hidden,
            flag_marks=view.flag_marks,
        )

    def _current_label(self) -> str:
        """The label outlined in the strip: of the box, or the one chosen."""
        if self.pending is not None:
            return self.pending.label
        if self.chosen is not None:
            return self.panel.annotations[self.chosen].label
        return self.labels.get(self.level, "")

    def refresh_strip(self) -> None:
        """Show in the strip the labels of the level marked, as they are now."""
        if not self.active:
            return
        view, sound = self.panel.view, self.panel.sound
        settings = view.settings
        of_level = [
            (i, a)
            for i, a in enumerate(self.panel.annotations)
            if a.level == self.level
        ]
        key = (
            self.level,
            self._current_label(),
            settings.colormap,
            settings.db_range,
            id(sound),
            tuple(
                (a.start, a.stop, a.low, a.high, a.channel, a.label)
                for _, a in of_level
            ),
        )
        if key == self._strip_key:
            return
        self._strip_key = key
        current = self._current_label()
        if sound is None or not of_level:
            self.strip.set_exemplars(
                [],
                current,
                f"No {self.level}s yet: the first of each label "
                "will be shown here, to compare with",
            )
            return
        try:
            exemplars = self._exemplars(of_level)
        except Exception as e:  # anything a broken file can throw
            self.strip.set_exemplars([], current, f"⚠ The sound could not be read: {e}")
            return
        self.strip.set_exemplars(exemplars, current)

    def _exemplars(self, of_level: list[tuple[int, Annotation]]) -> list[Exemplar]:
        """The first annotation of each label, drawn to one scale."""
        sound = self._own_sound()
        assert sound is not None
        rate, nyquist = sound.samplerate, sound.samplerate / 2
        settings = self.panel.view.settings
        first: dict[str, tuple[int, Annotation]] = {}
        counts: dict[str, int] = {}
        for index, annotation in of_level:  # in order of time
            first.setdefault(annotation.label, (index, annotation))
            counts[annotation.label] = counts.get(annotation.label, 0) + 1
        # One band and one time scale for all, with a little room around.
        low = min((a.low or 0.0) * rate for _, a in of_level)
        high = max((a.high or 0.5) * rate for _, a in of_level)
        room = 0.05 * (high - low)
        low, high = max(low - room, 0.0), min(high + room, nyquist)
        longest = max(a.stop - a.start for _, a in first.values())
        margin = round(0.1 * longest)
        per_frame = WIDEST / (longest + 2 * margin)
        colors = colormap_colors(settings.colormap)
        exemplars = []
        for label, (index, annotation) in first.items():
            start = max(annotation.start - margin, 0)
            stop = min(annotation.stop + margin, sound.nframes)
            columns = min(max(round((stop - start) * per_frame), NARROWEST), WIDEST)
            channel = annotation.channel or 0
            cache = (
                start,
                stop,
                channel,
                low,
                high,
                columns,
                settings.colormap,
                settings.db_range,
            )
            if cache not in self._thumbnails:
                samples = sound.read_frames(start, stop - start, channels=channel)
                levels = thumbnail_levels(samples, rate, low, high, columns)
                self._thumbnails[cache] = thumbnail_image(
                    levels, colors, float(settings.db_range)
                )
            image, pixels = self._thumbnails[cache]
            exemplars.append(Exemplar(label, counts[label], index, image, pixels))
        return exemplars

    def _sync_actions(self) -> None:
        for level, act in zip(LEVELS, self.level_actions, strict=True):
            act.setEnabled(self.active)
            with _blocked(act):
                act.setChecked(level == self.level)
        self.preview_action.setEnabled(self.active)

    def describe(self) -> str:
        """What the status line says of the annotation mode, or ``""``."""
        if not self.active:
            return self.message
        parts = [f"Annotating {self.level}s"]
        if self.pending is not None:
            label, flags = self.pending.label, self.pending.flags
            what = (
                "box placed, Enter to look in it" if not self.pending.looked else "new"
            )
            parts.append(what)
        elif self.chosen is not None:
            chosen = self.panel.annotations[self.chosen]
            label, flags = chosen.label, chosen.flags
            parts.append(f"chosen: {chosen.level or 'annotation'}")
        else:
            label, flags = self.labels.get(self.level, ""), frozenset()
        parts.append(f"label {label}" if label else "no label")
        if flags:
            parts.append(" ".join(sorted(flags)))
        if self.message:
            parts.append(self.message)
        if self.preview:
            parts.append(f"Ctrl+R would make {len(self.preview)}")
        return " · ".join(parts)

    def _say(self, message: str) -> None:
        self.message = message
        self.changed.emit()

    # --- the recording ---------------------------------------------------

    def _panel_changed(self) -> None:
        """Let go of what was being done when the panel shows another sound."""
        if self.panel.sound is not self._sound_of:
            self._close()
            self.pending = self.chosen = None
            self._thumbnails = {}
            self.refresh_strip()

    def _close(self) -> None:
        if self._sound is not None:
            try:
                if self._source is not None:
                    self._source.close(self._sound)
            finally:
                self._sound = self._sound_of = self._source = None

    def _own_sound(self) -> Sound | None:
        """A sound of its own to look in; the view's is read by its thread."""
        panel = self.panel
        if panel.sound is None or panel.source is None:
            return None
        if self._sound_of is not panel.sound:
            self._close()
            self._source = panel.source
            self._sound = panel.source.open()
            self._sound_of = panel.sound
        return self._sound

    def _channel(self) -> int | None:
        sound = self.panel.sound
        if sound is None or sound.nchannels == 1:
            return None
        return self.panel.view.channel

    # --- making a box ----------------------------------------------------

    def _selection_made(self, new: bool) -> None:
        """A box was drawn (``new``), or a side of the selection was moved."""
        if not self.active:
            return
        selection = self.panel.view.selection
        if selection is None:
            return
        if self.chosen is not None and not new:
            self._move_chosen(selection)
            return
        pending = self.pending
        if new or pending is None or not pending.looked:
            # A box to look in: drawn, or placed with Tab and moved since.
            self.chosen = None
            self.panel.view.set_highlighted(None)
            self.pending = _Pending(
                rough=selection,
                channel=self._channel(),
                label=self.labels.get(self.level, ""),
                flags=pending.flags if pending is not None and not new else frozenset(),
            )
            self._look()
        # Else the edges that were found are moved by hand: that is seen when
        # it is kept, by comparing them.
        self.changed.emit()

    def _box(self, selection: Selection, channel: int | None) -> Annotation:
        """An annotation of what ``selection`` covers, in frames and fractions."""
        sound = self.panel.sound
        assert sound is not None
        return Annotation.of(
            sound,
            selection.start,
            selection.stop,
            selection.low,
            selection.high,
            channel=channel,
        )

    def _floor(
        self, sound: Sound, box: Annotation, settings: SnapSettings
    ) -> tuple[float | None, str, str]:
        """The level of the nearest stretch marked as noise, in the box's band.

        ``None`` if there is none: then the margins of the box are. Also says
        which it is, and gives what an annotation keeps of it as
        ``floor_from``: the noise's ``id``, or ``"margins"``.
        """
        margins = "the margins of the box"
        noise = [
            a
            for a in self.panel.annotations
            if a.level == "noise" and a.channel in (None, box.channel)
        ]
        if not noise:
            return None, margins, "margins"
        middle = (box.start + box.stop) / 2
        nearest = min(noise, key=lambda a: abs((a.start + a.stop) / 2 - middle))
        stretch = dataclasses.replace(nearest, low=box.low, high=box.high)
        try:
            floor = floor_of(sound, stretch, settings)
        except ValueError:  # shorter than a window
            return None, f"{margins} (the noise marked is too short)", "margins"
        rate = sound.samplerate
        said = f"the noise marked at {nearest.start / rate:.2f}–{nearest.stop / rate:.2f} s"
        return floor, said, nearest.id or "noise"

    def _look(self) -> None:
        """Find the edges of the sound in the pending box, and select them."""
        pending, view = self.pending, self.panel.view
        assert pending is not None
        pending.looked = True
        pending.found, pending.snap = None, None
        if self.level in UNSNAPPED:
            view.set_rough(None)
            self.message = "Kept as drawn"
            return
        sound = self._own_sound()
        if sound is None:
            return
        rough, settings = pending.rough, self.box_settings
        try:
            box = self._box(rough, pending.channel)
            pending.box = Box(box.start, box.stop, box.low, box.high)
            floor, pending.background, pending.floor_from = self._floor(
                sound, box, settings
            )
            if pending.original is None:
                edges = snap(sound, box, settings, floor_db=floor)
            else:
                edges = overlapping(
                    split(sound, box, settings, floor_db=floor), *pending.original
                )
        except Exception as e:  # anything a broken file can throw
            view.set_rough(None)
            self.message = f"⚠ The sound could not be read: {e}"
            return
        view.set_rough(rough)
        if edges is None:
            self.message = "Nothing found in the box: it is kept as drawn"
            return
        pending.found, pending.snap = edges, settings
        view.select(edges.start, edges.stop, rough.low, rough.high)
        open_sides = [
            side
            for side, cut in (("start", edges.open_start), ("end", edges.open_stop))
            if cut
        ]
        message = (
            f"The box cuts the sound off at its {' and '.join(open_sides)}"
            if open_sides
            else "Edges found"
        )
        if floor is not None:  # the margins are what is usual: not said
            message += f" · background from {pending.background}"
        if pending.settings is not None:
            message += " · with settings of this box"
        self.message = message

    def accept(self) -> bool:
        """Keep the pending box as an annotation; returns whether it was.

        A box placed with Tab and not looked in yet is looked in first, and
        kept by the next call. With an annotation chosen, it is let go of.
        """
        pending, view = self.pending, self.panel.view
        if pending is None:
            if self.chosen is not None:
                self.cancel()
            return False
        if not pending.looked:
            self._look()
            self.changed.emit()
            return False
        selection = view.selection
        if selection is None or self.panel.sound is None:
            return False
        box = self._box(selection, pending.channel)
        found = pending.found
        floor: tuple[float | None, str] = (None, "")
        rough = None
        if found is not None and (box.start, box.stop) == (found.start, found.stop):
            edges = "snap"
            settings = None if pending.snap is None else pending.snap.as_dict()
            floor, rough = (found.floor_db, pending.floor_from), pending.box
        else:
            edges, settings = "hand", None
        if self.level in UNSNAPPED:
            edges = ""
        annotations, original = self._without_replaced(pending)
        if original is not None:  # all else of it stays as it was
            annotation = dataclasses.replace(
                original,
                start=box.start,
                stop=box.stop,
                low=box.low,
                high=box.high,
                label=pending.label,
                flags=pending.flags,
                edges=edges,
                snap=settings,
                floor_db=floor[0],
                floor_from=floor[1],
                rough=rough,
                annotator=original.annotator or self.annotator,
            )
        else:
            annotation = dataclasses.replace(
                box,
                label=pending.label,
                flags=pending.flags,
                level=self.level,
                id=new_annotation_id(a.id for a in annotations),
                edges=edges,
                snap=settings,
                floor_db=floor[0],
                floor_from=floor[1],
                rough=rough,
                annotator=self.annotator,
            )
        annotation, warning = self._with_parent(annotation, annotations)
        if not self._store([*annotations, annotation]):
            return False
        self.pending = None
        view.set_rough(None)
        self._choose_id(annotation.id, select=True)
        self.labels[self.level] = annotation.label
        said = (
            f"{'Edges found again for' if original else 'Kept'} {self.level} "
            f"{annotation.label}"
        ).rstrip()
        self._say(f"{said} · {warning}" if warning else said)
        return True

    def accept_and_next(self) -> bool:
        """Keep the box (if there is one), and place the next one after it.

        The next box has the size, band and channel of the rough box of the
        one kept, and begins where that one ends. It is not looked in until
        it is moved, or Enter is pressed.
        """
        view = self.panel.view
        rough = self.pending.rough if self.pending is not None else None
        if self.pending is not None and not self.pending.looked:
            self._look()  # first see what is in it
        if self.pending is not None and not self.accept():
            return False
        if self.chosen is None:
            return False
        kept = self.panel.annotations[self.chosen]
        sound = self.panel.sound
        assert sound is not None
        if rough is None:  # from an annotation chosen
            selection = view.selection
            if selection is None:
                return False
            rough = selection
        width = rough.stop - rough.start
        start = float(kept.stop)
        stop = min(start + width, float(sound.nframes))
        if stop <= start:
            self._say("The end of the recording")
            return False
        guess = Selection(start, stop, rough.low, rough.high)
        self.chosen = None
        view.set_highlighted(None)
        view.set_rough(None)
        view.select(guess.start, guess.stop, guess.low, guess.high)
        self.pending = _Pending(
            rough=guess, channel=kept.channel, label=self.labels.get(self.level, "")
        )
        if stop > view.stop:  # keep it in view
            span = view.stop - view.start
            view.set_view(start - 0.25 * span, start + 0.75 * span)
        self.changed.emit()
        return True

    def split(self) -> bool:
        """Split the box into each sound in it; returns whether it was.

        The pending box's rough box is looked in, or the box of the
        annotation chosen, which is replaced by the parts.
        """
        sound, view = self._own_sound(), self.panel.view
        if sound is None:
            return False
        what = self._to_split()
        if what is None:
            self._say("Draw a box around the run first")
            return False
        box, annotations = what
        try:
            parts = self._parts(sound, box)
        except Exception as e:  # anything a broken file can throw
            self._say(f"⚠ The sound could not be read: {e}")
            return False
        if not parts:
            self._say("Nothing found in the box to split")
            return False
        warning = ""
        taken = {a.id for a in annotations}
        made = []
        for part in parts:
            part = dataclasses.replace(part, id=new_annotation_id(taken))
            taken.add(part.id)
            part, warning = self._with_parent(part, annotations)
            made.append(part)
        if not self._store(annotations + made):
            return False
        self.pending = None
        view.set_rough(None)
        self._choose_id(made[-1].id, select=False)
        view.clear_selection()
        said = f"Split into {len(made)}"
        self._say(f"{said} · {warning}" if warning else said)
        return True

    def _to_split(self) -> tuple[Annotation, list[Annotation]] | None:
        """What Ctrl+R splits, as the parts are to be but for their times;
        and the annotations they are to be among. ``None`` if nothing."""
        annotations = list(self.panel.annotations)
        if self.pending is not None:
            box = self._box(self.pending.rough, self.pending.channel)
            label, flags = self.pending.label, self.pending.flags
            annotations, _ = self._without_replaced(self.pending)
        elif self.chosen is not None:
            box = annotations.pop(self.chosen)
            label, flags = box.label, box.flags
        else:
            return None
        box = dataclasses.replace(
            box,
            label=label,
            flags=flags,
            level=self.level,
            annotator=self.annotator,
            id="",
            parent="",
        )
        return box, annotations

    def _parts(self, sound: Sound, box: Annotation) -> list[Annotation]:
        """The parts Ctrl+R makes of ``box``, with the settings of now."""
        settings = self.box_settings
        floor, _, floor_from = self._floor(sound, box, settings)
        return split_into(sound, box, settings, floor_db=floor, floor_from=floor_from)

    def refresh_preview(self) -> None:
        """Show where Ctrl+R would split, if it would make more than one.

        It is found again only when what it depends on has changed: the box,
        the settings, the noise marked. Changes call it a moment later, once
        they stop coming.
        """
        self._preview_timer.stop()
        panel, parts = self.panel, []
        key: object = None
        sound = panel.sound
        if (
            self.active
            and self.preview_action.isChecked()
            and self.level not in UNSNAPPED
            and sound is not None
            and (self.pending is not None or self.chosen is not None)
        ):
            what = self._to_split()
            if what is not None:
                box = what[0]
                noise = [a for a in panel.annotations if a.level == "noise"]
                key = (sound, box, self.box_settings, noise)
                if key == self._preview_key:
                    return
                own = self._own_sound()
                try:
                    found = self._parts(own, box) if own is not None else []
                except Exception:  # anything a broken file can throw: Ctrl+R says it
                    found = []
                parts = found if len(found) > 1 else []
        elif self._preview_key is None and not self.preview:
            return
        self._preview_key = key
        shown = bool(self.preview) or bool(parts)
        self.preview = parts
        if sound is not None and parts:
            rate = sound.samplerate
            panel.view.set_preview(
                [
                    Selection(
                        float(p.start),
                        float(p.stop),
                        0.0 if p.low is None else p.low * rate,
                        rate / 2 if p.high is None else p.high * rate,
                    )
                    for p in parts
                ],
                parts[0].channel,
            )
        else:
            panel.view.set_preview([], None)
        if shown:  # what the status line says of it changed
            self.changed.emit()

    def _with_parent(
        self, annotation: Annotation, annotations: list[Annotation]
    ) -> tuple[Annotation, str]:
        """``annotation`` with the parent it is a part of, and a warning if none."""
        above = PARENT_LEVEL.get(annotation.level)
        if above is None:
            return annotation, ""
        parent = find_parent(annotation, annotations, above)
        if parent is None:
            return dataclasses.replace(annotation, parent=""), f"Not inside a {above}"
        return dataclasses.replace(annotation, parent=parent.id), ""

    def _without_replaced(
        self, pending: _Pending
    ) -> tuple[list[Annotation], Annotation | None]:
        """The annotations without the one ``pending`` replaces, and that one.

        It is ``None`` for a new box, or if the annotation has gone since.
        """
        annotations = list(self.panel.annotations)
        for i, a in enumerate(annotations):
            if pending.replaces and a.id == pending.replaces:
                return annotations[:i] + annotations[i + 1 :], a
        return annotations, None

    def reopen(self) -> bool:
        """Look again in the annotation chosen, as a box being made.

        The rough box is the annotation with room on each side, half its
        length and at least 25 ms, so that there is background to measure and
        so that an edge it cut off can be found; of the sounds found in
        it, those that overlap the annotation are taken, and not neighbours
        that the room takes in. Enter keeps it in place of the annotation.
        Returns whether there was one to look in again.
        """
        panel, view = self.panel, self.panel.view
        sound = panel.sound
        if self.chosen is None or sound is None:
            self._say("Choose an annotation first: click on it")
            return False
        annotation = panel.annotations[self.chosen]
        if annotation.level in UNSNAPPED:
            self._say(f"A {annotation.level} is kept as drawn: nothing to look for")
            return False
        rate = sound.samplerate
        room = max(0.5 * (annotation.stop - annotation.start), 0.025 * rate)
        low = 0.0 if annotation.low is None else annotation.low * rate
        high = rate / 2 if annotation.high is None else annotation.high * rate
        rough = Selection(
            max(annotation.start - room, 0.0),
            min(annotation.stop + room, float(sound.nframes)),
            low,
            high,
        )
        self.chosen = None
        view.set_highlighted(None)
        if annotation.level in LEVELS and annotation.level != self.level:
            self.level = annotation.level
            self._sync_actions()
        self.pending = _Pending(
            rough=rough,
            channel=annotation.channel if sound.nchannels > 1 else None,
            label=annotation.label,
            flags=annotation.flags,
            replaces=annotation.id,
            original=(annotation.start, annotation.stop),
        )
        self._look()
        if self.pending.found is None:  # what was there is selected, to keep
            view.select(annotation.start, annotation.stop, low, high)
        self.changed.emit()
        return True

    def _store(self, annotations: list[Annotation]) -> bool:
        if self.panel.annotations_file is None:
            self._say("This recording has no file to keep annotations beside")
            return False
        ordered = sorted(annotations, key=lambda a: (a.start, a.stop))
        return self.panel.store_annotations(ordered)

    # --- the annotation chosen -------------------------------------------

    def _choose_id(self, id: str, *, select: bool) -> None:
        for index, annotation in enumerate(self.panel.annotations):
            if annotation.id == id:
                self.choose(index, select=select)
                return

    def choose(self, index: int, *, select: bool = True) -> None:
        """Choose an annotation: to label, flag, move or remove it.

        Its box is selected, its channel is the one that is played, and it is
        brought into view; the level marked becomes its own.
        """
        panel, view = self.panel, self.panel.view
        if not 0 <= index < len(panel.annotations) or panel.sound is None:
            return
        annotation = panel.annotations[index]
        self.pending, self.chosen, self._chosen_id = None, index, annotation.id
        view.set_rough(None)
        view.set_highlighted(index)
        if annotation.level in LEVELS and annotation.level != self.level:
            self.level = annotation.level
            self._sync_actions()
        if annotation.channel is not None:
            if annotation.channel not in view.channels:
                panel.show_channels([*view.channels, annotation.channel])
            view.listen(annotation.channel)
        if select:
            panel.select_annotation(index)
        span = view.stop - view.start
        if annotation.stop < view.start or annotation.start > view.stop:
            middle = (annotation.start + annotation.stop) / 2
            view.set_view(middle - span / 2, middle + span / 2)
        self.message = ""
        self.changed.emit()

    def step(self, direction: int) -> bool:
        """Choose the annotation before (-1) or after (1), of the level marked."""
        annotations, view = self.panel.annotations, self.panel.view
        candidates = [
            i for i, a in enumerate(annotations) if a.level == self.level
        ]  # in order of time, as they are kept
        if not candidates:
            self._say(f"No {self.level}s yet")
            return False
        if self.chosen is not None and self.chosen in candidates:
            at = candidates.index(self.chosen) + direction
        else:
            middle = (view.start + view.stop) / 2
            later = [i for i in candidates if annotations[i].start >= middle]
            at = candidates.index(later[0]) if later else len(candidates)
            if direction < 0:
                at -= 1
        if not 0 <= at < len(candidates):
            self._say(f"No more {self.level}s that way")
            return False
        self.choose(candidates[at])
        return True

    def _move_chosen(self, selection: Selection) -> None:
        """The box of the annotation chosen was dragged: keep where it is now."""
        assert self.chosen is not None
        annotation = self.panel.annotations[self.chosen]
        box = self._box(selection, annotation.channel)
        changes: dict[str, object] = {
            "start": box.start,
            "stop": box.stop,
            "low": box.low,
            "high": box.high,
        }
        if (box.start, box.stop) != (annotation.start, annotation.stop):
            changes.update(
                edges="hand", snap=None, floor_db=None, floor_from="", rough=None
            )
        self._change(**changes)

    def _change(self, **changes: object) -> bool:
        """Change the annotation chosen and keep it chosen."""
        assert self.chosen is not None
        annotations = list(self.panel.annotations)
        annotation = annotations[self.chosen]
        id = annotation.id or new_annotation_id(a.id for a in annotations)
        annotations[self.chosen] = dataclasses.replace(annotation, id=id, **changes)  # type: ignore[arg-type]
        if not self._store(annotations):
            return False
        self._choose_id(id, select=False)
        return True

    def remove(self) -> bool:
        """Take the annotation chosen away; returns whether it was."""
        if self.chosen is None:
            self._say("Choose an annotation first: click on it")
            return False
        annotation = self.panel.annotations[self.chosen]
        if not self.panel.remove_annotation(self.chosen):
            return False
        self.chosen = None
        self.panel.view.set_highlighted(None)
        self.panel.view.clear_selection()
        self._say(f"Removed {annotation.level or 'annotation'} {annotation.label}")
        return True

    def cancel(self) -> None:
        """Let go of the pending box and of the annotation chosen."""
        view = self.panel.view
        self.pending = self.chosen = None
        view.set_rough(None)
        view.set_highlighted(None)
        view.clear_selection()
        self.message = ""
        self.changed.emit()

    # --- labels and flags ------------------------------------------------

    def set_label(self, label: str) -> None:
        """Give the box, or the annotation chosen, this label; and the next."""
        self.labels[self.level] = label
        if self.pending is not None:
            self.pending.label = label
        elif self.chosen is not None:
            self._change(label=label)
        self._say("")

    def toggle_flag(self, flag: str) -> None:
        """Put ``flag`` on the box or the annotation chosen, or take it off."""
        if self.pending is not None:
            self.pending.flags = self.pending.flags ^ {flag}
            on = flag in self.pending.flags
        elif self.chosen is not None:
            flags = self.panel.annotations[self.chosen].flags ^ {flag}
            if not self._change(flags=flags):
                return
            on = flag in flags
        else:
            self._say("Draw a box or choose an annotation first")
            return
        self._say(f"{flag} {'on' if on else 'off'}")

    # --- events ----------------------------------------------------------

    def _clicked(self, x: float, y: float) -> None:
        if not self.active:
            return
        index = self.panel.view.annotation_at(x, y)
        if index is not None:
            self.choose(index)
        elif self.chosen is not None:
            self.cancel()

    def _annotations_changed(self) -> None:
        """Find the annotation chosen again, by its id, in the new ones."""
        annotations = self.panel.annotations
        if self.chosen is not None:
            ids = [a.id for a in annotations]
            if self._chosen_id and self._chosen_id in ids:
                self.chosen = ids.index(self._chosen_id)
            elif self._chosen_id or self.chosen >= len(annotations):
                self.chosen = None
        self.panel.view.set_highlighted(self.chosen)
        self.changed.emit()

    def _command(self, event: QKeyEvent) -> Callable[[], object] | None:
        """What a key does in annotation mode, or ``None`` if nothing."""
        key, text = event.key(), event.text()
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        none = modifiers == Qt.KeyboardModifier.NoModifier
        shift = modifiers == Qt.KeyboardModifier.ShiftModifier
        control = modifiers == Qt.KeyboardModifier.ControlModifier
        if none and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return self.accept
        if shift and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return self.reopen
        if none and key == Qt.Key.Key_Tab:
            return self.accept_and_next
        if none and key == Qt.Key.Key_Escape:
            return self.cancel
        if none and key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            return self.remove
        if (
            key == Qt.Key.Key_BracketLeft
            and not modifiers & ~Qt.KeyboardModifier.ShiftModifier
        ):
            return lambda: self.step(-1)
        if (
            key == Qt.Key.Key_BracketRight
            and not modifiers & ~Qt.KeyboardModifier.ShiftModifier
        ):
            return lambda: self.step(1)
        if control and key == Qt.Key.Key_R:
            return self.split
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            letter = chr(key)
            if none:
                return lambda: self.set_label(letter)
            if shift:
                flag = FLAG_KEYS.get(letter)
                if flag is None:
                    return lambda: self._say(f"No flag on Shift+{letter}")
                return lambda: self.toggle_flag(flag)
        if none and Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            return lambda: self.set_label(text or chr(key))
        return None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self.active or watched is not self.panel.view:
            return False
        kind = event.type()
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            return False
        assert isinstance(event, QKeyEvent)
        command = self._command(event)
        if command is None:
            return False
        if kind == QEvent.Type.ShortcutOverride:
            event.accept()  # the key is ours, not a shortcut's
            return True
        command()
        return True


class _blocked:
    """Change a widget's state without the signals that a user's change sends."""

    def __init__(self, obj: QObject) -> None:
        self.obj = obj

    def __enter__(self) -> None:
        self.was = self.obj.blockSignals(True)

    def __exit__(self, *exc: object) -> None:
        self.obj.blockSignals(self.was)
