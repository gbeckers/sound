"""The sidecar editor window, driven without a display."""

import os
from datetime import datetime, timedelta, timezone

import pytest
from conftest import bext_chunk, ramp

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("yaml")
pytest.importorskip("ruamel.yaml")

from PySide6.QtWidgets import QApplication, QMessageBox

from sound import Channel, Segment, Sidecar, load_sidecar, open_sound, write_sidecar
from soundexplorer.editor import EditorWindow
from soundexplorer.inspector import InspectorWindow

CEST = timezone(timedelta(hours=2))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def files(make_wav):
    """Three one-second mono files stamped minutes apart, plus a stereo one."""
    paths = [
        make_wav(
            f"rec{i}.wav",
            ramp(1000, 1, 1000 * i),
            1000,
            extra=bext_chunk("2025-05-03", f"04:{i:02d}:00"),
        )
        for i in (2, 10, 1)
    ]
    return [*paths, make_wav("stereo.wav", ramp(1000, 2), 1000)]


def names(window):
    return [[f.name for f in segment] for segment in window.panel.segments]


def test_starts_empty_and_invalid(app):
    window = EditorWindow()
    assert window.windowTitle() == "New sidecar — Sidecar Editor"
    assert not window.panel.check()
    assert "Add at least one audio file" in window.panel.result.text()
    assert not window.panel.save_action.isEnabled()


def test_adding_files_orders_them_naturally(app, files):
    window = EditorWindow()
    window.panel.add_files(files[:3])
    assert names(window) == [["rec1.wav"], ["rec2.wav"], ["rec10.wav"]]
    assert window.windowTitle() == "New sidecar * — Sidecar Editor"
    assert window.panel.check()
    assert window.panel.result.text() == (
        "✓ 3 segments · 0:00:03.000 · 1 channel · 1,000 Hz · "
        "starts 2025-05-03 04:01:00+00:00"
    )
    row = window.panel.tree.topLevelItem(0)
    assert [row.text(c) for c in range(5)] == [
        "rec1.wav",
        "",
        "0:00:01.000",
        "1",
        "2025-05-03 04:01:00",
    ]


def test_arranging_segments(app, files):
    window = EditorWindow()
    window.panel.add_files(files[:3])
    assert window.panel.move(2, -5) == 0
    assert names(window) == [["rec10.wav"], ["rec1.wav"], ["rec2.wav"]]
    window.panel.sort_by_time()
    assert names(window) == [["rec1.wav"], ["rec2.wav"], ["rec10.wav"]]
    window.panel.remove([1])
    assert names(window) == [["rec1.wav"], ["rec10.wav"]]
    window.panel.add_files([files[0]])
    window.panel.sort_by_name()
    assert names(window) == [["rec1.wav"], ["rec2.wav"], ["rec10.wav"]]


def test_stacking_and_unstacking(app, files):
    window = EditorWindow()
    window.panel.add_files(files[:3])
    window.panel.stack([0, 2])
    assert names(window) == [["rec1.wav", "rec10.wav"], ["rec2.wav"]]
    stacked = window.panel.tree.topLevelItem(0)
    assert stacked.text(0) == "2 files stacked" and stacked.text(3) == "2"
    assert [stacked.child(i).text(0) for i in range(2)] == ["rec1.wav", "rec10.wav"]
    assert not window.panel.check()  # 2 channels, then 1
    assert "do not fit together" in window.panel.result.text()
    window.panel.remove([1])
    assert window.panel.check()
    assert window.panel.channels.rowCount() == 2
    window.panel.unstack([0])
    assert names(window) == [["rec1.wav"], ["rec10.wav"]]
    assert window.panel.channels.rowCount() == 1


def test_selection_drives_the_buttons(app, files):
    window = EditorWindow()
    window.panel.add_files(files[:3])
    assert not window.panel._remove_button.isEnabled()
    window.panel.tree.topLevelItem(0).setSelected(True)
    assert window.panel.selected_rows() == [0]
    assert (
        window.panel._remove_button.isEnabled()
        and window.panel._down_button.isEnabled()
    )
    assert (
        not window.panel._up_button.isEnabled()
        and not window.panel._stack_button.isEnabled()
    )
    window.panel.tree.topLevelItem(2).setSelected(True)
    assert (
        window.panel._stack_button.isEnabled()
        and not window.panel._down_button.isEnabled()
    )
    window.panel._stack_button.click()
    assert names(window) == [["rec1.wav", "rec10.wav"], ["rec2.wav"]]


