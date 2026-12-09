"""The tools of the lab, put on a browser panel of the explorer.

:class:`LabTools` gives a :class:`~soundexplorer.browser.BrowserPanel` the
annotation mode (see :mod:`soundlab._annotating`), the strip of exemplars
under the picture, and the Annotation section of the settings panel, which
says how edges are found in the sound. It keeps the settings they are found
with: those of the recording, which its annotations file holds, or else the
defaults, which last between sessions.

The explorer knows nothing of this: the panel is used through what it offers
to tools, so that it is the same panel with or without them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu

from soundexplorer.browser import BrowserPanel

from ._annotating import Annotator
from ._snapform import SnapForm
from ._snapsettings import SnapSettings

__all__ = ["LabTools"]

# Under which the defaults are kept between sessions.
_DEFAULTS_KEY = "snap/defaults"


def _snap_settings(values: Mapping[str, Any]) -> SnapSettings:
    """The settings that an annotations file keeps by name; ValueError if
    they are not settings of a snap."""
    try:
        return SnapSettings.from_dict(values)
    except TypeError as e:
        raise ValueError(str(e)) from None


class LabTools(QObject):
    """Annotation mode and its settings, on ``panel``.

    Make one for a panel, once; it lives as long as the panel does.
    :attr:`snap_changed` is emitted when the settings with which edges are
    found in the recording are other ones: see :attr:`settings`.
    """

    snap_changed = Signal()

    def __init__(self, panel: BrowserPanel) -> None:
        super().__init__(panel)
        self.panel = panel
        #: The settings with which edges are found in the recording, as its
        #: annotations file keeps them; ``None``: the defaults.
        self.own: SnapSettings | None = None
        #: The settings with which edges are found in a recording that has
        #: none of its own; kept between sessions.
        self.defaults = SnapSettings()
        #: Annotation mode: see :mod:`soundlab._annotating`.
        self.annotator = Annotator(panel, self)
        #: How edges are found in the recording: see :mod:`soundlab._snapform`.
        self.form = SnapForm()
        self.form.edited.connect(self._edited)
        self.form.box_only.connect(self._box_only)
        self.form.reset.connect(lambda: self.set_own(None))
        self.form.made_default.connect(self._made_default)

        panel.add_below_view(self.annotator.strip_area)
        panel.add_settings(self.form)
        panel.add_status(self.annotator.describe)
        self.annotator.changed.connect(panel.refresh_status)
        self.annotator.changed.connect(self._show)
        panel.settings_changed.connect(self.annotator.refresh_strip)
        panel.annotation_settings_changed.connect(self._settings_read)
        panel.restored.connect(self._restored)
        # What the panel shows and keeps already.
        self._settings_read()
        if panel.store is not None:
            self._restored()

    # --- the settings ----------------------------------------------------

    @property
    def settings(self) -> SnapSettings:
        """The settings with which edges are found in the recording now.

        Its own, as its annotations file keeps them, or else the defaults.
        """
        return self.own or self.defaults

    def set_own(self, settings: SnapSettings | None) -> bool:
        """Give the recording settings of its own, or ``None`` for the defaults.

        They are kept in its annotations file at once, without what can be
        undone: they say how edges are to be found, not where they are.
        Returns whether they were kept; not if the file could not be read,
        since it is not written over then.
        """
        kept = self.panel.set_annotation_settings(
            None if settings is None else settings.as_dict()
        )
        self._show()  # what is in use now, or still
        if kept:
            self.snap_changed.emit()
        return kept

    def _settings_read(self) -> None:
        """Take the settings of the recording as its annotations file has them."""
        panel = self.panel
        kept = panel.annotation_settings
        try:
            self.own = None if kept is None else _snap_settings(kept)
        except ValueError as e:
            # Not ours to find edges with, and not ours to write over.
            self.own = None
            panel.refuse_annotations(f"{panel.annotations_file}, snap: {e}")
            return
        self._show()

    def _restored(self) -> None:
        """Take the defaults as they are kept between sessions."""
        store = self.panel.store
        if store is None:
            return
        try:
            text = store.value(_DEFAULTS_KEY, "", type=str)
            self.defaults = SnapSettings.from_text(str(text))
        except (TypeError, ValueError):  # not written by us, or by an older us
            self.defaults = SnapSettings()
        self._show()
        self.snap_changed.emit()

    def _edited(self, settings: SnapSettings) -> None:
        """Settings were changed in the panel: of the box alone, or else of
        the recording."""
        pending = self.annotator.pending
        if pending is not None and pending.settings is not None:
            self.annotator.set_box_settings(settings)
        else:
            self.set_own(settings)

    def _box_only(self, only: bool) -> None:
        if not self.annotator.set_box_settings(self.settings if only else None):
            self._show()  # no box: nothing to be only for

    def _made_default(self) -> None:
        self.defaults = self.annotator.box_settings  # as shown
        store = self.panel.store
        if store is not None:
            store.setValue(_DEFAULTS_KEY, self.defaults.as_text())
        self._show()
        self.snap_changed.emit()

    def _show(self) -> None:
        """Show the settings in use, and whose they are, in the settings panel."""
        annotator = self.annotator
        pending = annotator.pending if annotator.active else None
        self.form.show_settings(
            annotator.box_settings,
            own=self.own is not None,
            defaults=self.defaults,
            box=None if pending is None else pending.settings is not None,
            background="" if pending is None else pending.background,
        )
        self.form.setEnabled(not self.panel.annotations_error)

    # --- in a window -----------------------------------------------------

    def fill_menu(self, menu: QMenu, before: QAction | None = None) -> None:
        """Put the actions of annotation mode in ``menu``: at its end, or
        before the action ``before``."""
        annotator = self.annotator
        groups = (
            [annotator.mode_action],
            annotator.level_actions,
            [annotator.preview_action],
            annotator.show_actions,
        )
        for group in groups:
            if before is None:
                menu.addActions(group)
                menu.addSeparator()
            else:
                menu.insertActions(before, group)
                menu.insertSeparator(before)
