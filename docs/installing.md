# Installing

`sound` needs Python 3.12 or newer. It is not on PyPI yet; install it from
GitHub:

```
pip install "sound @ git+https://github.com/gbeckers/sound"
```

That also installs NumPy, PyYAML (for sidecars) and
[soundfile](https://python-soundfile.readthedocs.io) (for formats other than
uncompressed WAVE, through libsndfile).

Saving a changed sidecar over an existing one keeps the comments in it if the
`ruamel.yaml` package is installed as well (`pip install ruamel.yaml`).

## File formats

Uncompressed WAVE files are read directly, including the large variants
(RF64, BW64) and the metadata that field recorders embed (`bext`, `iXML`, and
others). Other formats, such as FLAC and MP3, are read through libsndfile, by
way of the `soundfile` package. [How audio files are read](reading-files.md)
has the details.

## In a terminal

Everything that is known about a file, without writing Python:

```
python -m sound info recording.wav
```

## Looking for a graphical user interface?

GUI elements are not part of this library. If you need that, have a look at [soundexplorer](https://github.com/gbeckers/soundexplorer). If `soundexplorer` 
is installed, `snd.browse()` opens a GUI sound browser.

## For development

```
git clone https://github.com/gbeckers/sound
cd sound
pip install -e ".[dev,docs]"
pytest
sphinx-build -b html docs docs/_build/html
```
