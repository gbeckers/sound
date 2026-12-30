# sound

The `sound` library represents sound distributed across multiple audio files, as 
is often the case in long recording sessions or experimental stimulus series. It 
maps the available audio data onto a common timeline and channel configuration, 
reads selected time intervals as NumPy arrays, and manages metadata and 
annotations.

Read short windows from an overnight field recording, combine a recorder's 
separate channel files, or arrange two calls into a thousand-trial auditory 
stimulus sequence. A human-readable YAML sidecar file describes the timeline 
without duplicating the source audio. Recordings can include metadata such as 
measured sample rates, timestamps with time zone information, calibration 
descriptions, location information, and notes. The library can export audio data 
to WAVE files while preserving the original sample values.

The `sound` Python library is complemented by 
[`soundexplorer`](https://soundexplorer.readthedocs.io/en/latest/), which offers
a graphical user interface for describing and exploring sounds 
using spectrograms, and [`soundlab`](https://soundlab.readthedocs.io/en/latest/), 
a library for bioacoustic analysis.

:::{note}
**Status: alpha.** `sound` is in daily use by the author, but API names,
file formats, and behavior can still change between versions.
:::


## Quick start

### Read across file boundaries by time of day

Your field notes mention a bird call at 19:02:24. Which WAVE file holds it?
The following example uses the first three files of an evening recording from
the Dante trail in Rara Avis, Costa Rica. The recorder split the audio into
multiple WAVE files, 2 Gb each. The recorder did not register the correct time, 
but fortunately we did note down the time of the start of the recording.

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

## Other arrangements to map audio files

- **Separate channel files.** List simultaneous files together in a segment,
  for example `[left.wav, right.wav]`, to read them as one multichannel sound.
- **Intermittent recordings.** Place segments by timestamp or frame offset.
  In a recording, gaps represent missing audio. Reading across a gap raises
  an error unless you explicitly supply a fill value.

See [recordings of several files](describing-data.md) for examples.

## Metadata, calibration and exact timing

Sidecars can supply a floating point sample rate for exact timing, a time zone,
channel names, sound level calibration, recording location and equipment
details. You can also add your own fields under `usermetadata`.

## Annotations

[Annotations](annotation.md)
store labeled points and intervals with optional frequency bands in separate
JSON files. You can inspect both sidecars and annotations in a text editor and
track them in version control.

Editing a sidecar leaves the source audio unchanged. Exports write new WAVE
files with a companion sidecar for information the audio file cannot hold.
See the [Annotations guide](annotation.md) for more information.

## Supported formats

`sound` reads uncompressed WAVE files directly, including RF64 and BW64.
Recorder metadata such as `bext` and `iXML` can also be inspected. Other
formats, such as FLAC and MP3, are read through libsndfile via `soundfile`; 
availability depends on the installed backend. Audio export writes uncompressed 
WAVE files. The [Supported audio formats page](supported-audioformats.md) 
provides more information.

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

## Other tools working with sound objects 

- [soundexplorer](https://github.com/gbeckers/soundexplorer/blob/main/soundexplorer/docs/index.md) lets you browse a folders of sounds, listen, define or 
  correct metadata and annotate without writing Python.
- [soundlab](https://github.com/gbeckers/soundexplorer/blob/main/soundlab/docs/index.md) measures acoustic events in Python or Jupyter. Its optional 
  desktop tools let you review song and syllable boundaries.
- [notelab](https://github.com/gbeckers/notelab/blob/main/docs/README.md) imports annotated intervals into note sets and runs 
  measurements across a collection of recordings.

```{toctree}
:caption: Using it
:maxdepth: 2

installing
describing-data
opening
reading-waveform
spectrogram
writing
annotation
commandline
```

```{toctree}
:caption: Reference
:maxdepth: 2

api
sidecar-format
annotation-format
supported-audioformats
olympus-ls5
```

```{toctree}
:caption: For developers
:maxdepth: 2

design
```
