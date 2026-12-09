"""Makes the pictures of the programs that the documentation shows.

Run it after a change to how the programs look::

    python docs/screenshots.py /path/to/recordings

The pictures are of the author's recordings, which are not in the repository;
``RECORDING``, ``NIGHT`` and ``TAKES`` below say where they are under the
folder that is given. Pictures of which the recordings are missing are
skipped. Nothing is written in that folder: the programs are shown a
temporary folder that holds links to the audio files.

The windows are not shown on the screen (Qt's ``offscreen`` platform), so the
pictures are the same on every computer but for its fonts.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItemIterator,
)

from sound import dump_sidecar, load_sidecar
from soundexplorer._qt import application
from soundexplorer.browser import BrowserWindow
from soundexplorer.editor import EditorWindow
from soundexplorer.explorer import ExplorerWindow
from soundexplorer.inspector import InspectorWindow

# An hour of two channels, for the pictures of the browser.
RECORDING = "costarica_2013/rara_avis_morpho/20131215/hour01.wav"
# A night that the recorder cut into files, and the sidecar that makes them
# one recording: its description is shown, its channels are not.
NIGHT = "costarica_2013/rara_avis_dante/20131219"
NIGHT_FILES = "LS_502*.WAV"
NIGHT_SIDECAR = "LS_50249-LS_50254.sound.yaml"
# Takes of a recorder that writes a folder for each, with a file per track.
TAKES = "zoomf8/segments_and_split_channels"

# What the pictures say instead of the name of the temporary folder.
SHOWN_AS = "~/recordings"

IMAGES = Path(__file__).parent / "images"


def link(source: Path, folder: Path, pattern: str) -> list[Path]:
    """Link the files of ``source`` that match ``pattern`` into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    links = []
    for file in sorted(source.glob(pattern)):
        links.append(folder / file.name)
        links[-1].symlink_to(file)
    return links


def tidy(window, replace: dict[str, str]) -> None:
    """Write folders in the window as a reader would have them."""

    def clean(text: str) -> str:
        for old, new in replace.items():
            text = text.replace(old, new)
        return text

    for label in window.findChildren(QLabel):
        if label.text() != clean(label.text()):
            label.setText(clean(label.text()))
    for tree in window.findChildren(QTreeWidget):
        iterator = QTreeWidgetItemIterator(tree)
        while (item := iterator.value()) is not None:
            for column in range(tree.columnCount()):
                if item.text(column) != clean(item.text(column)):
                    item.setText(column, clean(item.text(column)))
            iterator += 1
    if window.statusBar().currentMessage():
        window.statusBar().showMessage(clean(window.statusBar().currentMessage()))


def grab(window, name: str, replace: dict[str, str] | None = None) -> None:
    app = QApplication.instance()
    app.processEvents()
    if replace:
        tidy(window, replace)
        app.processEvents()
    target = IMAGES / f"{name}.png"
    if not window.grab().save(str(target)):
        raise SystemExit(f"could not write {target}")
    print(target)


def settle(window) -> None:
    """Wait until the browser of ``window`` shows all it is going to."""
    panel = getattr(window, "browser", None) or window.panel
    QApplication.instance().processEvents()
    panel.view.finish(120)
    panel.info.finish(120)
    QApplication.instance().processEvents()


def point(view, x: float, y: float) -> None:
    """Move the pointer to a place in the picture of a recording."""
    position = QPointF(x, y)
    view.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            position,
            view.mapToGlobal(position),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


