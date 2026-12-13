# sound

[![GitHub CI status](https://github.com/gbeckers/sound/workflows/Test/badge.svg)](https://github.com/gbeckers/sound/actions/workflows/test.yml)

`sound` represents recordings and playback sequences as digital audio.
It reads NumPy arrays on demand, manages metadata and annotations, and
exports any stretch of a sound to a WAVE file.

Read short windows from an overnight field recording, combine a recorder's
separate channel files, or arrange two calls into a thousand-trial auditory
stimulus sequence. A human-readable YAML sidecar can describe the timeline
without copying the source audio. Recordings can carry measured sample rates,
timestamps with time zones, channel calibration descriptions, location
information, and notes in readable text sidecars.

> **Status: alpha.** `sound` is in daily use by the author, but API names,
> file formats, and behavior can still change between versions.

## Install

Python 3.12 or newer is required. Install from GitHub:

```sh
python -m pip install "sound @ git+https://github.com/gbeckers/sound"
```

Dependencies are NumPy, PyYAML (for sidecars), and `soundfile` (for formats
read through libsndfile). The library is implemented in Python; its dependencies
include compiled components. See [installation details](docs/installing.md).

## Quick start

Open a recording, read its first ten seconds (or less for a shorter file), and
export that selection:

```python
from sound import open_sound

with open_sound("recording.wav") as snd:
    print(snd.duration, snd.samplerate, snd.channel_names)

    stop = min(snd.nframes, round(10 * snd.samplerate))
    samples = snd.read_frames(0, stop)  # NumPy array: frames × channels
    result = snd.write("excerpt.wav", stop=stop)
    print(result.source_path)  # Reopen this path to include any exported sidecar.

    for block in snd.iter_blocks(1_000_000):
        ...  # Process the whole recording in blocks of at most 1,000,000 frames.
```

A frame contains one sample per channel. Reads load the requested windows
without first loading or converting the whole recording. Use the resulting
arrays with your analysis tools; `sound` handles recording access and
descriptions rather than signal analysis.

To inspect timing, channels, metadata, and WAVE chunks from a terminal:

```sh
python -m sound info recording.wav
```

## Recordings spanning several files

An audio path opens that file alone. To apply a YAML sidecar, pass its path
to `open_sound()`, even when it describes just one file. Save this example as
`night.sound.yaml` beside two stereo WAVE files:

```yaml
sound: 1
segments:
  - night_001.wav
  - night_002.wav
start: 2025-05-03T04:12:10+02:00
channels:
  - left
  - right
metadata:
  recordist: A. Recordist
  location: {description: Reed bed, latitude: 52.45, longitude: 5.36}
```

The segments follow each other without a gap. Open the sidecar through the
same API, and read across file boundaries or by recording time:

```python
from sound import open_sound

with open_sound("night.sound.yaml") as snd:
    print(snd.nframes, snd.channel_names)
    first_second = snd.read_at(snd.start_datetime, duration=1)
```

Sidecars can also describe channels stored in separate files and intermittent
recordings with gaps of unrecorded time. Reading across a gap raises by default;
substituting a fill value is an explicit choice. You can create sidecars by
hand or from Python. See [recordings of several files](docs/library.md#recordings-of-several-files).

## Metadata, timing, and annotations

Sidecars can supplement or override embedded metadata with:

- measured sample rates, including non-integer rates, for the recording's timeline;
- start timestamps with time zones, channel names, and location;
- channel scales and units describing how normalized samples relate to physical values;
- recordist, equipment, notes, and free-form user metadata.

Pass [`calibrated=True`](docs/library.md#reading-calibrated-samples) to read
floating samples in each selected channel's physical unit. Ordinary reads
leave the scales unapplied. Segments must
have matching declared calibration unless a common replacement is explicitly
supplied. Annotations store labeled time intervals and optional frequency bands
in separate JSON files.

Opening recordings and editing sidecars leave source audio unchanged. Exports
write new WAVE files with timing and metadata, using a companion sidecar for
information that cannot be represented in the audio file. The returned
`WriteResult` gives the WAVE path in `audio_path` and the optional YAML path
in `sidecar_path`. Use `open_sound(result.source_path)` for the saved recording.
Sidecars and annotations are text files you can inspect in an editor and track
in version control.

The [Python guide](docs/library.md) explains sample representations, time-based
reads, gap handling, calibration, annotations, and exports.

## Supported formats

Uncompressed WAVE files are read directly by `sound`, including RF64 and BW64.
Recorder metadata such as `bext` and `iXML` can also be inspected. Other formats,
such as FLAC, are read through libsndfile via `soundfile`; availability depends
on the installed backend. Audio export writes WAVE files.

## Documentation and graphical tools

- [Installing](docs/installing.md)
- [Reading recordings in Python](docs/library.md)
- [How audio files are read](docs/reading-files.md)
- [Sound sidecar file format](docs/sidecar-format.md)
- [Library design](docs/design.md)
- [API reference](docs/api.md)

The documentation can also be built as a website with Sphinx; see the
[development instructions](docs/installing.md#for-development).

For graphical browsing and sidecar editing, see
[soundexplorer](https://github.com/gbeckers/soundexplorer), which builds on
`sound`. This library is intended for use in Python programs and notebooks.

## Contributing and feedback

Bug reports, unclear behavior, and requests are welcome in the
[issue tracker](https://github.com/gbeckers/sound/issues). For a file-reading
problem, include the recorder model, file format, error message, and a small
example file if you can share one. See the
[development instructions](docs/installing.md#for-development) to work on the code.

## Use of AI in development

`sound` is developed by Gabriël Beckers with AI assistance, disclosed in commit
messages when used. Code changes are requested by the human maintainer and
committed only after review of the diffs, manual testing, and approval.
[AGENTS.md](AGENTS.md) defines the rules for AI assistance. The maintainer
retains responsibility for the code and scientific decisions.

## License

BSD 3-Clause; see [LICENSE](LICENSE).
