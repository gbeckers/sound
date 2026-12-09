"""The recordings explorer window, driven without a display."""

import os

import pytest
from conftest import bext_chunk, ramp, wav_bytes

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("yaml")
pytest.importorskip("ruamel.yaml")

from PySide6.QtWidgets import QApplication, QMessageBox

from sound import load_sidecar, open_sound, write_sidecar
from soundexplorer.explorer import _EDITOR_TAB, _INFO_TAB, ExplorerWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def folder(tmp_path):
    """A trip with two days: three split files, and one file with a sidecar."""
    root = tmp_path / "trip"
    day1, day2 = root / "day1", root / "day2"
    day1.mkdir(parents=True)
    day2.mkdir()
    for i in (2, 10, 1):
        (day1 / f"rec{i}.wav").write_bytes(
            wav_bytes(
                ramp(1000, 1, 1000 * i),
                1000,
                extra=bext_chunk("2025-05-03", f"04:{i:02d}:00"),
            )
        )
    (day1 / "notes.txt").write_text("not a recording")
    (day1 / ".hidden.wav").write_bytes(wav_bytes(ramp(10), 1000))
    (day2 / "dawn.wav").write_bytes(wav_bytes(ramp(2000, 2), 1000))
    write_sidecar(day2 / "dawn.wav", samplerate=999.5)
    (day2 / "broken.wav").write_bytes(b"not audio at all")
    return root


def rows(window, parent=None):
    """The cells of every row below ``parent``, by name."""
    parent = parent or window.tree.invisibleRootItem()
    window.finish_scan()
    return {
        parent.child(i).text(0): [parent.child(i).text(c) for c in range(1, 6)]
        for i in range(parent.childCount())
    }


def open_folder(window, name):
    item = window._find(window.root / name, reveal=True)
    return rows(window, item)


def test_starts_empty_with_hints(app):
    window = ExplorerWindow()
    assert window.windowTitle() == "Recordings Explorer"
    assert "Open a folder" in window.location.text()
    assert "Select an audio file" in window.info.message.text()
    assert window.tree.topLevelItemCount() == 0
    assert not window._save_action.isEnabled()
    assert not window._reload_action.isEnabled()


def test_lists_folders_first_and_fills_them_when_opened(app, folder):
    window = ExplorerWindow(folder)
    assert window.windowTitle() == "trip — Recordings Explorer"
    assert list(rows(window)) == ["day1", "day2"]
    day1 = window.tree.topLevelItem(0)
    assert day1.childCount() == 0  # not read yet
    day1.setExpanded(True)
    listed = rows(window, day1)
    # Natural order; no hidden files, no files that are not recordings.
    assert list(listed) == ["rec1.wav", "rec2.wav", "rec10.wav"]
    assert listed["rec2.wav"] == [
        "0:00:01.000",
        "1",
        "1,000 Hz",
        "2025-05-03 04:02:00",
        "",
    ]


def test_rows_show_sidecars_and_what_they_describe(app, folder):
    window = ExplorerWindow(folder)
    listed = open_folder(window, "day2")
    assert list(listed) == ["broken.wav", "dawn.sound.yaml", "dawn.wav"]
    # The paired sidecar's sample rate applies to both rows.
    assert listed["dawn.wav"] == ["0:00:02.001", "2", "999.5 Hz", "", "dawn.sound.yaml"]
    assert listed["dawn.sound.yaml"][:3] == ["0:00:02.001", "2", "999.5 Hz"]
    assert listed["dawn.sound.yaml"][4] == "1 file"
    assert listed["broken.wav"][0] == "cannot be read"


def test_selecting_a_file_shows_its_info(app, folder):
    window = ExplorerWindow(folder)
    window.tabs.setCurrentIndex(_INFO_TAB)
    assert window.select_path(folder / "day1" / "rec2.wav")
    assert window.info.info.find("Recording", "frames").value == "1,000"
    assert window._copy_all_action.isEnabled()
    window.tree.clearSelection()
    assert window.info.info is None
    assert "Select an audio file" in window.info.message.text()


