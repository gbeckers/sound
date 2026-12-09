# Installing

`sound` needs Python 3.12 or newer. It is not on PyPI yet; install it from
GitHub:

```
pip install "sound[all] @ git+https://github.com/gbeckers/sound"
```

That installs the library with support for sidecars and for all file
formats. Without `[all]` you get the library for WAVE files, which needs only
NumPy:

```
pip install "sound @ git+https://github.com/gbeckers/sound"
```

You can also pick the optional parts one by one, for example
`sound[sndfile]`:

| Extra | Gives you | Installs |
|---|---|---|
| `sidecar` | reading and writing sidecars | PyYAML |
| `sndfile` | formats other than uncompressed WAVE | soundfile |
| `all` | both | |

Saving a changed sidecar over an existing one keeps the comments in it if the
`ruamel.yaml` package is installed as well (`pip install ruamel.yaml`).

## File formats

Uncompressed WAVE files are read directly, including the large variants
(RF64, BW64) and the metadata that field recorders embed (`bext`, `iXML`, and
others). Other formats, such as FLAC and MP3, are read through libsndfile if
the `sndfile` extra is installed. [How audio files are read](reading-files.md)
has the details.

## In a terminal

Everything that is known about a file, without writing Python:

```
python -m sound info recording.wav
```

## Programs with windows

The browser, the explorer, the inspector and the sidecar editor are not part
of this library: they are in [soundexplorer](https://github.com/gbeckers/soundexplorer), which installs `sound`
with it. With it installed, `snd.browse()` opens a recording that is open in
Python in the browser.

## For development

```
git clone https://github.com/gbeckers/sound
cd sound
pip install -e ".[dev,docs]"
pytest
sphinx-build -b html docs docs/_build/html
```
