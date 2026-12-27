# sound

The `sound` library represents acoustic recordings and playback sequences that
are stored across multiple audio files. It maps available data onto a real-world
timeline, reads selected episodes as NumPy arrays, and manages metadata and
annotations.

Read short windows from an overnight field recording, combine a recorder's
separate channel files, or arrange two calls into a thousand-trial auditory
stimulus sequence. A human-readable YAML sidecar describes the timeline
without copying the source audio. Recordings can carry measured sample rates,
timestamps with time zones, calibration descriptions, location information,
and notes in readable text sidecars.  `sound` exports data to WAVE files, and  
can do so without changing source sample values when these have been stored in
uncompressed WAVE files.

The `sound` Python library is complemented by 
[sound explorer](https://soundexplorer.readthedocs.io/en/latest/), which  offers
a graphical user interface for describing and exploring sounds 
spectrographically, and [sound lab](https://soundlab.readthedocs.io/en/latest/), 
a library for a bioacoustic analysis.

:::{note}
**Status: alpha.** `sound` is in daily use by the author, but API names,
file formats, and behavior can still change between versions.
:::


## Quick start

### Read across file boundaries by time of day

Your field notes mention a bird call at 19:02:24. Which file holds it?
The following example uses the first three files of an evening recording from
the Dante trail in Rara Avis, Costa Rica. The recorder split the audio into
multiple WAVE
files, 2 Gb each. The recorder did not register the correct time, but
fortunately
we did note down the time of the start of the recording.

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

The sidecar defines the whole recording and can be used to read a short episode
starting at the time of the bird call in your notes, say 10 seconds:

```python
with sound.open_sound("dante.sound.yaml") as snd:
    samples = snd.read_at("2013-09-02T19:02:24", duration=10)

print(samples.shape)  # (441000, 2)
```

The first file ends at 19:02:28.467. Under the hood, the first 4.47 seconds of
the excerpt come from one file and the remaining 5.53 seconds from the next. You
get a single NumPy array of 441,000 stereo frames without having to worry if the
episode spans different audio files. Only the requested audio is read.

### What is in the sidecar?

Here is the complete `dante.sound.yaml` that `write_sidecar()` created.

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

The original audio files are not changed in any way. Opening an audio file
directly still gives you that file with the information provided in its header.
The sidecar's function is to provide information that would be difficult or
impossible to provide with audio files alone, and to enable supplementing or
overriding audio file header information.

## Arrange sounds for stimulus playback

Since a sidecar provides a timeline on which audio files occur, they can also
describe sounds you want to create. For example, two recordings of short calls,
can each recur multiple times to define a stimulus sequence. Save the following
as `stimuli.sound.yaml` beside them.

```yaml
sound: 1
kind: sequence
samplerate: 48000
nframes: 192000
segments:
  - { files: standard.wav, offset: 24000 }
  - { files: standard.wav, offset: 72000 }
  - { files: deviant.wav, offset: 120000 }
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

See [playback sequences](https://sound.readthedocs.io/en/stable/library.html#playback-sequences)
for a Python
example that schedules 1,000 presentations of two calls.

## Other arrangements to map audio files

- **Separate channel files.** List simultaneous files together in a segment,
  for example `[left.wav, right.wav]`, to read them as one multichannel sound.
- **Intermittent recordings.** Place segments by timestamp or frame offset.
  In a recording, gaps represent missing audio. Reading across a gap raises
  an error unless you explicitly supply a fill value.

See [recordings of several files](https://sound.readthedocs.io/en/stable/library.html#recordings-of-several-files)
for examples.

## Metadata, calibration and exact timing

Sidecars can supply a floating point sample rate for exact timing, a time zone,
channel names, sound level calibration, recording location and equipment
details. You can also add your own fields under `usermetadata`.

## Annotations

[Annotations](https://sound.readthedocs.io/en/stable/library.html#annotations)
store labeled points and intervals with optional frequency bands in separate
JSON files. You can inspect both sidecars and annotations in a text editor and
track them in version control.

Editing a sidecar leaves the source audio unchanged. Exports write new WAVE
files with a companion sidecar for information the audio file cannot hold.
The [Python guide](https://sound.readthedocs.io/en/stable/library.html) covers
sample representations, block reads, annotations and reopening exported sounds.

## Supported formats

`sound` reads uncompressed WAVE files directly, including RF64 and BW64.
Recorder metadata such as `bext` and `iXML` can also be inspected. Other
formats, such as FLAC, are read through libsndfile via `soundfile`; availability 
depends on the installed backend. Audio export writes uncompressed WAVE files.

## Documentation

See [documentation on readthedocs](https://sound.readthedocs.io/en/stable/)

## Contributing and feedback

Bug reports, unclear behavior, and requests are welcome in the
[issue tracker](https://github.com/gbeckers/sound/issues). For a file-reading
problem, include the recorder model, file format, error message, and a small
example file if you can share one. See the
[development instructions](https://sound.readthedocs.io/en/stable/installing.html#for-development)
to work on the code.

## Use of AI in development

`sound` is developed with the assistance of AI, as described in commit messages.
Implementation or improvement of code is requested by the human maintainer and
committed only after review of the diffs, manual testing, and approval.
[AGENTS.md](https://github.com/gbeckers/sound/blob/main/AGENTS.md) defines the
rules for AI assistance. The maintainer retains responsibility for the code and
scientific decisions.

## License

BSD 3-Clause.
See [LICENSE](https://github.com/gbeckers/sound/blob/main/LICENSE).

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
