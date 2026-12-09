"""The lab: its tools on the windows of the explorer, and its command."""

import subprocess
import sys

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("yaml")
pytest.importorskip("ruamel.yaml")

from PySide6.QtWidgets import QApplication

from sound import Annotation, read_annotation_file, write_annotations
from soundexplorer.browser import BrowserWindow
from soundexplorer.explorer import _BROWSER_TAB
from soundlab import SnapSettings, _launch
from soundlab.lab import LabBrowserWindow, LabWindow
from soundlab.tools import LabTools

RATE = 48000


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def wav(make_wav):
    rng = np.random.default_rng(5)
    return make_wav(
        "rec.wav",
        (0.001 * rng.standard_normal((RATE, 1))).astype("float32"),
        RATE,
        bits=32,
        floating=True,
    )


def test_finding_edges_needs_no_window():
    """``import soundlab`` brings neither Qt nor the explorer with it."""
    code = (
        "import sys, soundlab; "
        "print(sorted({m.split('.')[0] for m in sys.modules} "
        "& {'PySide6', 'soundexplorer'}))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"


def test_the_explorer_does_not_need_the_lab():
    code = (
        "import sys, soundexplorer.explorer, soundexplorer.browser; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] == 'soundlab'))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"


def test_the_browser_of_the_lab_has_its_tools(app, wav):
    window = LabBrowserWindow(wav)
    window.show()
    app.processEvents()
    tools, panel = window.tools, window.panel
    assert isinstance(tools, LabTools) and tools.panel is panel
    assert window.windowTitle() == "rec.wav — Sound Lab"
    texts = [a.text() for a in window.annotate_menu.actions() if a.text()]
    assert texts[0] == "Annotation &mode" and texts[-2:] == ["&Undo", "&Redo"]
    assert "Pre&view split" in texts and "&Annotate selection…" in texts
    # The strip is under the picture and the form in the settings panel.
    tools.annotator.set_active(True)
    panel.settings_action.setChecked(True)
    app.processEvents()
    assert tools.annotator.strip_area.isVisible() and tools.form.isVisible()
    assert panel.status.text().startswith("Annotating syllables")
    tools.annotator.set_active(False)
    assert panel.status.text().startswith("Annotation mode ended")
    window.close()


def test_tools_take_what_the_panel_already_shows(app, wav):
    """Put on a panel after a recording was opened in it, as a window does."""
    own = SnapSettings(threshold_db=9, hop=32)
    file = wav.with_name("rec.annot.json")
    write_annotations(file, [Annotation(0, 10)], snap=own.as_dict())
    window = BrowserWindow(wav)
    assert window.panel.annotation_settings == own.as_dict()
    tools = LabTools(window.panel)
    assert tools.own == own == tools.settings == tools.form.settings()
    # Settings of the recording go through the panel into its file.
    told = []
    tools.snap_changed.connect(lambda: told.append(tools.settings))
    assert tools.set_own(SnapSettings(dip_db=6))
    assert told == [SnapSettings(dip_db=6)]
    assert read_annotation_file(file).snap == SnapSettings(dip_db=6).as_dict()
    assert tools.set_own(None) and tools.settings == tools.defaults
    assert read_annotation_file(file).snap is None
    window.close()


def test_the_lab_is_the_explorer_with_its_tools(app, wav):
    window = LabWindow(wav)
    window.show()
    window.finish_scan()
    app.processEvents()
    assert window.windowTitle().endswith("— Sound Lab")
    assert window.tools.panel is window.browser
    window.tabs.setCurrentIndex(_BROWSER_TAB)
    app.processEvents()
    assert window.browser.sound is not None
    texts = [a.text() for a in window.annotate_menu.actions() if a.text()]
    assert texts[0] == "Annotation &mode" and texts[-2:] == ["&Undo", "&Redo"]
    window.tools.annotator.set_active(True)
    assert window.browser.status.text().startswith("Annotating syllables")
    window.close()


def test_the_command_explains_a_missing_gui_package(monkeypatch, capsys):
    monkeypatch.delitem(sys.modules, "soundlab.lab", raising=False)
    for name in [m for m in sys.modules if m.partition(".")[0] == "PySide6"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "PySide6", None)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", None)

    assert _launch.lab(["/usr/bin/soundlab"]) == 1
    err = capsys.readouterr().err
    assert "soundlab needs" in err and 'pip install "sound[gui]"' in err
    assert "PySide6" in err

    def broken(name):
        raise ModuleNotFoundError("No module named 'elsewhere'", name="elsewhere")

    monkeypatch.setattr(_launch, "import_module", broken)
    with pytest.raises(ModuleNotFoundError):
        _launch.lab(["soundlab"])
