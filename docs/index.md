# sound

`sound` represents recordings and playback sequences as digital audio.
It reads NumPy arrays on demand, manages metadata and annotations, and
exports any stretch of a sound to a WAVE file.

Read short windows from an overnight field recording, combine a recorder's
separate channel files, or arrange two calls into a thousand-trial auditory
stimulus sequence. A human-readable YAML sidecar can describe the timeline
without copying the source audio. Recordings can carry measured sample rates,
timestamps with time zones, channel calibration descriptions, location
information, and notes in readable text sidecars.

:::{note}
**Status: alpha.** `sound` is in daily use by the author, but API names,
file formats, and behavior can still change between versions.
:::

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
Opening a WAVE file directly still gives you that file with its own header.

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

See [playback sequences](library.md#playback-sequences) for a Python
example that schedules 1,000 presentations of two calls.

## Other recording arrangements

- **Separate channel files.** List simultaneous files together in a segment,
  for example `[left.wav, right.wav]`, to read them as one multichannel sound.
- **Intermittent recordings.** Place segments by timestamp or frame offset.
  In a recording, gaps represent missing audio. Reading across a gap raises
  an error unless you explicitly supply a fill value.

See [recordings of several files](library.md#recordings-of-several-files)
for examples.

## Metadata, calibration and annotations

Sidecars can supply a measured sample rate, a time zone, channel names,
calibration, recording location and equipment details. You can add your
own fields under `usermetadata`.

Pass [`calibrated=True`](library.md#reading-calibrated-samples) to read
floating samples in each selected channel's physical unit. Ordinary reads
leave the scales unapplied. Segments of a recording must have matching
declared calibration unless you supply a common replacement.

[Annotations](library.md#annotations) store labeled points and intervals with
optional frequency bands in separate JSON files. You can inspect both
sidecars and annotations in a text editor and track them in version control.

Editing a sidecar leaves the source audio unchanged. Exports write new WAVE
files with a companion sidecar for information the audio file cannot hold.
The [Python guide](library.md) covers sample representations, block
reads, annotations and reopening exported sounds.

## Supported formats

Uncompressed WAVE files are read directly by `sound`, including RF64 and BW64.
Recorder metadata such as `bext` and `iXML` can also be inspected. Other formats,
such as FLAC, are read through libsndfile via `soundfile`; availability depends
on the installed backend. Audio export writes WAVE files.


## Work with the same recordings in other tools

- [Sound Explorer](https://github.com/gbeckers/soundexplorer/blob/main/soundexplorer/docs/index.md) lets you browse a folder, listen,
  correct metadata and mark calls without writing Python.
- [Soundlab](https://github.com/gbeckers/soundexplorer/blob/main/soundlab/docs/index.md) measures acoustic events in Python or Jupyter.
  Its optional desktop tools let you review song and syllable boundaries.
- [Notelab](https://github.com/gbeckers/notelab/blob/main/docs/README.md) imports annotated intervals into note sets
  and runs measurements across a collection of recordings.

These tools use the same [recording descriptions](sidecar-format.md).
See [checking annotation sources](library.md#checking-the-source-of-annotations)
before transferring annotations between files and sidecars.

## Find your next step

- [Installing](installing.md): Python requirements, dependencies, and setup.
- [Reading recordings in Python](library.md): reading windows and blocks,
  arranging several files, metadata, annotations, and exports.
- [Spectrograms](spectrogram.md) covers the time grid, windowing, scaling
  and blockwise computation.
- [How audio files are read](reading-files.md): native WAVE reading, fallback
  formats, and limitations of MP3 timing.
- [API reference](api.md): classes, functions, arguments, and exceptions.
- [Sound sidecar file format](sidecar-format.md) defines the fields and their interpretation.
- [Sound annotation file format](annotation-format.md) defines points, intervals and source layouts.
- [Library design](design.md) explains numerical conventions and implementation decisions.

```{toctree}
:caption: Using it
:maxdepth: 2

installing
library
spectrogram
```

```{toctree}
:caption: Reference
:maxdepth: 2

api
sidecar-format
annotation-format
reading-files
```

```{toctree}
:caption: For developers
:maxdepth: 2

design
```
