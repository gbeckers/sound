# sound

[![PyPI version](https://img.shields.io/pypi/v/sound.svg)](https://pypi.org/project/sound/)
[![Supported Python versions](https://img.shields.io/pypi/pyversions/sound.svg)](https://pypi.org/project/sound/)
[![GitHub CI status](https://github.com/gbeckers/sound/actions/workflows/test.yml/badge.svg)](https://github.com/gbeckers/sound/actions/workflows/test.yml)
[![Documentation status](https://app.readthedocs.org/projects/sound/badge/?version=stable)](https://sound.readthedocs.io/en/stable/)
[![License: BSD 3-Clause](https://img.shields.io/badge/license-BSD--3--Clause-blue.svg)](https://github.com/gbeckers/sound/blob/main/LICENSE)

`sound` represents recordings and playback sequences as digital audio.
It reads NumPy arrays on demand, manages metadata and annotations, and
exports any stretch of a sound to a WAVE file.

Read short windows from an overnight field recording, combine a recorder's
separate channel files, or arrange two calls into a thousand-trial auditory
stimulus sequence. A human-readable YAML sidecar can describe the timeline
without copying the source audio. Recordings can carry measured sample rates,
timestamps with time zones, channel calibration descriptions, location
information, and notes in readable text sidecars.

`sound` has been created with scientists and soundscape recordists in mind, 
but can be generally useful when audio files alone do not sufficiently 
describe a recording session, stimulus series, or their metadata. 

> **Status: alpha.** `sound` is in daily use by the author, but API names,
> file formats, and behavior can still change between versions.

## Install

Install from PyPI with Python 3.12 or newer.

```sh
python -m pip install "sound>=0.3.1"
```

Version 0.3.1 adds safeguards against overwriting source files. Raven exports
now require a `.txt` filename and explicit permission (`overwrite=True`) to
replace an existing table. See the
[release notes](https://github.com/gbeckers/sound/blob/main/CHANGELOG.md) before upgrading.

Dependencies are NumPy, PyYAML (for sidecars), and `soundfile` (for formats
read through libsndfile). The library is implemented in Python; its dependencies
include compiled components. See [installation details](https://sound.readthedocs.io/en/stable/installing.html).

## Quick start

### Read across a file boundary by time of day

Suppose your field notes mention a bird call at 19:02:24. Which file holds
it? This example uses the first three files of an evening recording from
the Dante trail in Costa Rica. The recorder split the audio into 2 GB WAVE
files and wrote the same incorrect timestamp into all three.

From the folder containing the files, create a **sidecar** with the correct
start time. List the files in the order they were recorded.

```python
import sound

sound.write_sidecar(
    ["LS_50249.WAV", "LS_50250.WAV", "LS_50251.WAV"],
    "dante.sound.yaml",
    start="2013-09-02T16:47:13-06:00",
    channels=["left", "right"],
)
```

Open the sidecar and read ten seconds starting at the time in your notes.
The recording's UTC offset applies when you omit it from the request.

```python
with sound.open_sound("dante.sound.yaml") as snd:
    samples = snd.read_at("2013-09-02T19:02:24", duration=10)

print(samples.shape)  # (441000, 2)
```

The first file ends at 19:02:28.467. The first 4.47 seconds of the excerpt
come from one file and the remaining 5.53 seconds from the next. You get a
single NumPy array of 441,000 stereo frames at 44.1 kHz. Only the requested
audio is read.

### What is in the sidecar?

Here is the complete `dante.sound.yaml` that `write_sidecar()` creates.

```yaml
sound: 1
segments:
- LS_50249.WAV
- LS_50250.WAV
- LS_50251.WAV
start: '2013-09-02T16:47:13-06:00'
channels:
- left
- right
```

The files follow one another without gaps by default. You can reuse this
description or share it with colleagues alongside the original audio.
Opening a WAVE file directly still gives you that file with its own header 
information.

To inspect the combined recording from a terminal, run

```sh
python -m sound info dante.sound.yaml
```

## Arrange sounds for playback

A sidecar can also describe a sound you want to create. Suppose you have
two short mono calls sampled at 48 kHz, each less than a second long.
Save the following as `stimuli.sound.yaml` beside them.

```yaml
sound: 1
kind: sequence
samplerate: 48000
nframes: 192000
segments:
  - {files: standard.wav, offset: 24000}
  - {files: standard.wav, offset: 72000}
  - {files: deviant.wav, offset: 120000}
```

Each offset counts frames from the beginning of the sequence. The standard
plays at 0.5 and 1.5 seconds and the deviant at 2.5 seconds. The rest of
the four seconds is silence.

Open the sequence like a recording to read any part of it, or write the
whole sequence to a WAVE file.

```python
import sound

with sound.open_sound("stimuli.sound.yaml") as snd:
    snd.write("playback.wav")
```

See [playback sequences](https://sound.readthedocs.io/en/stable/library.html#playback-sequences) for a Python
example that schedules 1,000 presentations of two calls.

## Other recording arrangements

- **Separate channel files.** List simultaneous files together in a segment,
  for example `[left.wav, right.wav]`, to read them as one multichannel sound.
- **Intermittent recordings.** Place segments by timestamp or frame offset.
  In a recording, gaps represent missing audio. Reading across a gap raises
  an error unless you explicitly supply a fill value.

See [recordings of several files](https://sound.readthedocs.io/en/stable/library.html#recordings-of-several-files)
for examples.

## Metadata, calibration and annotations

Sidecars can supply a measured sample rate, a time zone, channel names,
calibration, recording location and equipment details. You can add your
own fields under `usermetadata`.

Pass [`calibrated=True`](https://sound.readthedocs.io/en/stable/library.html#reading-calibrated-samples) to read
floating samples in each selected channel's physical unit. Ordinary reads
leave the scales unapplied. Segments of a recording must have matching
declared calibration unless you supply a common replacement.

[Annotations](https://sound.readthedocs.io/en/stable/library.html#annotations) store labeled points and intervals with
optional frequency bands in separate JSON files. You can inspect both
sidecars and annotations in a text editor and track them in version control.

Editing a sidecar leaves the source audio unchanged. Exports write new WAVE
files with a companion sidecar for information the audio file cannot hold.
The [Python guide](https://sound.readthedocs.io/en/stable/library.html) covers sample representations, block
reads, annotations and reopening exported sounds.

## Supported formats

Uncompressed WAVE files are read directly by `sound`, including RF64 and BW64.
Recorder metadata such as `bext` and `iXML` can also be inspected. Other formats,
such as FLAC, are read through libsndfile via `soundfile`; availability depends
on the installed backend. Audio export writes WAVE files.

## Documentation

- [Installing](https://sound.readthedocs.io/en/stable/installing.html)
- [Reading recordings in Python](https://sound.readthedocs.io/en/stable/library.html)
- [Spectrograms](https://sound.readthedocs.io/en/stable/spectrogram.html)
- [How audio files are read](https://sound.readthedocs.io/en/stable/reading-files.html)
- [Sound sidecar file format](https://sound.readthedocs.io/en/stable/sidecar-format.html)
- [Sound annotation file format](https://sound.readthedocs.io/en/stable/annotation-format.html)
- [Library design](https://sound.readthedocs.io/en/stable/design.html)
- [API reference](https://sound.readthedocs.io/en/stable/api.html)

The documentation can also be built as a website with Sphinx; see the
[development instructions](https://sound.readthedocs.io/en/stable/installing.html#for-development).

## Contributing and feedback

Bug reports, unclear behavior, and requests are welcome in the
[issue tracker](https://github.com/gbeckers/sound/issues). For a file-reading
problem, include the recorder model, file format, error message, and a small
example file if you can share one. See the
[development instructions](https://sound.readthedocs.io/en/stable/installing.html#for-development) to work on the code.

## Use of AI in development

`sound` is developed by Gabriël Beckers with AI assistance, disclosed in commit
messages when used. Code changes are requested by the human maintainer and
committed only after review of the diffs, manual testing, and approval.
[AGENTS.md](https://github.com/gbeckers/sound/blob/main/AGENTS.md) defines the rules for AI assistance. The maintainer
retains responsibility for the code and scientific decisions.

## License

BSD 3-Clause. See [LICENSE](https://github.com/gbeckers/sound/blob/main/LICENSE).