def test_fields_become_a_sidecar(app, files):
    window = EditorWindow()
    window.panel.add_files(files[:2])
    window.panel.timing.setCurrentIndex(window.panel.timing.findData("embedded"))
    window.panel.fill.setText("0")
    window.panel.samplerate.setText("999.5")
    window.panel.start.setText("2025-05-03T04:00:00")
    window.panel.timezone.setCurrentText("Europe/Amsterdam")
    window.panel.set_segment_start(1, "2025-05-03 04:00:30+02:00")
    window.panel.channels.item(0, 0).setText("mic")
    window.panel.channels.item(0, 1).setText("0.5")
    window.panel.channels.item(0, 2).setText("Pa")
    window.panel._metadata["recordist"].setText("Gabriël")
    window.panel._metadata["microphones"].setText("MKH 8020, MKH 8040")
    window.panel.notes.setPlainText("windy")
    window.panel._location["description"].setText("reed bed")
    window.panel._location["latitude"].setText("52.45")
    window.panel.usermetadata.setPlainText("experiment: playback-07\ntag: 007\n")
    sc = window.panel.sidecar()
    assert sc == Sidecar(
        segments=(
            Segment((str(files[0]),)),
            Segment((str(files[1]),), datetime(2025, 5, 3, 4, 0, 30, tzinfo=CEST)),
        ),
        timing="embedded",
        fill=0.0,
        samplerate=999.5,
        start=datetime(2025, 5, 3, 4, 0, 0),
        timezone="Europe/Amsterdam",
        channels=(Channel("mic", 0.5, "Pa"),),
        metadata={
            "recordist": "Gabriël",
            "microphones": ["MKH 8020", "MKH 8040"],
            "notes": "windy",
            "location": {"description": "reed bed", "latitude": 52.45},
        },
        usermetadata={"experiment": "playback-07", "tag": "007"},
    )
    assert window.panel.check()
    assert window.panel.result.text().endswith("of gaps")


@pytest.mark.parametrize(
    "edit, message",
    [
        (lambda w: w.panel.samplerate.setText("48k"), "Sample rate must be a number"),
        (lambda w: w.panel.samplerate.setText("-1"), "`samplerate`"),
        (lambda w: w.panel.start.setText("noon"), "Start of recording must be a date"),
        (lambda w: w.panel.set_segment_start(1, "later"), "Start of segment 1"),
        (lambda w: w.panel.timezone.setCurrentText("Mars/Olympus"), "unknown timezone"),
        (lambda w: w.panel.fill.setText("zero"), "Fill value must be a number"),
        (lambda w: w.panel.channels.item(0, 1).setText("x"), "Scale of channel 0"),
        (lambda w: w.panel._location["latitude"].setText("N52"), "Location latitude"),
        (lambda w: w.panel.usermetadata.setPlainText("a: [1"), "not valid YAML"),
        (
            lambda w: w.panel.usermetadata.setPlainText("just text"),
            "`name: value` lines",
        ),
    ],
)
def test_invalid_fields_are_explained_and_block_saving(app, files, edit, message):
    window = EditorWindow()
    window.panel.add_files(files[:2])
    assert window.panel.check() and window.panel.save_action.isEnabled()
    edit(window)
    assert not window.panel.check()
    assert message in window.panel.result.text()
    assert not window.panel.save_action.isEnabled()
    assert not window.panel.inspect_action.isEnabled()


def test_unreadable_file_is_shown_in_the_list(app, files, tmp_path):
    broken = tmp_path / "broken.wav"
    broken.write_text("not audio at all, just text")
    window = EditorWindow()
    window.panel.add_files([files[0], broken])
    assert window.panel.tree.topLevelItem(0).text(2) == "cannot be read"
    assert not window.panel.check()


