# Installing

Install from PyPI with Python 3.12 or newer.

```sh
python -m pip install "sound>=0.2.0"
```

The minimum version in this command prevents installing the incompatible
0.1.0 API. To reproduce an environment using this release, specify
`sound==0.2.0`. See the [release notes](https://github.com/gbeckers/sound/blob/main/CHANGELOG.md)
before upgrading existing projects.

Dependencies are NumPy, PyYAML (for sidecars), and
[soundfile](https://python-soundfile.readthedocs.io) (for formats other than
uncompressed WAVE, through libsndfile). The library is implemented in Python;
its dependencies include compiled components. Reading uncompressed WAVE uses
the native reader without loading libsndfile.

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

## Development version

To try the latest code on the main branch, install from GitHub with Git
available on your system.

```sh
python -m pip install "sound @ git+https://github.com/gbeckers/sound@main"
```

## For development

```sh
git clone https://github.com/gbeckers/sound
cd sound
python -m pip install -e ".[dev,docs]"
python -m pytest
python -m sphinx -b html docs docs/_build/html
```
