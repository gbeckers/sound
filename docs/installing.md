# Installing

`sound` needs Python 3.12 or newer. It is not on PyPI yet; install it from
GitHub:

```
pip install "sound[all] @ git+https://github.com/gbeckers/sound"
```

That installs everything: the library, the programs, and support for all
file formats. If you only need the library in your own scripts, leave out
`[all]`; you then get the library for WAVE files, which needs only NumPy:

```
pip install "sound @ git+https://github.com/gbeckers/sound"
```

You can also pick the optional parts one by one, for example
`sound[sndfile]` or `sound[gui,sndfile]`:

| Extra | Gives you | Installs |
|---|---|---|
| `gui` | the browser, explorer, inspector and editor | PySide6, PyYAML, ruamel.yaml |
| `sidecar` | reading and writing sidecars from Python | PyYAML |
| `sndfile` | formats other than uncompressed WAVE | soundfile |
| `all` | all of the above | |

## File formats

Uncompressed WAVE files are read directly, including the large variants
(RF64, BW64) and the metadata that field recorders embed (`bext`, `iXML`, and
others). Other formats, such as FLAC and MP3, are read through libsndfile if
the `sndfile` extra is installed. [How audio files are read](reading-files.md)
has the details.

## The programs

After installing with the `all` or `gui` extra these commands are available:

| Command | What it opens |
|---|---|
| `sound-explorer [FOLDER]` | A folder of recordings: a list of the audio files in it, and for the one selected its spectrogram, what is known about it, and its description; see [Using the explorer](explorer.md) |
| `sound-browser [FILE]` | One recording as oscillogram and spectrogram; see [Using the sound browser](browser.md) |
| `sound-inspector [FILE]` | Everything that is known about one file; see [Using the inspector](inspector.md) |
| `sound-editor [FILE]` | The description (sidecar) of a recording; see [Describing a recording](editor.md) |
| `soundlab [FOLDER or FILE]` | The explorer with tools for bioacoustics, in development: marking sounds whose edges are found in the sound; see [Using the sound lab](lab.md) |

And in a terminal, without a window:

```
python -m sound info recording.wav
```

## For development

```
git clone https://github.com/gbeckers/sound
cd sound
pip install -e ".[dev,docs]"
pytest
sphinx-build -b html docs docs/_build/html
```

The pictures in the documentation are made by `docs/screenshots.py`; run it
again after a change to how the programs look.
