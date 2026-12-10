# sound

A Python library for scientists and nature recordists working with audio recordings.

Field or lab recording sessions can easily be hours or days long and are often saved as multiple audio files by 
recording hardware. `sound` treats chunked or segmented recordings as one object and enables easy and efficient reading 
of potentially very long recordings. In addition, `sound` enables the use of metadata that audio files do not support 
but that may be important for scientific work, such as floating-point sampling rates for precise timing, calibrated 
sound levels, location data, and arbitrary notes.

`sound` is designed as a pure Python library and has only minimal dependencies. It provides a Python API and is intended 
for programmatic use, e.g. in other Python programs, from a Python command line interpreter, or a Jupyter notebook. It 
contains no graphical user interface (GUI) functionality. Looking for a program that lets you visually explore 
recordings and describe them without writing Python? Have a look at [soundexplorer](https://github.com/gbeckers/soundexplorer), which is built on this library.


> **Status: alpha.** `sound` is in daily use by the author, but names, file formats and behavior can still change 
> between versions. Audio files are never modified: everything `sound` writes goes into small text files next to them.


## What is in it

**One way to read recordings, however they are stored**

- A single audio file, a recording that the recorder split into many files, channels that were written to separate 
  files, sessions with silence in between: each is a `Sound`, read in the same way.
- Samples are read from disk when you ask for them, as NumPy arrays. A recording of a night opens as quickly as one 
  of a second; nothing is converted, copied or cached.
- Recordings that know when they started can be read by time of day.
- What field recorders embed in WAVE files (`bext`, `iXML` and others) is read and can be shown in full.
- Parts of recordings are written to new files with their time and description.
- Annotations, stretches of a recording with a label and a note, are kept in a JSON text file beside it, read as a 
  table, and exported as selection tables for Raven.

**Descriptions that live next to the audio: sidecars**

A sidecar is a small, readable text file (YAML) next to your audio files. It
says:

- which files together are one recording: a long recording that the recorder
  split into parts, channels that were written to separate files, or sessions
  with silence in between;
- what the files themselves get wrong or leave out: the true sample rate, when
  the recording started and in which time zone, what each channel is, and how
  sample values translate to physical units such as pascal;
- who recorded what, where and with which equipment.

```yaml
sound: 1
segments:
  - [night_001.wav]
  - [night_002.wav]
start: 2025-05-03T04:12:10+02:00
channels:
  - name: left
  - name: right
metadata:
  recordist: A. Recordist
  location: {description: Reed bed, latitude: 52.45, longitude: 5.36}
  microphones: [Sennheiser MKH 8020, Sennheiser MKH 8020]
```

You can write sidecars by hand, from Python, or with the editor of [soundexplorer](https://github.com/gbeckers/soundexplorer).

**A Python library** (`import sound`)

For analysis, the same recordings as NumPy arrays, read on demand:

```python
from sound import open_sound

with open_sound("night.sound.yaml") as snd:    # or a single audio file
    print(snd.duration, snd.samplerate, snd.channel_names)

    first_minute = snd.read_frames(0, int(60 * snd.samplerate))

    for block in snd.iter_blocks(1_000_000):   # the whole night, bit by bit
        ...

    snd.write("first_minute.wav", 0, int(60 * snd.samplerate))
```

A recording that knows when it started can also be read by time of day
(`snd.read_at(when, duration)`), and a recording of many files behaves exactly
like one of a single file.

## File formats

Uncompressed WAVE files are read directly, including the large variants
(RF64, BW64) and the metadata that field recorders embed (`bext`, `iXML`, and
others). Other formats, such as FLAC, are read through
[libsndfile](http://www.mega-nerd.com/libsndfile/) if the optional
`soundfile` package is installed.

## Installing

`sound` version 0.2.0 needs Python 3.12 or newer. It is not on PyPI yet; install it from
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

## Getting started

```python
from sound import open_sound

with open_sound("recording.wav") as snd:
    print(snd)
    samples = snd.read_frames(0, 48000)    # frames × channels
```

[Reading recordings in Python](docs/library.md) has the rest. From a
terminal, everything that is known about a file:

```
python -m sound info recording.wav
```

## Documentation

- [Installing](docs/installing.md)
- [Reading recordings in Python](docs/library.md)
- [How audio files are read](docs/reading-files.md)
- [Design of the sidecar format and the `Sound` class](docs/design-proposal.md)
  (technical)

The same pages, with a reference of the Python library, are built as a website
with Sphinx from the `docs` folder.

## Use of AI in development
The sound library is developed by Gabriël Beckers. This development often involves the assistance of AI, in which case 
this is stated in the commit message. Changes to code are only introduced at the request of the human maintainer and 
commited after inspection of the diffs, manual testing, and approval. The project includes an [AGENTS.md](AGENTS.md) 
file stating rules for AI assistance.

## Contributing and feedback

Reports of files that do not open, of things that are unclear, and of what you miss are welcome in the 
[issue tracker](https://github.com/gbeckers/sound/issues). It helps to say which recorder made the file.

To work on the code:

```
git clone https://github.com/gbeckers/sound
cd sound
pip install -e ".[dev,docs]"
pytest
sphinx-build -b html docs docs/_build/html    # the documentation
```

## License

BSD 3-clause; see [LICENSE](LICENSE).
