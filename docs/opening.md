# Opening data sets

Recordings and playback sequences share the {class}`~sound.Sound` interface.
Each has a sample rate, a number of frames and channels, and an optional
start time.

## Opening

{func}`~sound.open_sound` opens a single audio file, or a sidecar
(`.sound.yaml`) that describes a recording of one or more files:

```python
from sound import open_sound

with open_sound("night.wav") as snd:
    print(snd)
    print(snd.duration)          # seconds
    print(snd.samplerate)        # Hz
    print(snd.nframes, snd.nchannels)
    print(snd.channel_names)
    print(snd.start_datetime)    # None if the recording does not know
```

The channels are named `ch0`, `ch1`, … unless the file names its tracks, as
many field recorders do (in an iXML chunk), or a sidecar names them.

### Choosing a recording description

Opening `night.wav` now reads the audio file alone, even when `night.sound.yaml` 
exists beside it. Pass the YAML path explicitly to use its measured sample rate, 
start time, calibration, or other overrides. This applies to single-file 
recordings too. Check existing analysis scripts that use time or frequency 
coordinates, since the header rate can differ from the measured rate.

For example, suppose `night.wav` has a nominal rate of 48000 Hz and its
sidecar gives a measured rate of 47998.7 Hz.

```python
from sound import open_sound

with open_sound("night.wav") as raw, open_sound("night.sound.yaml") as corrected:
    print(raw.samplerate, corrected.samplerate)  # 48000.0 47998.7
    print(corrected.source_path)                 # night.sound.yaml
    print(corrected.path)                        # night.wav
```

{attr}`~sound.Sound.source_path` records the path passed to `open_sound()`.
An {class}`~sound.AudioFile` also has a `path` identifying the audio itself.
You can keep several YAML descriptions of the same files and choose one by
name. A malformed neighboring sidecar cannot prevent opening the audio.
Both audio and YAML paths still check for interrupted saves.

Only what was opened has a `source_path`. The files that make up a recording
keep their own, and a recording put together in code, such as a
{class}`~sound.SegmentedSound` of files, has none.

A file that is there but is not audio that `sound` can read (a text file, an
empty file, an unknown format) raises {class}`~sound.UnreadableAudioError`,
so a program that goes through a folder can skip such files:

```python
from sound import UnreadableAudioError
from pathlib import Path

folder = Path("recordings")
for path in sorted(folder.iterdir()):
    if not path.is_file():
        continue
    try:
        with open_sound(path) as snd:
            print(path, snd.duration)
    except UnreadableAudioError:
        continue
```

A missing file raises `FileNotFoundError`, as usual.

### Metadata snapshots

`Sound` copies metadata on input and returns an independent snapshot on every
access. The outer mapping is read-only. Nested containers keep their normal
types and can be edited locally:

```python
description = snd.metadata
description["location"]["latitude"] = 52.0
# snd.metadata still has the original latitude
```

Stacks and segmented recordings inherit an independent description from their
first child, unless metadata is explicitly supplied. They do not track later
changes to that child's description.

`Sidecar.metadata` and `Sidecar.usermetadata` behave the same way. To edit a
sidecar, make a replacement and explicitly save it:

```python
from dataclasses import replace
from sound import load_sidecar, save_sidecar

sidecar = load_sidecar("night.sound.yaml")
data = sidecar.to_dict()  # independent editable data, including nested values
data.setdefault("usermetadata", {})["reviewed"] = True
updated = replace(sidecar, usermetadata=data["usermetadata"])
save_sidecar(updated, "night.sound.yaml")
```

Saving an unchanged description leaves the file untouched. Saving changes
rewrites the YAML, discarding comments and custom formatting. Store notes
that should survive edits in [user metadata](sidecar-format.md#user-metadata),
for example `data["usermetadata"]["comment"] = "Light rain"`.

If the existing file is invalid or uses an unsupported format version,
`save_sidecar` raises `ValueError` and leaves it untouched. Use
`dump_sidecar` only when you intend to replace the entire file and discard
its comments.

`AudioFile.embedded_metadata` remains cached. Its `location` and provenance
`sources` mappings are immutable.

Migration: editing nested values retrieved from a recording or sidecar no
longer changes its stored description. Top-level sidecar metadata assignment
now raises `TypeError`; use a replacement as above. Metadata values must
support independent Python deep copying. Failures raise `TypeError` with the
original cause. For custom objects, implementing a correct copy protocol is
the caller's responsibility. Being copyable does not mean a value can be saved
to YAML; arrays and custom objects are not automatically converted to YAML
data. Large metadata values are copied on access, so retain a retrieved snapshot
when using it repeatedly.

### Everything about a recording at a glance

{meth}`~sound.Sound.describe` gives an overview of a recording: its timing,
channels, metadata, and the files it is made of. The first line names its
`source_path` and the kind of object. At the prompt it shows as indented
text:

```python
>>> snd = open_sound("night.wav")
>>> snd.describe()
night.wav: AudioFile
  Recording: one audio file
    duration: 0:00:00.100 (0.100000 s)
    frames: 4,800
    channels: 2
    sample rate: 48,000 Hz
    sample type: float32 (as read)
    start: unknown
  Channels: 2
    0: ch0
    1: ch1
  File
    path: night.wav
    file size: 18.8 kB (19,244 bytes)
    encoding: WAVE/PCM_16
```

Pass `chunks=True` to also list every chunk of a RIFF/WAVE file and what it
contains. In Jupyter the overview shows as sections that open and close;
only Recording is open at first. The result is an {class}`~sound.Info` tree,
so one value can be picked out:

```python
>>> snd.describe().find("Recording", "sample rate").value
'48,000 Hz'
```

These values are text meant for reading. For numbers to compute with, use the
properties shown above, such as `snd.samplerate`.

On the command line, `python -m sound info night.wav` prints the same
overview, chunks included. It also lists any warnings raised while opening the
file, which `describe()` cannot know about.
