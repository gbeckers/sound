"""The ``sound-*`` commands when the ``gui`` extra is missing."""

import sys

import pytest

from soundexplorer import _launch


def test_missing_gui_package_is_explained(monkeypatch, capsys):
    # A ``None`` entry makes the import fail as if the package were absent.
    monkeypatch.delitem(sys.modules, "soundexplorer.inspector", raising=False)
    for name in [m for m in sys.modules if m.partition(".")[0] == "PySide6"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "PySide6", None)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", None)

    assert _launch.inspector(["/usr/bin/sound-inspector"]) == 1
    err = capsys.readouterr().err
    assert "sound-inspector needs" in err
    assert 'pip install "sound[gui]"' in err
    assert "PySide6" in err


def test_other_import_errors_are_not_hidden(monkeypatch):
    def broken(name):
        raise ModuleNotFoundError("No module named 'elsewhere'", name="elsewhere")

    monkeypatch.setattr(_launch, "import_module", broken)
    with pytest.raises(ModuleNotFoundError):
        _launch.browser(["sound-browser"])


def test_browse_explains_a_missing_gui_package(monkeypatch):
    import soundexplorer

    for name in [m for m in sys.modules if m.partition(".")[0] == "PySide6"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delitem(sys.modules, "soundexplorer.browser", raising=False)
    monkeypatch.setitem(sys.modules, "PySide6", None)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", None)
    with pytest.raises(ImportError, match=r"sound\[gui\]"):
        soundexplorer.browse("anything.wav")