def test_a_file_argument_opens_its_folder_and_selects_it(app, folder):
    window = ExplorerWindow(folder / "day1" / "rec2.wav")
    assert window.root == folder / "day1"
    assert [p.name for p in window.selected_paths()] == ["rec2.wav"]


def test_tabs_are_filled_only_when_looked_at(app, folder):
    window = ExplorerWindow(folder)
    window.tabs.setCurrentIndex(_INFO_TAB)
    window.select_path(folder / "day1" / "rec2.wav")
    assert window.editor.segments == []
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    assert [[f.name for f in s] for s in window.editor.segments] == [["rec2.wav"]]
    window.select_path(folder / "day1" / "rec1.wav")
    assert window.info.path.name == "rec2.wav"
    window.tabs.setCurrentIndex(_INFO_TAB)
    assert window.info.path.name == "rec1.wav"


def test_an_audio_file_edits_its_paired_sidecar(app, folder):
    window = ExplorerWindow(folder)
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    window.select_path(folder / "day2" / "dawn.wav")
    assert window.editor.path == folder / "day2" / "dawn.sound.yaml"
    assert window.editor.samplerate.text() == "999.5"
    window.editor.samplerate.setText("998")
    assert window.tabs.tabText(_EDITOR_TAB) == "Sidecar *"
    window.editor.check()
    assert window._save_action.isEnabled()
    window._save_action.trigger()
    assert window.tabs.tabText(_EDITOR_TAB) == "Sidecar"
    assert load_sidecar(folder / "day2" / "dawn.sound.yaml").samplerate == 998
    # The selection stays, and the tree shows the new rate.
    assert [p.name for p in window.selected_paths()] == ["dawn.wav"]
    listed = rows(window, window._find(folder / "day2"))
    assert listed["dawn.wav"][2] == "998 Hz"


def test_several_audio_files_become_one_recording(app, folder):
    window = ExplorerWindow(folder)
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    day1 = window._find(folder / "day1", reveal=True)
    for i in range(day1.childCount()):
        day1.child(i).setSelected(True)
    names = [[f.name for f in s] for s in window.editor.segments]
    assert names == [["rec1.wav"], ["rec2.wav"], ["rec10.wav"]]
    assert not window.editor.dirty
    assert window.editor.check()
    target = folder / "day1" / "morning.sound.yaml"
    assert window.editor.save_as(target)
    with open_sound(target) as sound:
        assert sound.nframes == 3000
    # The new sidecar is listed, selected, and named next to its files.
    assert window.selected_paths() == (target,)
    listed = rows(window, window._find(folder / "day1"))
    assert listed["morning.sound.yaml"][0] == "0:00:03.000"
    assert listed["morning.sound.yaml"][4] == "3 files"
    assert listed["rec10.wav"][4] == "morning.sound.yaml"
    assert window.editor.path == target and not window.editor.dirty
    window.tabs.setCurrentIndex(_INFO_TAB)
    assert window.info.info.find("Recording").value == "3 segments"


def test_selections_that_cannot_be_edited_are_explained(app, folder):
    window = ExplorerWindow(folder)
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    assert "Select a sidecar" in window.editor_message.text()
    day2 = window._find(folder / "day2", reveal=True)
    for i in range(day2.childCount()):
        day2.child(i).setSelected(True)
    assert window._editor_stack.currentIndex() == 0
    assert "Select one sidecar" in window.editor_message.text()
    assert not window._save_action.isEnabled()
    (folder / "day2" / "bad.sound.yaml").write_text("sound: 99\nsegments: [x.wav]\n")
    window.reload()
    window.select_path(folder / "day2" / "bad.sound.yaml")
    assert "unsupported sidecar version" in window.editor_message.text()
    day2 = window._find(folder / "day2")
    assert day2.isExpanded()
    assert rows(window, day2)["bad.sound.yaml"][0] == "cannot be read"