def test_save_new_sidecar_with_relative_names(app, files, tmp_path):
    window = EditorWindow()
    window.panel.add_files(files[:3])
    window.panel.samplerate.setText("999.5")
    path = tmp_path / "sidecars" / "session.sound.yaml"
    path.parent.mkdir()
    assert window.panel.save_as(path)
    assert window.windowTitle() == "session.sound.yaml — Sidecar Editor"
    assert load_sidecar(path) == Sidecar(
        segments=tuple(Segment((f"../rec{i}.wav",)) for i in (1, 2, 10)),
        samplerate=999.5,
    )
    assert open_sound(path).nframes == 3000


def test_open_edit_save_round_trip_keeps_comments(app, files, tmp_path):
    path = tmp_path / "session.sound.yaml"
    path.write_text(
        "# my session\n"
        "sound: 1\n"
        "segments:\n"
        "  - [rec1.wav, rec2.wav]   # first\n"
        "  - stereo.wav\n"
        "samplerate: 999.5   # measured\n"
        "start: 2025-05-03T04:00:00+02:00\n"
        "channels: [left, {name: right, scale: 0.5, unit: Pa}]\n"
        "metadata:\n"
        "  recordist: Gabriël   # me\n"
        "  location: {latitude: 52.45}\n"
        "usermetadata:\n"
        "  tag: 007\n",
        encoding="utf-8",
    )
    window = EditorWindow(path)
    assert window.windowTitle() == "session.sound.yaml — Sidecar Editor"
    assert names(window) == [["rec1.wav", "rec2.wav"], ["stereo.wav"]]
    assert window.panel.check()
    assert window.panel.samplerate.text() == "999.5"
    assert window.panel.start.text() == "2025-05-03T04:00:00+02:00"
    assert window.panel.channels.item(1, 0).text() == "right"
    assert window.panel.channels.item(1, 1).text() == "0.5"
    assert window.panel._metadata["recordist"].text() == "Gabriël"
    assert window.panel._location["latitude"].text() == "52.45"
    assert window.panel.usermetadata.toPlainText() == "tag: '007'\n"
    before = load_sidecar(path)
    assert window.panel.sidecar(path) == before  # loading and reading back is lossless

    window.panel._metadata["recordist"].setText("G. Beckers")
    assert window.windowTitle() == "session.sound.yaml * — Sidecar Editor"
    assert window.panel.save()
    assert window.windowTitle() == "session.sound.yaml — Sidecar Editor"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# my session"
    assert "  - [rec1.wav, rec2.wav]   # first" in lines
    assert "samplerate: 999.5   # measured" in lines
    assert "  recordist: G. Beckers # me" in lines  # comment kept, spacing not
    assert load_sidecar(path).metadata["recordist"] == "G. Beckers"


def test_opening_an_audio_file_starts_a_draft_for_it(app, files):
    window = EditorWindow(files[0])
    assert names(window) == [["rec2.wav"]]
    assert window.windowTitle() == "New sidecar — Sidecar Editor"


def test_inspect_result_shows_the_unsaved_draft(app, files):
    window = EditorWindow()
    window.panel.add_files(files[:2])
    window.panel.samplerate.setText("999.5")
    window.panel.inspect_result()
    inspector = window.panel._inspector
    assert isinstance(inspector, InspectorWindow)
    assert inspector.windowTitle() == "New sidecar — Sound Inspector"
    assert inspector.panel.info.find("Recording", "sample rate").value == "999.5 Hz"


def test_closing_with_unsaved_changes_asks_first(app, files, monkeypatch):
    window = EditorWindow()
    window.panel.add_files(files[:1])
    answers = iter(
        [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Discard]
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: next(answers))
    window.show()
    assert not window.close()  # cancelled: still open
    assert window.close()


def test_inspector_opens_the_editor_on_the_paired_sidecar(app, files):
    plain = InspectorWindow(files[0])
    plain.edit_sidecar()
    assert plain._editor.windowTitle() == "New sidecar — Sidecar Editor"
    sidecar = write_sidecar(files[0], samplerate=999.5)
    paired = InspectorWindow(files[0])
    paired.edit_sidecar()
    assert paired._editor.windowTitle() == f"{sidecar.name} — Sidecar Editor"
    assert paired._editor.panel.samplerate.text() == "999.5"
