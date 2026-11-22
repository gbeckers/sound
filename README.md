# sound

A Python library for scientists and nature recordists working with audio recordings.

Recordings in the lab or the field can easily be hours or days long and are often cut into multiple audio files by 
recording hardware. `sound` treats segmented recordings as one object and enables efficient reading of long recordings 
as it reads only the parts that are asked for and nothing is converted, copied or cached on the way. A recording of a 
night in the rainforest opens as quickly as one of a second. In addition, `sound` enables the use of metadata that may 
be important for scientific work, such as floating-point sampling rates for precise timing, calibrated sound levels, 
location data, and arbitrary notes.

`sound` includes graphical user interface (GUI) components, such as a spectrogram browser that works efficiently with 
very long and/or segmented recordings, a data inspector that provides detailed audio information, and an editor that 
allows you to add or override metadata and define sound objects from segmented recordings. These components 
can each be used interactively from a command line interface, but a sound explorer also ties these components 
together allowing users to quickly browse and inspect recording data sets, listen to selections in time and frequency, 
and add metadata or annotations manually without having to know about or being exposed to any python code.


> **Status: alpha.** The tools are in daily use by the author, but names,
> file formats and behaviour can still change between versions. Audio files
> are never modified: everything `sound` writes goes into small text files
> next to them.


![The browser showing an hour of a recording](docs/images/browser-overview.png)

*An hour of Costa Rican rainforest in the browser.*

## What is in it

**A browser for recordings** (`sound-browser`)

- Oscillogram and spectrogram of recordings of any length, shown at once and
  refined while you look. No waiting for an overview to be computed, no extra
  files on disk.
- Zoom from a whole night down to single samples, in time and in frequency.
- Select a stretch of time and a band of frequencies; read off times,
  duration, frequencies, peak frequency and level.
- Listen to what you see. Play only the selected frequencies, so that a soft
  call is not drowned by noise above and below it. Slow playback down to hear
  ultrasound such as bats. Stereo from any two channels.
- Save a selection as a new file, with its time and description. The original
  recording is never touched.
- Annotate what you find: mark a selection with a label and a note. The
  annotations are kept in a plain table (CSV) beside the recording, and can
  be exported as a selection table for Raven.
- Several channels one below the other, to the same scale, for microphone
  arrays and stereo pairs.
- Time of day on the axis when the recording knows when it started.

See [Using the sound browser](docs/browser.md) for all of it.

**An explorer for folders of recordings** (`sound-explorer`)

- A folder tree that lists only audio files, with duration, channels, sample
  rate and start time next to each.
- Click a file to see its spectrogram, everything that is known about it
  (including the metadata that recorders write into WAVE files), or its
  description.
- Select the files or folders of a recording that the recorder split up,
  right-click, and choose **New recording from selection** to describe them
  as one recording.

![The explorer with a recording of a night selected](docs/images/explorer-overview.png)

See [Using the explorer](docs/explorer.md).

**Descriptions that live next to the audio: sidecars** (`sound-editor`)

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

You can write sidecars by hand or with the editor.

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

## Getting started

Open a folder of recordings:

```
sound-explorer /path/to/recordings
```

or a single recording:

```
sound-browser recording.wav
```

In the browser: scroll to zoom, drag to move, Shift + drag to select, Space to
play. The [browser guide](docs/browser.md) has the rest, and there are guides
for the [explorer](docs/explorer.md), for
[describing a recording](docs/editor.md) with a sidecar, and for the
[inspector](docs/inspector.md).

From a terminal, everything that is known about a file:

```
python -m sound info recording.wav
```

## Documentation

- [Installing](docs/installing.md)
- [Using the sound browser](docs/browser.md)
- [Reading recordings in Python](docs/library.md)
- [Design of the sidecar format and the `Sound` class](docs/design-proposal.md)
  (technical)

The same pages, with a reference of the Python library, are built as a website
with Sphinx from the `docs` folder.

## Contributing and feedback

Reports of files that do not open, of things that are unclear, and of what you
miss are welcome in the
[issue tracker](https://github.com/gbeckers/sound/issues). It helps to say
which recorder made the file.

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
