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

## Start reading

After [installing](installing.md), open a file and read its first ten seconds,
or less for a shorter recording:

```python
from sound import open_sound

with open_sound("recording.wav") as snd:
    print(snd.duration, snd.samplerate, snd.channel_names)
    count = min(snd.nframes, round(10 * snd.samplerate))
    samples = snd.read_frames(0, count)  # NumPy array: frames × channels
```

A frame contains one sample per channel. An audio path opens that file alone.
Open a `.sound.yaml` path explicitly to use a measured sample rate, calibration,
or a description of several files. Reads do
not require loading or converting the whole recording first.

Opening recordings and editing sidecars leave source audio unchanged. Exports
write new WAVE files with timing and metadata, using companion sidecars for
information that cannot be represented in the audio file. For recordings with
channel scales and units, [calibrated reads](library.md#reading-calibrated-samples)
return physical quantities on request.

## Find your next step

- [Installing](installing.md): Python requirements, dependencies, and setup.
- [Reading recordings in Python](library.md): reading windows and blocks,
  arranging several files, metadata, annotations, and exports.
- [How audio files are read](reading-files.md): native WAVE reading, fallback
  formats, and limitations of MP3 timing.
- [API reference](api.md): classes, functions, arguments, and exceptions.
- [Sound sidecar file format](sidecar-format.md) defines the fields and their interpretation.
- [Sound annotation file format](annotation-format.md) defines points, intervals and source layouts.
- [Library design](design.md) explains numerical conventions and implementation decisions.

`sound` provides recording access for Python programs and notebooks rather
than signal analysis. For graphical browsing and sidecar editing, see
[soundexplorer](https://github.com/gbeckers/soundexplorer), which builds on it.

```{toctree}
:caption: Using it
:maxdepth: 2

installing
library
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
