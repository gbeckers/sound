# Installing

Python 3.12 or newer is required. Install from GitHub:

```sh
python -m pip install "sound @ git+https://github.com/gbeckers/sound"
```

Dependencies are NumPy, PyYAML (for sidecars), and
[soundfile](https://python-soundfile.readthedocs.io) (for formats other than
uncompressed WAVE, through libsndfile). The library is implemented in Python;
its dependencies include compiled components. Reading uncompressed WAVE uses
the native reader without loading libsndfile.

Saving a changed sidecar over an existing one keeps the comments in it if the
`ruamel.yaml` package is installed as well (`python -m pip install ruamel.yaml`).
Without it, the update rewrites the file and warns that comments are lost.

## File formats

Uncompressed WAVE files are read directly, including the large variants
(RF64, BW64) and the metadata that field recorders embed (`bext`, `iXML`, and
others). Other formats, such as FLAC and MP3, are read through libsndfile via
`soundfile`; availability depends on the installed backend.
[How audio files are read](reading-files.md)
has the details.

## In a terminal

Inspect timing, channels, metadata, and WAVE chunks without writing Python:

```sh
python -m sound info recording.wav
python -m sound info recording.sound.yaml
```

The first command reports the audio file's own information. The second
applies the named sidecar. The same choice applies to `python -m sound benchmark`.

## Graphical tools

For graphical browsing and sidecar editing, see
[soundexplorer](https://github.com/gbeckers/soundexplorer). If it is installed,
{meth}`~sound.Sound.browse` opens its browser for a recording. The GUI is
provided by that package rather than by `sound`.

## For development

```sh
git clone https://github.com/gbeckers/sound
cd sound
python -m pip install -e ".[dev,docs]"
python -m pytest
python -m sphinx -b html docs docs/_build/html
```
