# Reading recordings in Python

A recording is a {class}`~sound.Sound`: something with a sample rate, a number
of frames and channels, and perhaps a time at which it started. Its samples
are read from disk when you ask for them, as NumPy arrays of shape
`(frames, channels)`.

## Opening

{func}`~sound.open_sound` opens a single audio file, or a sidecar
(`.sound.yaml`) that describes a recording of several files:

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

If a sidecar named after the audio file lies next to it (`night.sound.yaml`
for `night.wav`), what it says is applied: a corrected sample rate, a start
time, channel names.

A file that is there but is not audio that `sound` can read (a text file, an
empty file, an unknown format) raises {class}`~sound.UnreadableAudioError`,
so a program that goes through a folder can skip such files:

```python
from sound import UnreadableAudioError

for path in sorted(folder.iterdir()):
    try:
        snd = open_sound(path)
    except UnreadableAudioError:
        continue
```

A missing file raises `FileNotFoundError`, as usual. A format that needs the
`sndfile` extra (see [Installing](installing.md)) raises `ImportError` when it
is not installed.

## Reading

```python
with open_sound("night.wav") as snd:
    rate = int(snd.samplerate)

    # One minute, starting ten minutes in; all channels.
    minute = snd.read_frames(10 * 60 * rate, 60 * rate)

    # The first channel only: a one-dimensional array.
    left = snd.read_frames(0, rate, channels=0)

    # The whole recording, a million frames at a time.
    for block in snd.iter_blocks(1_000_000):
        ...
```

Samples come as `float32` unless you ask {func}`~sound.open_sound` for another
`dtype`. What was recorded as integers (PCM, which is what most recorders
write) is scaled so that the full scale is -1 to 1. What was recorded as
floating point numbers (32-bit float recorders) is given as it is in the file,
and can therefore be beyond -1 and 1: such files have room above full scale,
and `sound` does not cut it off.

A recording that knows when it started can be read by the clock with
{meth}`~sound.Sound.read_at`, and {meth}`~sound.Sound.frame_at` and
{meth}`~sound.Sound.datetime_at` translate between frames and times.
{meth}`~sound.Sound.read_strided_frames` reads windows at regular distances,
which is what a spectrogram of a long recording needs.

Several threads may read from the same open recording at the same time, for
example a player and a program that computes something. Uncompressed WAVE
files are opened anew for each read, and other formats are read one thread at
a time.

## Recordings of several files

A recording that consists of several files, one after the other or with
channels in separate files, is opened through its sidecar and then behaves as
one {class}`~sound.Sound`:

```python
with open_sound("night.sound.yaml") as snd:
    print(snd.coverage)    # the stretches in which something was recorded
```

To make such a sidecar for the files of a recorder, give the folder that holds
them to {func}`~sound.arrange_files`. It looks in the folders inside it too,
puts the files in the order of their names, and makes channels of the files
in one folder that were recorded at the same time:

```python
from sound import arrange_files, write_sidecar

segments = arrange_files(["card/"])    # folders, files, or both
print(segments)                        # look at what it made of them
write_sidecar(segments)                # card/….sound.yaml
```

Files are taken to be recorded at the same time when they are in the same
folder and say that they start at the same moment with the same length. Files
that do not say when they start are kept apart. In the explorer, **New
recording from selection** in the menu of the right mouse button does the
same for the files and folders that are selected, and shows the result in the
Sidecar tab before anything is saved.

## Annotations