def test_unsaved_changes_guard_the_selection(app, folder, monkeypatch):
    window = ExplorerWindow(folder)
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    window.select_path(folder / "day2" / "dawn.wav")
    window.editor.samplerate.setText("998")
    answers = iter(
        [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Discard]
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: next(answers))
    window.select_path(folder / "day1" / "rec1.wav")  # cancelled
    assert [p.name for p in window.selected_paths()] == ["dawn.wav"]
    assert window.editor.samplerate.text() == "998" and window.editor.dirty
    window.select_path(folder / "day1" / "rec1.wav")  # discarded
    assert [p.name for p in window.selected_paths()] == ["rec1.wav"]
    assert not window.editor.dirty
    assert [[f.name for f in s] for s in window.editor.segments] == [["rec1.wav"]]
    assert load_sidecar(folder / "day2" / "dawn.sound.yaml").samplerate == 999.5


def test_reload_keeps_open_folders_and_picks_up_new_files(app, folder):
    window = ExplorerWindow(folder)
    window.select_path(folder / "day1" / "rec2.wav")
    (folder / "day1" / "rec3.wav").write_bytes(wav_bytes(ramp(500), 1000))
    (folder / "day1" / "rec2.wav").unlink()
    window.reload()
    day1 = window._find(folder / "day1")
    assert day1.isExpanded()
    assert list(rows(window, day1)) == ["rec1.wav", "rec3.wav", "rec10.wav"]
    assert window.selected_paths() == ()
    assert window.info.info is None


# --- a recording made of folders -------------------------------------------


@pytest.fixture
def card(tmp_path):
    """Two takes, each a folder with a file per channel, and a file beside them."""
    root = tmp_path / "card"
    for take, clock in ((1, "04:00:00"), (2, "04:00:01")):
        folder = root / f"rec_{take:03d}.TAKE"
        folder.mkdir(parents=True)
        for track in (1, 2):
            (folder / f"rec_{take:03d}_Tr{track}.WAV").write_bytes(
                wav_bytes(
                    ramp(1000, 1, 1000 * take),
                    1000,
                    extra=bext_chunk("2025-05-03", clock),
                )
            )
    (root / "loose.wav").write_bytes(wav_bytes(ramp(500), 1000))
    return root


def select(window, *paths):
    window.tree.clearSelection()
    for path in paths:
        window._find(path, reveal=True).setSelected(True)


def drafted(window):
    return [[f.name for f in files] for files in window.editor.segments]


def test_folders_are_made_one_recording(app, card, monkeypatch):
    window = ExplorerWindow(card)
    takes = sorted(card.glob("*.TAKE"))
    assert not window._new_recording_action.isEnabled()
    select(window, *takes)
    assert window.selected_paths() == ()  # folders are not what the tabs show
    assert window._new_recording_action.isEnabled()
    window._new_recording_action.trigger()
    assert window.tabs.currentIndex() == _EDITOR_TAB
    assert drafted(window) == [
        ["rec_001_Tr1.WAV", "rec_001_Tr2.WAV"],
        ["rec_002_Tr1.WAV", "rec_002_Tr2.WAV"],
    ]
    assert window.editor.check()  # as it does by itself a moment later
    assert not window.editor.dirty and window._save_action.isEnabled()

    # It is saved beside the folders, and is what is selected then.
    target = card / "rec_001-rec_002.sound.yaml"
    monkeypatch.setattr(
        "soundexplorer.editor.QFileDialog.getSaveFileName",
        lambda parent, title, suggestion, *rest: (suggestion, ""),
    )
    assert window.editor.save()
    assert load_sidecar(target).segments[1].files == (
        "rec_002.TAKE/rec_002_Tr1.WAV",
        "rec_002.TAKE/rec_002_Tr2.WAV",
    )
    assert window.selected_paths() == (target,)
    with open_sound(target) as sound:
        assert (sound.nframes, sound.nchannels) == (2000, 2)
    window.close()


