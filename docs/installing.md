# Installing

`sound` needs Python 3.12 or newer. It is not on PyPI yet; install it from
GitHub:

```
pip install "sound[gui,sndfile] @ git+https://github.com/gbeckers/sound"
```

The parts in brackets are optional:

| Extra | Gives you | Installs |
|---|---|---|
| `gui` | the browser, explorer, inspector and editor | PySide6, PyYAML, ruamel.yaml |
| `sidecar` | reading and writing sidecars from Python | PyYAML |
| `sndfile` | formats other than uncompressed WAVE | soundfile |

Without extras you get the library for WAVE files, which needs only NumPy.

## File formats

Uncompressed WAVE files are read directly, including the large variants
(RF64, BW64) and the metadata that field recorders embed (`bext`, `iXML`, and
others). Other formats, such as FLAC, are read through libsndfile if the
`sndfile` extra is installed.

## The programs

After installing with the `gui` extra these commands are available:

| Command | What it opens |
|---|---|
| `sound-explorer [FOLDER]` | A folder of recordings: a list of the audio files in it, and for the one selected its spectrogram, what is known about it, and its description |
| `sound-browser [FILE]` | One recording as oscillogram and spectrogram; see [Using the sound browser](browser.md) |
| `sound-inspector [FILE]` | Everything that is known about one file |
| `sound-editor [FILE]` | The description (sidecar) of a recording |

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
