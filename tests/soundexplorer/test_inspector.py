"""The inspector window, driven without a display."""

import os

import pytest
from conftest import bext_chunk, ramp

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("yaml")

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from sound import write_sidecar
from soundexplorer.inspector import InspectorWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def wav(make_wav):
    return make_wav(
        "rec.wav", ramp(48000, 2), extra=bext_chunk("2025-05-03", "04:12:10")
    )


def rows(window, *, visible_only=False):
    """All (property, value) rows in the tree, depth first."""
    found = []

    def walk(item):
        if not (visible_only and item.isHidden()):
            found.append((item.text(0), item.text(1)))
        for i in range(item.childCount()):
            walk(item.child(i))

    for i in range(window.panel.tree.topLevelItemCount()):
        walk(window.panel.tree.topLevelItem(i))
    return found


def test_starts_empty_with_a_hint(app):
    window = InspectorWindow()
    assert window.windowTitle() == "Sound Inspector"
    assert "drop one here" in window.panel.message.text()
    assert window.panel.info is None
    assert not window._copy_all_action.isEnabled()
    assert not window._reload_action.isEnabled()


def test_shows_a_file(app, wav):
    window = InspectorWindow(wav)
    assert window.windowTitle() == "rec.wav — Sound Inspector"
    assert window.centralWidget().currentIndex() == 1
    sections = [
        window.panel.tree.topLevelItem(i).text(0)
        for i in range(window.panel.tree.topLevelItemCount())
    ]
    assert sections == ["Recording", "Channels", "File"]
    shown = dict(rows(window))
    assert shown["frames"] == "48,000"
    assert shown["originationdate"] == "2025-05-03"  # down to chunk fields
    assert window.panel.tree.topLevelItem(0).isExpanded()
    assert not window.panel.tree.topLevelItem(2).isExpanded()


def test_filter_narrows_and_clearing_restores(app, wav):
    window = InspectorWindow(wav)
    everything = rows(window, visible_only=True)
    window.panel.filter.setText("ORIGINATION")
    visible = rows(window, visible_only=True)
    assert [label for label, _ in visible] == [
        "File",
        "RIFF chunks",
        "'bext'",
        "originationdate",
        "originationtime",
    ]
    window.panel.filter.setText("")
    assert rows(window, visible_only=True) == everything


def test_copy(app, wav):
    window = InspectorWindow(wav)
    window.panel.copy_all()
    text = QApplication.clipboard().text()
    assert text.startswith("rec.wav\n  Recording: one audio file\n")
    window.panel.tree.topLevelItem(0).child(1).setSelected(True)
    window.panel.copy_selection()
    assert QApplication.clipboard().text() == "frames: 48,000"


def test_reload_picks_up_a_new_sidecar(app, wav):
    window = InspectorWindow(wav)
    assert dict(rows(window))["sample rate"] == "48,000 Hz"
    write_sidecar(wav, samplerate=47998.7)
    window.panel.reload()
    assert dict(rows(window))["sample rate"] == (
        "47,998.7 Hz (file header says 48,000 Hz)"
    )


def test_unreadable_file_shows_the_reason(app, wav, tmp_path):
    window = InspectorWindow(wav)
    window.panel.open(tmp_path / "missing.wav")
    assert window.centralWidget().currentIndex() == 0
    assert "Could not open" in window.panel.message.text()
    assert "missing.wav" in window.panel.message.text()
    assert window.panel.info is None
    assert window._reload_action.isEnabled()  # so the user can retry
    assert not window._copy_all_action.isEnabled()


def test_dropping_a_file_opens_it(app, wav):
    window = InspectorWindow()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(wav))])
    window.dropEvent(
        QDropEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert window.windowTitle() == "rec.wav — Sound Inspector"