def test_a_folder_stands_for_all_that_is_in_it(app, card):
    window = ExplorerWindow(card)
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    select(window, card / "rec_001.TAKE", card / "loose.wav")
    # The one file that is selected is what the tabs are about, until asked.
    assert drafted(window) == [["loose.wav"]]
    assert window.new_recording()
    assert drafted(window) == [["loose.wav"], ["rec_001_Tr1.WAV", "rec_001_Tr2.WAV"]]
    # Other folders: what was made goes, and nothing is made unasked.
    select(window, card / "rec_002.TAKE")
    assert window._editor_stack.currentIndex() == 0 and drafted(window) == []
    assert window.new_recording()
    assert drafted(window) == [["rec_002_Tr1.WAV", "rec_002_Tr2.WAV"]]
    window.close()


def test_several_files_are_arranged_when_selected(app, card):
    window = ExplorerWindow(card)
    window.tabs.setCurrentIndex(_EDITOR_TAB)
    select(window, *sorted((card / "rec_001.TAKE").glob("*.WAV")))
    assert drafted(window) == [["rec_001_Tr1.WAV", "rec_001_Tr2.WAV"]]
    window.close()


def test_no_recording_is_made_of_a_sidecar_or_of_nothing(app, card, tmp_path):
    empty = card / "empty"
    empty.mkdir()
    write_sidecar(card / "loose.wav")
    window = ExplorerWindow(card)
    select(window, empty)
    assert window._new_recording_action.isEnabled() and not window.new_recording()
    assert "no audio files" in window.statusBar().currentMessage()
    select(window, card / "loose.sound.yaml", card / "rec_001.TAKE")
    assert not window._new_recording_action.isEnabled()
    assert not window.new_recording()
    window.close()


def test_many_files_are_asked_about(app, card, monkeypatch):
    from soundexplorer import explorer

    monkeypatch.setattr(explorer, "_MANY_FILES", 3)
    asked = []
    answer = QMessageBox.StandardButton.No

    def question(parent, title, text, *rest):
        asked.append(text)
        return answer

    monkeypatch.setattr(explorer.QMessageBox, "question", question)
    window = ExplorerWindow(card)
    select(window, *sorted(card.glob("*.TAKE")))
    assert not window.new_recording() and "4 audio files" in asked[0]
    assert drafted(window) == []
    answer = QMessageBox.StandardButton.Yes
    assert window.new_recording() and len(drafted(window)) == 2
    window.close()


def test_the_browser_follows_a_sidecar_that_is_saved(app, folder):
    from soundexplorer.explorer import _BROWSER_TAB

    window = ExplorerWindow(folder)
    dawn = folder / "day2" / "dawn.wav"
    window.select_path(dawn)
    browser, view = window.browser, window.browser.view
    assert window.tabs.currentIndex() == _BROWSER_TAB and view.finish()
    assert browser.sound.channel_names == ("ch0", "ch1")
    assert view.calibration(0) is None
    # What is looked at: both channels, a part of the time, a selection.
    browser.show_channels([0, 1])
    view.set_view(500, 1500)
    view.select(700, 900, 100, 200)
    looked_at = (view.start, view.stop, view.channels, view.selection)

    window.tabs.setCurrentIndex(_EDITOR_TAB)
    table = window.editor.channels
    for column, text in enumerate(("mic", "2.0", "Pa")):
        table.item(0, column).setText(text)
    assert window.editor.check() and window.editor.save()

    # Without selecting anything else, the browser shows what was saved.
    window.tabs.setCurrentIndex(_BROWSER_TAB)
    assert browser.sound.channel_names == ("mic", "ch1")
    assert browser.channel.text() == "All channels"
    assert browser._channel_actions[0].text() == "mic"
    assert view.calibration(0).reference == "20 µPa"
    assert (view.start, view.stop, view.channels, view.selection) == looked_at
    assert view.finish() and view._wave_label(0).endswith(" Pa")
    window.close()