def browser_pictures(recording: Path, replace: dict[str, str]) -> None:
    window = BrowserWindow(recording)
    window.resize(960, 600)
    window.show()
    panel, view = window.panel, window.panel.view
    rate = view.sound.samplerate

    def frames(minutes: float, seconds: float = 0.0) -> float:
        return (minutes * 60 + seconds) * rate

    view.set_view(0, frames(60))
    settle(window)
    point(view, view._plot_rect().center().x(), view._y_of(9000))
    grab(window, "browser-overview", replace)

    # A minute, with a few calls selected.
    view.set_view(frames(40), frames(41))
    view.select(frames(40, 44.3), frames(40, 49.2), 9500, 15500)
    settle(window)
    point(view, view._plot_rect().center().x() - 120, view._y_of(13160))
    grab(window, "browser-selection", replace)

    # The same with lines and level at the pointer.
    panel.guides.setChecked(True)
    settle(window)
    point(view, view._plot_rect().center().x() - 120, view._y_of(6000))
    grab(window, "browser-guides", replace)
    panel.guides.setChecked(False)

    # Annotations; they are written beside the link, not beside the recording.
    assert panel.annotations_file.parent == recording.parent
    panel.annotate("calls", "three in a row")
    view.select(frames(40, 20.6), frames(40, 25.4), 8400, 11800)
    panel.annotate("burst")
    view.clear_selection()
    settle(window)
    view.leaveEvent(None)
    grab(window, "browser-annotations", replace)
    for index in reversed(range(len(panel.annotations))):
        panel.remove_annotation(index)

    # Both channels, the second one played.
    view.select(frames(40, 44.3), frames(40, 49.2), 9500, 15500)
    panel.show_channels([0, 1])
    view.listen(1)
    settle(window)
    grab(window, "browser-channels", replace)

    panel.show_channels([0])
    window.resize(1200, 760)
    panel.settings_action.setChecked(True)
    settle(window)
    grab(window, "browser-settings", replace)
    window.close()


def night_pictures(folder: Path, replace: dict[str, str]) -> None:
    sidecar = next(folder.glob("*.sound.yaml"))
    first = sorted(folder.glob("*.WAV"))[0]

    window = ExplorerWindow(folder)
    window.resize(1400, 760)
    window.show()
    window.centralWidget().setSizes([400, 1000])
    window.tree.setColumnWidth(0, 215)
    window.finish_scan()
    window.select_path(sidecar)
    view = window.browser.view
    settle(window)
    view.set_view(0, 13 * 3600 * view.sound.samplerate)
    settle(window)
    grab(window, "explorer-overview", replace)

    window.tabs.setCurrentIndex(1)  # Info
    grab(window, "explorer-info", replace)
    window.close()

    window = InspectorWindow(first)
    window.resize(900, 900)
    window.show()
    window.panel.tree.expandAll()
    grab(window, "inspector", replace)
    window.close()

    window = EditorWindow(sidecar)
    window.resize(1000, 900)
    window.show()
    window.panel.findChild(QSplitter).setSizes([240, 560])
    window.panel.findChild(QTabWidget).setCurrentIndex(2)  # Metadata
    window.panel.check()
    grab(window, "editor", replace)
    window.close()


def takes_pictures(folder: Path, replace: dict[str, str]) -> None:
    window = ExplorerWindow(folder)
    window.resize(1400, 760)
    window.show()
    window.finish_scan()
    tree = window.tree
    for i in range(tree.topLevelItemCount()):
        tree.topLevelItem(i).setSelected(True)
    window.new_recording()
    window.editor.check()
    grab(window, "explorer-new-recording", replace)
    window.editor.start_draft()  # nothing to ask about when closing
    window.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("recordings", type=Path, help="folder with the recordings")
    root = parser.parse_args().recordings.resolve()
    application(sys.argv[:1])
    IMAGES.mkdir(exist_ok=True)

    with tempfile.TemporaryDirectory() as temporary:
        shown = Path(temporary).resolve() / "recordings"
        # Files are named by their link here, by what it points to there.
        replace = {str(shown): SHOWN_AS, str(root): SHOWN_AS}

        if (root / RECORDING).is_file():
            (recording,) = link(
                (root / RECORDING).parent,
                shown / "rara_avis_2012",
                Path(RECORDING).name,
            )
            browser_pictures(recording, replace)
        else:
            print(f"skipped the browser: no {root / RECORDING}")

        if (root / NIGHT / NIGHT_SIDECAR).is_file():
            night = shown / "rara_avis_2013"
            files = link(root / NIGHT, night, NIGHT_FILES)
            described = load_sidecar(root / NIGHT / NIGHT_SIDECAR)
            dump_sidecar(
                dataclasses.replace(described, channels=None), night / NIGHT_SIDECAR
            )
            replace[str(root / NIGHT)] = f"{SHOWN_AS}/{night.name}"
            assert files
            night_pictures(night, replace)
        else:
            print(f"skipped the night: no {root / NIGHT / NIGHT_SIDECAR}")

        if (root / TAKES).is_dir():
            takes = shown / "zoom_f8"
            for take in sorted((root / TAKES).glob("*.TAKE")):
                link(take, takes / take.name, "*.WAV")
            replace[str(root / TAKES)] = f"{SHOWN_AS}/{takes.name}"
            takes_pictures(takes, replace)
        else:
            print(f"skipped the takes: no {root / TAKES}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