Stretches of a recording that were marked in the browser, or that you mark
from Python, are kept in a file beside it; see
[Annotations](browser.md#annotations) for what is in it.

```python
from sound import (
    Annotation, annotation_table, annotations_path,
    open_sound, read_annotations, write_annotations,
)

path = annotations_path("night.wav")          # night.annot.json
with open_sound("night.wav") as snd:
    for row in annotation_table(path, snd):   # in seconds, hertz, time of day
        print(row["label"], row["start_s"], row["low_hz"], row["start_datetime"])

    found = read_annotations(path)
    found.append(Annotation.of(snd, 12.5, 13.1, 3000, 6000, seconds=True, label="call"))
    write_annotations(path, found)
```

Annotations can be parts of others, such as the syllables of a song: give
them an `id`, a `level` and the `id` of their `parent`, and say how their
edges were placed. Finding edges in the sound is done by `soundlab`, which
builds on this library: {func}`~soundlab.snap` finds where a sound starts and
stops in a rough box, from the power in the box's band and channel, and
{func}`~soundlab.split` finds each element of a run, such as a trill:

```python
import dataclasses
from sound import find_parent, new_annotation_id
from soundlab import SnapSettings, snapped, split_into

with open_sound("night.wav") as snd:
    found = read_annotations(path)
    rough = Annotation.of(snd, 12.45, 12.70, 3000, 6000, seconds=True,
                          channel=1, level="syllable", label="A")
    song = find_parent(rough, found, "song")
    syllable = snapped(snd, rough)              # None: nothing in the box
    if syllable is not None:
        found.append(dataclasses.replace(
            syllable, id=new_annotation_id(a.id for a in found),
            parent=song.id if song else ""))
    trill = split_into(snd, rough, SnapSettings(min_gap=0.004))
    # Elements whose gaps are filled with echo: split where the level dips
    # 6 dB below the elements on both sides.
    echoed = split_into(snd, rough, SnapSettings(dip_db=6))
```

The file also keeps the settings with which edges are found in that
recording, chosen for its noise and background. Each annotation whose edges
were found in the sound keeps all that found them: the settings, all of
them, by name (`snap`, which this library keeps as it is; `soundlab` knows
what they mean); the level of the background they were found against
(`floor_db`, and `floor_from`: `margins` or the `id` of the noise it was
measured in); and the rough box they were found in (`rough`). So
{func}`~soundlab.find_again` finds them again, whatever has changed in the
annotations since, and whatever the defaults are now:

```python
from soundlab import find_again

with open_sound("night.wav") as snd:
    for a in read_annotations(path):
        if a.edges in ("snap", "split"):
            again = find_again(snd, a)
            assert (again.start, again.stop) == (a.start, a.stop)
```

The settings of the recording are kept in the file too:

```python
from sound import read_annotation_file

kept = read_annotation_file(path)
settings = kept.snap or SnapSettings()     # None: the defaults
write_annotations(path, kept, snap=dataclasses.replace(settings, threshold_db=9))
```

Each person annotating a recording can keep a file of their own,
`annotations_path("night.wav", "hanna")` (`night.hanna.annot.json`), and a
selection table of Raven, or of a tool that writes its format, is read with
{func}`~sound.read_raven_selections`.

The file holds frames and fractions of the sample rate;
{func}`~sound.annotation_table` converts them with the sample rate and start
time that the recording has now, so a rate corrected in the sidecar is taken
into account. `pandas.DataFrame(annotation_table(path, snd))` makes a table
of it.

Times written by programs that know nothing of sidecars, such as Praat
TextGrids, count seconds at the rate that the file states. When a sidecar
corrects the sample rate, convert such times to frames with
{func}`~sound.file_samplerate`, not with `snd.samplerate`, or they drift
further from the right frames the later they are in the recording:

```python
from sound import file_samplerate

with open_sound("night.wav") as snd:
    frame = round(t * file_samplerate(snd))   # t: seconds from a TextGrid
```

{func}`~sound.write_raven_selections` writes the annotations as a selection
table for Raven, in seconds and hertz:

```python
from sound import raven_selections_path, write_raven_selections

with open_sound("night.wav") as snd:
    write_raven_selections(raven_selections_path("night.wav"), path, snd)
```

## Writing

{meth}`~sound.Sound.write` writes a stretch of a recording, or all of it, to a
new WAVE file. The files that are read are never changed.

```python
with open_sound("night.sound.yaml") as snd:
    rate = snd.samplerate

    # Ten seconds, starting an hour in.
    snd.write("call.wav", round(3600 * rate), round(3610 * rate))

    # The first channel of a recording of many files, as one file.
    snd.write("night_left.wav", channels=[0])
```

- The samples are copied in the encoding of the files that are read (16-, 24-
  or 32-bit integers, or floating point); nothing is converted. Files of
  32-bit integers or 64-bit floats are the exception: open them with
  `dtype="float64"` or `dtype="native"` to copy them exactly, because the
  default `float32` cannot hold all of their bits.
- A file larger than 4 GB is written as RF64, which is what WAVE files of
  that size are.
- The new file says when it starts and carries the names of the channels and
  the description, recordist, notes, copyright and location of the recording.
  What a WAVE file cannot say, such as a time zone, a measured sample rate,
  the scale and unit of a channel, or the microphones, is written to a
  sidecar next to it (`call.sound.yaml`), so that {func}`~sound.open_sound`
  gives it back as it was. Without anything of the kind no sidecar is
  written.
- An existing file is replaced only with `overwrite=True`, and a file that
  the recording itself reads never.
- A stretch in which nothing was recorded (a gap between files) is written
  only if you say what to write there, with `fill=0`.

The format of sidecars is described in
[the design document](design-proposal.md); {func}`~sound.load_sidecar` and
{func}`~sound.write_sidecar` read and write them from Python.

All classes and functions are listed in the [reference](api.md).
