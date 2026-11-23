"""Annotation mode of the browser: marking songs and syllables from the keyboard."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("yaml")
pytest.importorskip("ruamel.yaml")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sound import SnapSettings, read_annotations
from soundgui.browser import BrowserWindow, _options

RATE = 48000
SLACK = 0.004 * RATE  # the window, the smoothing and a pixel or two
# The syllables in the right channel: (start, stop, Hz). The left has noise.
SYLLABLES = [(0.30, 0.34, 4000), (0.39, 0.43, 4000), (0.48, 0.52, 3000)]
TRILL = [(0.60 + 0.02 * i, 0.61 + 0.02 * i, 5000) for i in range(6)]
NONE = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
CONTROL = Qt.KeyboardModifier.ControlModifier


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def wav(make_wav):
    rng = np.random.default_rng(3)
    channels = 0.001 * rng.standard_normal((RATE, 2))
    for start, stop, hz in SYLLABLES + TRILL:
        a, b = round(start * RATE), round(stop * RATE)
        t = np.arange(b - a) / RATE
        fade = np.sin(np.minimum(1, np.minimum(t, t[::-1]) / 0.001) * np.pi / 2)
        channels[a:b, 1] += 0.3 * np.sin(2 * np.pi * hz * t) * fade
    return make_wav("rec.wav", channels.astype("float32"), RATE, bits=32, floating=True)


@pytest.fixture
def window(app, wav):
    window = BrowserWindow(wav)
    window.show()
    panel = window.panel
    panel.show_channels([1])
    panel.view.listen(1)
    app.processEvents()
    assert panel.view.finish()
    panel.annotator.set_active(True)
    yield window
    window.close()


def file_of(wav):
    return wav.with_name("rec.annot.csv")


def point(view, seconds, hz):
    return QPoint(round(view._x_of(seconds * RATE)), round(view._y_of(hz)))


def draw(view, start, stop, low, high):
    """Shift and drag a box from (start, high) to (stop, low)."""
    QTest.mousePress(view, Qt.MouseButton.LeftButton, SHIFT, point(view, start, high))
    QTest.mouseMove(view, point(view, stop, low))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, SHIFT, point(view, stop, low))


def key(view, k, modifiers=NONE):
    QTest.keyClick(view, k, modifiers)


def near(frame, seconds):
    return abs(frame - seconds * RATE) < SLACK


def test_a_box_is_looked_in_and_kept_with_its_label(window, wav):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    draw(view, 0.27, 0.37, 3000, 5000)
    assert view.rough is not None and near(view.rough.start, 0.27)
    assert near(view.selection.start, 0.30) and near(view.selection.stop, 0.34)
    assert "Edges found" in panel.status.text()
    assert view.selection_channel == 1  # drawn in its own lane alone
    key(view, Qt.Key.Key_A)
    key(view, Qt.Key.Key_Return)
    (kept,) = read_annotations(file_of(wav))
    assert (kept.level, kept.label, kept.channel, kept.edges) == (
        "syllable",
        "A",
        1,
        "snap",
    )
    assert SnapSettings.from_text(kept.snap) == SnapSettings()
    assert len(kept.id) == 8 and kept.parent == ""
    assert kept.low * RATE == pytest.approx(3000, rel=0.05)
    assert near(kept.start, 0.30) and near(kept.stop, 0.34)
    assert annotator.chosen == 0 and view.highlighted == 0 and view.rough is None
    assert "Not inside a song" in panel.status.text()
    # The next box gets the same label until another is given.
    draw(view, 0.36, 0.46, 3000, 5000)
    assert annotator.pending.label == "A"


def test_syllables_are_parts_of_their_song(window, wav):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    annotator.level_actions[0].trigger()  # songs
    assert annotator.level == "song"
    draw(view, 0.2, 0.85, 2000, 7000)
    key(view, Qt.Key.Key_1)
    key(view, Qt.Key.Key_Return)
    annotator.set_level("syllable")
    draw(view, 0.37, 0.45, 3000, 5000)
    key(view, Qt.Key.Key_Return)
    song, syllable = read_annotations(file_of(wav))
    assert (song.level, song.label) == ("song", "1")
    assert near(song.start, 0.30) and near(song.stop, 0.71)
    assert syllable.parent == song.id and near(syllable.start, 0.39)


def test_tab_keeps_the_box_and_places_the_next(window, wav):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    draw(view, 0.27, 0.37, 3000, 5000)
    key(view, Qt.Key.Key_A)
    key(view, Qt.Key.Key_Tab)
    pending = annotator.pending
    assert pending is not None and not pending.looked
    assert near(pending.rough.start, 0.34) and near(pending.rough.stop, 0.44)
    assert "Enter to look in it" in panel.status.text()
    key(view, Qt.Key.Key_B)
    key(view, Qt.Key.Key_Return)  # looks in it
    assert annotator.pending.looked and near(view.selection.start, 0.39)
    assert len(panel.annotations) == 1
    key(view, Qt.Key.Key_Return)  # keeps it
    first, second = read_annotations(file_of(wav))
    assert (first.label, second.label) == ("A", "B")
    assert near(second.start, 0.39) and near(second.stop, 0.43)


def test_edges_moved_by_hand_are_said_to_be(window, wav):
    view = window.panel.view
    draw(view, 0.27, 0.37, 3000, 5000)
    x = round(view._x_of(view.selection.start))
    y = round(view._y_of(4000))
    QTest.mousePress(view, Qt.MouseButton.LeftButton, NONE, QPoint(x, y))
    QTest.mouseMove(view, QPoint(x - 20, y))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, NONE, QPoint(x - 20, y))
    assert view.selection.start < 0.30 * RATE - SLACK
    key(view, Qt.Key.Key_Return)
    (kept,) = read_annotations(file_of(wav))
    assert (kept.edges, kept.snap) == ("hand", "")


def test_the_annotation_chosen_is_labelled_flagged_moved_and_removed(window, wav):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    for start, stop, _ in SYLLABLES[:2]:
        draw(view, start - 0.03, stop + 0.03, 3000, 5000)
        key(view, Qt.Key.Key_A)
        key(view, Qt.Key.Key_Return)
    key(view, Qt.Key.Key_Escape)
    assert annotator.chosen is None and view.selection is None
    assert view.selection_channel is None
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, NONE, point(view, 0.32, 4000))
    assert annotator.chosen == 0 and view.highlighted == 0
    key(view, Qt.Key.Key_C)
    key(view, Qt.Key.Key_S, SHIFT)
    key(view, Qt.Key.Key_O, SHIFT)
    key(view, Qt.Key.Key_O, SHIFT)
    first = read_annotations(file_of(wav))[0]
    assert (first.label, first.flags, first.edges) == ("C", {"shifted"}, "snap")
    # Its end, dragged later.
    x, y = round(view._x_of(view.selection.stop)), round(view._y_of(4000))
    QTest.mousePress(view, Qt.MouseButton.LeftButton, NONE, QPoint(x, y))
    QTest.mouseMove(view, QPoint(x + 15, y))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, NONE, QPoint(x + 15, y))
    moved = read_annotations(file_of(wav))[0]
    assert moved.stop > first.stop and (moved.edges, moved.id) == ("hand", first.id)
    assert annotator.chosen == 0
    key(view, Qt.Key.Key_BracketRight)
    assert annotator.chosen == 1
    key(view, Qt.Key.Key_BracketLeft)
    key(view, Qt.Key.Key_Delete)
    assert [a.start for a in read_annotations(file_of(wav))] == [
        panel.annotations[0].start
    ]
    assert annotator.chosen is None
    # Taken back, all of it, one change at a time.
    assert panel.undo() and len(read_annotations(file_of(wav))) == 2
    assert panel.undo() and read_annotations(file_of(wav))[0].edges == "snap"
    assert panel.redo() and read_annotations(file_of(wav))[0].edges == "hand"
    assert panel.undo_action.isEnabled() and panel.redo_action.isEnabled()


def test_undo_finds_the_annotation_chosen_again(window):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    for start, stop, _ in reversed(SYLLABLES[:2]):  # the later first
        draw(view, start - 0.03, stop + 0.03, 3000, 5000)
        key(view, Qt.Key.Key_Return)
    assert annotator.chosen == 0  # the earlier, kept last, comes first
    panel.undo()
    assert annotator.chosen is None  # it is not there any more
    panel.redo()
    annotator.choose(1)  # the later, kept first
    chosen = panel.annotations[1].id
    panel.undo()  # the earlier goes: the later is the first now
    assert annotator.chosen == 0 and panel.annotations[0].id == chosen
    panel.redo()
    assert annotator.chosen == 1 and view.highlighted == 1


def test_a_trill_is_split_into_its_elements(window, wav):
    view = window.panel.view
    draw(view, 0.58, 0.74, 4000, 6000)
    key(view, Qt.Key.Key_D)
    key(view, Qt.Key.Key_R, CONTROL)
    parts = read_annotations(file_of(wav))
    assert len(parts) == len(TRILL)
    for part, (start, stop, _) in zip(parts, TRILL, strict=True):
        assert near(part.start, start) and near(part.stop, stop)
        assert (part.label, part.edges, part.level) == ("D", "split", "syllable")
    assert len({p.id for p in parts}) == len(TRILL)
    assert "Split into 6" in window.panel.status.text()


def test_noise_is_kept_as_drawn_and_is_the_floor_after(window, wav):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    annotator.set_level("noise")
    draw(view, 0.05, 0.15, 3000, 5000)
    assert view.rough is None and near(view.selection.start, 0.05)
    key(view, Qt.Key.Key_Return)
    (noise,) = read_annotations(file_of(wav))
    assert (noise.level, noise.edges) == ("noise", "")
    annotator.set_level("syllable")
    # A box with no room in it for a floor: the noise gives one.
    draw(view, 0.305, 0.335, 3000, 5000)
    assert annotator.pending.found is not None
    assert annotator.pending.found.open_start and annotator.pending.found.open_stop


def test_nothing_found_is_kept_as_drawn(window, wav):
    panel = window.panel
    view = panel.view
    draw(view, 0.05, 0.15, 3000, 5000)
    assert "Nothing found" in panel.status.text()
    key(view, Qt.Key.Key_Return)
    (kept,) = read_annotations(file_of(wav))
    assert kept.edges == "hand" and near(kept.start, 0.05)


def test_keys_without_annotation_mode_are_the_views(window, wav):
    panel = window.panel
    view = panel.view
    panel.annotator.mode_action.trigger()  # off
    assert not panel.annotator.active
    assert "Annotation mode ended" in panel.status.text()
    draw(view, 0.27, 0.37, 3000, 5000)
    assert view.rough is None and near(view.selection.start, 0.27)
    key(view, Qt.Key.Key_A)
    key(view, Qt.Key.Key_Return)  # zooms to the selection
    assert not file_of(wav).exists()
    assert near(view.start, 0.27 - 0.005)


def test_flags_and_keys_that_are_not_there(window, wav):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    key(view, Qt.Key.Key_S, SHIFT)
    assert "Draw a box or choose" in panel.status.text()
    draw(view, 0.27, 0.37, 3000, 5000)
    key(view, Qt.Key.Key_Q, SHIFT)
    assert "No flag on Shift+Q" in panel.status.text()
    key(view, Qt.Key.Key_Delete)
    assert "Choose an annotation first" in panel.status.text()
    assert annotator.pending is not None  # still there
    key(view, Qt.Key.Key_BracketRight)
    assert "No syllables yet" in panel.status.text()


def test_another_recording_lets_go_of_the_box(window, wav, make_wav):
    panel = window.panel
    draw(panel.view, 0.27, 0.37, 3000, 5000)
    assert panel.annotator.pending is not None
    other = make_wav("other.wav", np.zeros((RATE, 1), dtype="int16"), RATE)
    panel.open(other)
    assert panel.annotator.pending is None and panel.annotator.chosen is None
    assert panel.annotator.active


def test_annotators_and_their_files(app, wav):
    assert _options(["b", "--annotator", "hb", "rec.wav", "--variant=hanna"]) == (
        ["b", "rec.wav"],
        {"annotator": "hb", "variant": "hanna"},
    )
    window = BrowserWindow()
    panel = window.panel
    panel.variant = "hanna"
    panel.annotator.annotator = "hb"
    panel.annotator.set_active(True)
    panel.open(wav)
    panel.show_channels([1])
    window.show()
    app.processEvents()
    view = panel.view
    view.listen(1)
    draw(view, 0.27, 0.37, 3000, 5000)
    key(view, Qt.Key.Key_Return)
    assert panel.annotations_file == wav.with_name("rec.hanna.annot.csv")
    (kept,) = read_annotations(panel.annotations_file)
    assert kept.annotator == "hb"
    assert not file_of(wav).exists()
    window.close()


# --- the exemplar strip and how levels are drawn ------------------------------


def test_a_thumbnail_shows_a_tone_in_its_row():
    from soundgui._exemplars import thumbnail_levels

    t = np.arange(round(0.05 * RATE)) / RATE
    tone = np.sin(2 * np.pi * 4000 * t)
    levels = thumbnail_levels(tone, RATE, 2000, 6000, columns=40, rows=41)
    assert levels.shape == (41, 40)
    # The highest row first: 4 kHz is in the middle.
    assert abs(int(levels.mean(axis=1).argmax()) - 20) <= 1
    assert levels.max() == pytest.approx(0, abs=1.5)  # a full-scale sine
    # A stretch shorter than a window is still shown.
    assert thumbnail_levels(tone[:50], RATE, 0, 24000, columns=5).shape[1] == 5
    with pytest.raises(ValueError, match="one channel"):
        thumbnail_levels(np.zeros((10, 2)), RATE, 0, 1, 3)


def test_the_strip_shows_the_first_of_each_label(window, app):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    strip = annotator.strip
    assert not annotator.strip_area.isHidden()
    assert strip.exemplars == [] and "No syllables yet" in strip.empty
    labels = [Qt.Key.Key_A, Qt.Key.Key_A, Qt.Key.Key_B]  # B is at 3 kHz
    for (start, stop, _), label in zip(SYLLABLES, labels, strict=True):
        draw(view, start - 0.03, stop + 0.03, 2500, 5000)
        key(view, label)
        key(view, Qt.Key.Key_Return)
    shown = [(e.label, e.count, e.index) for e in strip.exemplars]
    assert shown == [("A", 2, 0), ("B", 1, 2)]
    assert strip.current == "B"  # the label last given
    # One time scale: equally long syllables, equally wide thumbnails.
    widths = {e.image.width() for e in strip.exemplars}
    assert len(widths) == 1 and widths.pop() > 100
    # One frequency scale: the 3 kHz syllable's brightest row is lower.
    rows = [
        int(np.argmax((e.pixels & 0xFF).astype(float).mean(axis=1)))
        for e in strip.exemplars
    ]
    assert rows[0] < rows[1]  # rows count from the top: B is lower
    # Clicking a thumbnail chooses its annotation.
    cell = strip._cells()[1]
    QTest.mouseClick(strip, Qt.MouseButton.LeftButton, NONE, cell.center().toPoint())
    assert annotator.chosen == 2 and strip.current == "B"
    key(view, Qt.Key.Key_A)  # relabelled: B is no longer used
    assert [(e.label, e.count) for e in strip.exemplars] == [("A", 3)]
    # Another level, another strip; and none outside annotation mode.
    annotator.set_level("song")
    assert strip.exemplars == [] and "No songs yet" in strip.empty
    annotator.set_active(False)
    assert annotator.strip_area.isHidden()


def test_levels_can_be_hidden_and_are_drawn_their_own_way(window, app):
    panel = window.panel
    view, annotator = panel.view, panel.annotator
    assert view.span_levels == {"song"} and view.hatched_levels == {"noise"}
    assert view.flag_marks["shifted"] == "S"
    annotator.set_level("song")
    draw(view, 0.2, 0.85, 2000, 7000)
    key(view, Qt.Key.Key_1)
    key(view, Qt.Key.Key_F, SHIFT)
    key(view, Qt.Key.Key_Return)
    annotator.set_level("syllable")
    draw(view, 0.27, 0.37, 3000, 5000)
    key(view, Qt.Key.Key_S, SHIFT)
    key(view, Qt.Key.Key_Return)
    key(view, Qt.Key.Key_Escape)
    inside = (view._x_of(0.32 * RATE), view._y_of(4000))
    levels = [a.level for a in panel.annotations]
    song, syllable = levels.index("song"), levels.index("syllable")
    assert view.annotation_at(*inside) == syllable  # not its song
    songs = annotator.show_actions[0]
    syllables = annotator.show_actions[1]
    syllables.setChecked(False)
    assert view.hidden_levels == {"syllable"}
    assert view.annotation_at(*inside) == song
    songs.setChecked(False)
    assert view.annotation_at(*inside) is None
    shown = window.grab().toImage()
    songs.setChecked(True)
    syllables.setChecked(True)
    assert window.grab().toImage() != shown
