# Reading recordings in Python

Recordings and playback sequences share the {class}`~sound.Sound` interface.
Each has a sample rate, a number of frames and channels, and an optional
start time. Request samples as NumPy arrays of shape
`(frames, channels)`.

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

**Migration from automatic discovery.** Opening `night.wav` now reads the
audio file alone, even if `night.sound.yaml` exists beside it. Pass the YAML
path explicitly to use its measured sample rate, start time, calibration,
or other overrides. This applies to single-file recordings too. Check existing
analysis scripts that use time or frequency coordinates, since the header
rate can differ from the measured rate.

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

## Sound from a NumPy array

Use {class}`~sound.ArraySound` for generated stimuli, processed samples or
test signals. For example, generate one second of a 1 kHz tone at half
full-scale amplitude.

```python
import numpy as np
from sound import ArraySound

fs = 48_000
t = np.arange(fs) / fs
tone = ArraySound(0.5 * np.sin(2 * np.pi * 1_000 * t), samplerate=fs)
block = tone.read_frames(0, 480)              # shape (480, 1)
mono = tone.read_frames(0, 480, channels=0)  # shape (480,)
```

Pass a one-dimensional array for mono or a two-dimensional array with one
row per frame and one column per channel. The sound owns a copy, so you can
reuse the input array. Editing a read also leaves the sound unchanged.

The array's dtype determines how samples are interpreted. Floating amplitudes
retain their original precision and level. Integer samples are full-width
PCM codes by default. For right-aligned 24-bit codes in an `int32` array,
pass `sample_format=SampleFormat("pcm", 24)` after importing `SampleFormat`
from `sound`. Codes outside the signed 24-bit range raise an error.

Use `coverage` and `fill` to describe gaps. Masked arrays are rejected because
a per-sample mask need not describe the same gaps in every channel.

## Reading

```python
with open_sound("night.wav") as snd:
    rate = snd.samplerate

    # One minute, starting ten minutes in; all channels.
    minute = snd.read_frames(round(10 * 60 * rate), round(60 * rate))

    # The first channel only: a one-dimensional array.
    left = snd.read_frames(0, round(rate), channels=0)

    # The whole recording, a million frames at a time.
    for block in snd.iter_blocks(1_000_000):
        ...
```

This example assumes the recording has at least eleven minutes. Convert each
time to an integer frame position explicitly; do not truncate the sample rate,
which may be a measured non-integer rate.

Samples use `dtype="auto"` by default. PCM8/16/24 and float32 sources
return `float32`; PCM32 and float64 sources return `float64`. This preserves
source numerical precision without widening common field recordings needlessly.
The dtype is fixed when opened and available as `snd.dtype`.

Signed PCM codes are divided by `2**(bits - 1)`; unsigned PCM8 first subtracts
128. Full scale is therefore `[-1, 1)`, with asymmetric integer endpoints.
This fixed scaling never depends on the recording's peak or contents. Floating
samples retain their numerical values, including values beyond full scale,
NaN and infinity. Other codecs decode to float64 by default; their decoded
output is not a recovery of original samples from before lossy encoding.

Pass `dtype="float64"` for uniform double precision, or `dtype="float32"` to
explicitly allow precision reduction, including rounding, underflow and
overflow. Pass `dtype="native"` for decoded codes: PCM24 uses right-aligned
int32, PCM8 retains its signedness, and IEEE floats retain their values. Native
codes are unavailable for codecs other than PCM and IEEE float.
`snd.source_format` describes an audio file's decoded source and
`snd.sample_format` describes its returned arrays.

Floating children of a composite promote to a common dtype, even for a read
that touches only a lower-precision child. Integer children must use identical
code conventions.

### Reading calibrated samples

Ordinary reads leave channel scales unapplied. To obtain signed physical
values, pass `calibrated=True` to `read_frames`, `read_at`,
`read_strided_frames`, or `iter_blocks`. Each selected channel must have a
finite, nonzero scale and a nonblank unit. A negative scale reverses polarity.
For example, with a scale of 2.5 and unit `Pa`, an amplitude of −0.5 gives
−1.25 Pa. This is instantaneous pressure. Computing a sound pressure level
in decibels requires further analysis.

For a recording whose first channel is a calibrated microphone, read up to
one second of pressure samples as follows.

```python
from sound import open_sound

with open_sound("mic.sound.yaml") as snd:
    mic = snd.channels[0]
    if mic.is_calibrated and mic.unit == "Pa":
        count = min(snd.nframes, round(snd.samplerate))
        pressure = snd.read_frames(0, count, channels=0, calibrated=True)
```

`snd.is_calibrated` checks the metadata of all channels. You can still read
just the microphone in physical units if another channel lacks calibration.
Each column uses its own unit, even when the units differ. The NumPy array
itself carries no unit labels. Consult `snd.channels` in selection order.

Calibrated reads require floating amplitudes. Open PCM files with the default
`dtype="auto"` or a floating dtype. Native integer codes raise `ValueError`
even when calibration metadata is complete. Native floating samples work.
Scales must remain finite and nonzero when converted to `snd.dtype`.
Multiplication uses that dtype and follows NumPy rounding and overflow
behavior without clipping. Choose `dtype="float64"` for double precision.

Calibration applies once using the outer recording's channel descriptions.
Gap fills are specified in ordinary sample values and scaled along with the
recorded samples. Coverage is unchanged. For example, a fill of 0.1 and a
scale of 2.5 Pa give a gap value of 0.25 Pa. `write()` continues to export
ordinary samples and preserve their calibration descriptions.

### Reading by time and in windows

A recording that knows when it started can be read by the clock with
{meth}`~sound.Sound.read_at`, and {meth}`~sound.Sound.frame_at` and
{meth}`~sound.Sound.datetime_at` translate between frames and times:

```python
with open_sound("night.sound.yaml") as snd:
    dawn = snd.read_at("2025-05-03T05:41:00", 30)  # 30 seconds from 05:41
    # With `timezone: Europe/Amsterdam` in the sidecar, this is the same moment:
    frame = snd.frame_at("2025-05-03T03:41:00Z")
```

A time can be a `datetime`, a `pandas.Timestamp`, ISO 8601 text or a
`numpy.datetime64`, and the same goes for the start times you give a
recording or a sidecar. A full timestamp without an offset, such as
`"2025-05-03T05:41:00"` above, is
on the clock of the recording: in the time zone of its `start_datetime`. A
date alone, without a time of day, is refused.

Take care when converting timezone-aware timestamps to timezone-naive NumPy
values. If the values represent UTC but lose their zone, `read_at` interprets
them on the recording's clock and can shift the requested interval by the UTC
offset. Pass timezone-aware `Timestamp` objects or timestamps with an explicit
offset to preserve their meaning.

Between frames and times, `sound` counts elapsed time, so a change of the
clocks for daylight saving time during a recording does not move its frames.
The time zone only decides how a time is written: with `timezone:
Europe/Amsterdam`, the frame an hour after 02:30 CEST on the night the clocks go
back is 02:30 CET. Times that a recorder embeds in its files are read the same
way, as on a clock that follows the zone's changes. Many recorders do not change
their clock for daylight saving time. For a recording made with one of those,
give the sidecar the offset that the recorder's clock keeps instead of a zone
name, for example `timezone: "+01:00"` for a clock set to Central European
winter time all year. An offset is written as in ISO 8601, east of Greenwich
positive, and is best quoted in YAML.

{meth}`~sound.Sound.read_strided_frames` reads sample windows at regular
distances. For a [spectrogram](spectrogram.md) on a fixed grid, use
{class}`~sound.Spectrogram`. Its `iter_blocks` method limits the number of
spectra in memory at once.

Several threads may read from the same open recording at the same time, for
example a player and a program that computes something. Uncompressed WAVE
files are opened anew for each read, and other formats are read one thread at
a time. A recording may consist of thousands of files of any format: at most
64 libsndfile readers normally keep their files open, the ones used most
recently. The limit can be exceeded temporarily when all candidates are busy.

Large reads of uncompressed WAVE files that need decoding, such as 16- and
24-bit files read as float, can be decoded by several threads at once.
Reported measurements found about a 2.5-fold speedup for a ten-minute
24-bit stereo read on a fast disk. This is a reported measurement, not a
guarantee for other recordings or systems. The values read are the same either
way. If you already read in several processes or threads of your
own, you may want each to use one CPU:

```python
import sound
sound.set_read_threads(1)        # read serially
sound.set_read_threads()         # back to the default
```

or set the environment variable `SOUND_READ_THREADS=1` before starting
Python, which also reaches worker processes.

How fast a recording reads depends on where it is stored (an internal SSD, a
USB disk, a network drive) and on its encoding. To find out for your own
recording:

```console
python -m sound benchmark night.sound.yaml --seconds 10 60 600
```

This times reads of those lengths, serially and with the threads in use (or
the numbers given with `--threads`), and prints the median, the range and the
rate in megabytes per second. Every read is of a part of the recording that
the run has not read before. Where supported, it asks the operating system
to discard locally cached file pages before each read. This is advisory and
does not guarantee a cold cache; a network server's cache is unaffected. With `--warm`
each part is read once before it is timed, which shows how fast reading is
when the data is already in memory. The command reads only: it writes nothing
and changes no settings.

## Slicing and keeping an excerpt

Use {meth}`~sound.Sound.slice_frames` to work with part of a recording as a
sound in its own right. The arguments are the first frame and the **exclusive
stop**. By comparison, the second argument of `read_frames` is a count.
Both bounds must lie within the sound. Omitting the stop selects through the
end, and equal bounds give an empty view.

```python
from sound import open_sound

with open_sound("night.wav") as recording:
    song = recording.slice_frames(48_000, 144_000)
    call = song.slice_frames(12_000, 24_000)
    assert call.source is recording
    assert call.start_frame == 60_000
    assert call.nframes == 12_000
    memory = call.materialize()

# The copy is independent of the closed recording.
first = memory.read_frames(0, 100)
```

Creating a {class}`~sound.SoundSlice` reads no samples. Keep the original
sound open while using the slice. Closing a slice leaves its source open.
Local frame `i` maps to `call.start_frame + i` on the original timeline,
including when that timeline combines several files. Time conversions use
the original clock so that nesting slices does not accumulate rounding
errors. A spectrogram of the slice starts its own grid at local frame zero.

{meth}`~sound.Sound.materialize` returns an independent {class}`~sound.ArraySound`.
It reads covered audio in blocks and allocates space for **all** selected
frames. Slice first if the recording is large. Both the slice and the copy
preserve the sample format, effective rate, channel calibration, metadata
and adjusted start time. Samples are copied without calibration. Gaps stay
missing even with a numeric fill, and copying succeeds with `fill=None`.
Silence scheduled in a playback sequence remains known audio.

Neither object has a `source_path`. Bind annotations to the original recording
using original frame positions. If you need that mapping later, save the
source identity, frame offset and {func}`~sound.file_samplerate` before
materializing. The copy retains only the effective rate and its own time
anchor, which has microsecond precision.

## Playback sequences

Suppose an experiment presents 900 standards and 100 deviants at one-second
intervals. The following example repeats a fixed ten-trial block. In a real
experiment take the order and onset frames from the experimental design.
Both calls must be mono, sampled at 48 kHz and at most one second long.

```python
from sound import Segment, open_sound, write_sidecar

order = (["standard.wav"] * 9 + ["deviant.wav"]) * 100
trials = [
    Segment((name,), offset=i * 48000)
    for i, name in enumerate(order)
]
path = write_sidecar(
    trials, "oddball.sound.yaml", kind="sequence",
    nframes=48000 * len(trials), channels=["speaker"],
)
with open_sound(path) as sequence:
    if sequence.samplerate != 48000:
        raise ValueError("This schedule requires 48 kHz sources")
    first_block = sequence.read_frames(0, 10 * 48000)
    sequence.write("oddball-playback.wav")
```

Use a separate output stem so that the exported WAVE's companion sidecar
cannot replace the sequence description. You can open the YAML directly
in Sound Explorer to see and hear the
schedule before exporting. The browser plays the full silent intervals.
Timing here describes digital samples. Actual presentation timing and
sound pressure must be checked on the playback equipment.

For an in-memory arrangement use `SegmentedSound(children, offsets,
kind="sequence", nframes=...)`. The children can include repeated references
to the same Sound. Unoccupied frames are silent automatically. For a
standalone silent sound use `Silence(samplerate=48000, nframes=24000)`.

See the [sidecar specification](sidecar-format.md#recordings-and-playback-sequences)
for frame placement, source metadata and calibration.

## Recordings of several files

A recording that consists of several files, one after the other or with
channels in separate files, is opened through its sidecar and then behaves as
one {class}`~sound.Sound`:

```python
with open_sound("night.sound.yaml") as snd:
    print(snd.coverage)    # recorded ranges shared by every channel
```

When combining recordings in Python, channel stacks require equal frame counts
and identical recorded coverage. File boundaries may differ, but channels with
different missing intervals cannot be stacked. The library never trims or pads
channel files to make them fit. Equal lengths are a requirement, not proof of
synchronization: the caller or sidecar states that the channels are aligned.
Successive parts may have different lengths.

### Calibration across segments

By default, `SegmentedSound` inherits its first child's channel descriptions.
For each channel position, every child's scale and unit must match exactly.
A missing scale is not treated as 1, and calibrated and uncalibrated segments
cannot be mixed implicitly. Matching partial descriptions remain partial.
Unit strings are literal: neither `"Pa"` versus `"mPa"` nor `"Pa"` versus
`"pascal"` is accepted as equivalent. Scale comparisons use no tolerance.
Different channel names are accepted; the first child's names are retained.
The caller is responsible for ensuring that channel positions correspond.

If one replacement description applies throughout, supply it explicitly:

```python
from sound import Channel, SegmentedSound

combined = SegmentedSound(parts, channels=[Channel("left", 0.1, "Pa")])
uncalibrated = SegmentedSound(parts, channels=["left"])
```

This is an assertion about the output description. Neither example changes
sample values or the children's descriptions. Names alone explicitly remove
the output calibration. If different segments really need different factors,
keep them separate or explicitly transform their samples before assigning
a common calibration. Normal shape, sample rate and representation checks
still apply even with replacement descriptions.

The rule also applies to `from_datetimes()` and nested recordings. Different
simultaneous channels in a stack may have different calibrations; when stacks
are segmented, each corresponding output channel must agree. Top-level
sidecar `channels` are explicit replacements with the same semantics.

Migration: a construction that previously inherited the first segment's
calibration silently may now raise `ValueError`. Inspect the reported child,
channel and descriptions, then reconcile them or supply a replacement only
when it is justified for the whole recording. These checks do not verify
the physical calibration or channel identity.

### Gap policy when nesting recordings

`coverage` always excludes unrecorded intervals, even when a read fills them.
The object being read controls filling for all gaps, including nested ones:

```python
from sound import ChannelStackSound, SegmentedSound

left = SegmentedSound(left_files, offsets=offsets, fill=0)
right = SegmentedSound(right_files, offsets=offsets, fill=0)

strict = ChannelStackSound([left, right])          # gap reads raise
filled = ChannelStackSound([left, right], fill=0)  # all gaps return zero
```

A parent's default is strict, even when a child has a fill value. Children keep
their own policy when read directly. `fill=float("nan")` is also available for
floating representations. Integer fills must be integral and in the output
range. Recorded zeros, NaN and infinity remain recorded samples; their values
are never used to infer missing data.

`read_at`, strided windows and block iteration follow the same root policy.
Non-overlapping windows can skip gaps between windows without reading them.
Empty channel selections and zero-frame reads do not need a fill value.

A stack of segmented channels and a sequence of channel stacks give the same
samples and coverage when frame placements and the root fill policy match.
For sidecars, the top-level `fill` is the root policy, including for a recording
that contains only one segment.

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
that do not say when they start are kept apart.

## Annotations

An annotation marks a point or an interval on the timeline of a sound.
For instance, you might label a call and mark a particular event within it.
Both can refer to the same channel and the same individual.

```python
from sound import Annotation, AnnotationFile, annotations_path, open_sound

with open_sound("night.wav") as snd:
    call = Annotation.of(
        snd, 12.5, 13.1, 3000, 6000, seconds=True, channel=0,
        label="call", usermetadata={"individual": "bird_03"},
    )
    peak = Annotation.of(
        snd, 12.62, seconds=True, channel=0, label="peak", parent=call.id,
    )

    document = AnnotationFile.from_sound(snd, [call, peak])

path = annotations_path("night.wav", "example")
document.write(path)  # creates or replaces night.wav.example.annot.json
```

Frames count from zero. An interval includes its start and excludes its stop.
A point has `stop=None` and `is_point=True`. A point has no implied duration.
`Annotation.of` widens intervals to whole frames and rounds points to the
nearest frame, with ties to even. For exact integer positions use
`Annotation(48000)` or `Annotation(48000, 60000)` directly.

Each annotation gets an ID when created. To retain IDs, metadata and
application settings during an edit, read and write the complete document.

```python
from sound import annotation_table, read_annotation_file

document = read_annotation_file(path)
edited = document.replace(call.id, label="contact call")
edited.write(path)
```

Saving an annotation document replaces the previous version at that path.
Use {func}`~sound.annotations_path` to choose a dedicated filename. The
writer rejects known audio and YAML extensions. A bound document also
protects the paths of its source and all the files in its layout.

Annotation and Raven writers prepare a unique temporary file in the
destination directory before publishing the result. A hidden lock file
remains beside each document or table. If another writer holds the lock,
the save raises {class}`~sound.SaveInProgressError`. This coordinates
simultaneous writes, but cannot detect edits made since you opened a
document. Use separate variants for independent annotators.

The original document is unchanged in memory. Use `dataclasses.replace`
to change the collection itself, for example to append a new annotation
with `replace(document, annotations=(*document.annotations, new))`.
{func}`~sound.read_annotations` returns just the list for analysis and
omits document-level information, including the source association.

A `parent` must reference another annotation in the document. Cycles are
invalid. Levels such as `song` and `syllable` are free text. The library
imposes no ordering of levels or containment rule. The application or researcher
chooses which annotations belong together.

Both annotations and documents have `usermetadata` for your own properties
and `extensions` for application data. For example, an application could store
`extensions={"mytool": {"method": "manual", "version": 1}}`. Use JSON objects
with string keys, lists, strings, finite numbers, booleans and null values.
The library copies these mappings on input and returns independent snapshots.
See the [annotation specification](annotation-format.md) for the JSON representation.

### Checking the source of annotations

{func}`~sound.annotations_path` appends `.annot.json` to the complete filename.
A WAVE file and a sidecar therefore have distinct defaults, `night.wav.annot.json`
and `night.sound.yaml.annot.json`. For independent annotations, use a variant
such as `annotations_path("night.wav", "joan")` for `night.wav.joan.annot.json`.

A document created with `AnnotationFile.from_sound` remembers the sound's
source and the arrangement of its files. You can reopen it without the audio
present. When the audio is available, check the arrangement before using it.

```python
with open_sound("night.sound.yaml") as snd:
    document = read_annotation_file(path, sound=snd)
    print(document.compare_source(snd).status)
    rows = annotation_table(document, snd)
```

For example, a sidecar that corrects the date of the same WAVE file can
use the original annotations. If the sidecar inserts a gap or reorders
channels by swapping files, the check raises `ValueError`. To inspect a
discrepancy, read the document without `sound=` and examine
`document.compare_source(snd)`. Its `detail` describes the first difference.

| Status | Source path | Frame and channel layout |
| --- | --- | --- |
| `match` | Same | Same |
| `compatible` | Different | Same |
| `changed` | Same | Different |
| `different` | Different | Different |
| `unbound` | Unknown | Unknown |

`document.validate(snd)` accepts matching and compatible layouts. For an
unbound document it checks only frame and channel bounds. A point may mark
the final boundary at `snd.nframes`. Annotations may span recording gaps.
Table conversion and Raven export run these checks for a document or its
path. Passing a list discards the information needed for source comparison.

To associate an unbound document with a sound, first check that
its coordinates refer to that sound. Then use
`bound = document.bind(snd)` and write the returned copy. Binding also
allows deliberate reassociation after a rename. It checks bounds and
preserves the coordinates exactly. It cannot repair displaced annotations.

To reopen the original sound, use `open_sound(document.source.path)` when
`document.source` is present. Paths are stored relative to the annotation
file and recalculated on Save As. Move the entire directory tree together.
Binding requires a source that can be reopened from a path. Save a composition
as a sidecar and open it before binding. A WAVE file opened at a nondefault
data chunk cannot be bound.

Layout comparison does not checksum audio. Replacing the contents of a file
without changing its path or dimensions can go undetected.

### Tables and interchange

Read Raven selection tables with {func}`~sound.read_raven_selections`.
Additional columns are stored as text in
`annotation.extensions["raven"]["columns"]` and written back on export.
Raven interchange omits annotation IDs, relationships, user metadata and
other extensions.
The exporter rejects points. Validate the document first, then pass
`[a for a in document if not a.is_point]` to export only the intervals.

The file holds frames and fractions of the sample rate;
{func}`~sound.annotation_table` converts them with the sample rate and start
time of the open recording. Open the YAML path to use a corrected rate.
`pandas.DataFrame(annotation_table(path, snd))` makes a table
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
from sound import raven_selections_path, read_annotation_file, write_raven_selections

with open_sound("night.wav") as snd:
    document = read_annotation_file(path, sound=snd)
    intervals = [a for a in document if not a.is_point]
    target = raven_selections_path("night.wav")
    write_raven_selections(target, intervals, snd)
```

The destination must end in `.txt` (any case). An existing table raises
`FileExistsError` by default. Pass `overwrite=True` to replace it deliberately.
The exporter protects the recording's audio files and sidecars even with
this option. When you supply the path to an annotation document directly,
that path is protected too.

## Writing

{meth}`~sound.Sound.write` writes a stretch of a recording, or all of it, to a
new WAVE file. The files that are read are never changed.

```python
with open_sound("night.sound.yaml") as snd:
    rate = snd.samplerate

    # Ten seconds, starting an hour in.
    result = snd.write("call.wav", round(3600 * rate), round(3610 * rate))

    # The first channel of a recording of many files, as one file.
    snd.write("night_left.wav", channels=[0])

with open_sound(result.source_path) as excerpt:
    print(excerpt.samplerate, excerpt.channels)
```

**Migration from a single output path.** `write()` now returns a frozen
{class}`~sound.WriteResult`. Use `result.audio_path` wherever a WAVE path
is required. `result.sidecar_path` is the YAML path or `None`.
`result.source_path` selects the sidecar if written, otherwise the WAVE file.
Use it to reopen the recording with all saved overrides. Passing `sidecar=False`
omits any information that only the sidecar could store.

- By default samples are copied exactly in a shared source encoding, or
  written as floating values when no shared encoding can represent them.
  The automatic read dtype preserves PCM32 and float64 source precision too.
- Give `encoding="PCM_16"` (or `PCM_U8`, `PCM_24`, `PCM_32`, `FLOAT`, `DOUBLE`)
  to explicitly convert. PCM conversion rounds to nearest, ties to even, using
  the same power-of-two scale as reading. No dither is added. Out-of-range
  rounded codes raise; `clip=True` explicitly permits saturation. NaN and
  infinity always raise for integer PCM, even with clipping enabled.
- Output beyond the ordinary RIFF size limit is written as RF64 rather than
  BW64.
- The new file says when it starts and carries the names of the channels and
  the description, recordist, notes, copyright and location of the recording.
  What a WAVE file cannot say, such as a time zone, a measured sample rate,
  the scale and unit of a channel, or the microphones, is written to a
  sidecar next to it (`call.sound.yaml`). By default the writer creates a
  sidecar only when needed.
- An existing file is replaced only with `overwrite=True`, and a file that
  the recording itself reads never.
- Gaps at any nesting depth are written using the root Sound's fill, or an
  explicit write fill such as `fill=0` that overrides it. Child fill settings
  are not inherited. Without either, writing across gaps raises. The source
  coverage remains unchanged. Exporting fills creates stored WAVE samples;
  reopening that output reports full coverage and does not retain a gap mask.

See the [Sound sidecar file format](sidecar-format.md) for all fields and
examples. Use {func}`~sound.load_sidecar` and {func}`~sound.write_sidecar` to
read and write descriptions from Python.

All classes and functions are listed in the [reference](api.md).

## Recovering an interrupted save

Audio and its associated sidecar are prepared and validated before replacing
existing outputs. Failures before commit trigger restoration of the previous
files. If restoration fails, the exception identifies retained recovery files.
After commit the new pair is retained, even if cleanup reports an error.

If a process is killed during saving, `open_sound` and sidecar loading refuse
the unfinished transaction rather than applying a potentially mismatched
sidecar. Once the writer has stopped:

```python
from sound import recover_save, open_sound

recover_save("export.wav")  # export.sound.yaml is accepted too
# Inspect the recovered audio if it exists. Open the YAML for its overrides.
with open_sound("export.wav") as snd:
    print(snd.describe())
```

Recovery restores the previous state for an uncommitted save, including removing
outputs that did not previously exist. If the save committed, recovery keeps the
new outputs and completes cleanup. With no pending save, it does nothing.
`SaveInProgressError` indicates an active writer or pending transaction;
`SaveRecoveryError` means recovery could not safely finish. Preserve its listed
files for inspection if recovery fails. Do not recover while another application
is modifying the outputs.

A small hidden `.export.sound.yaml.lock` file remains after saving. It coordinates
writers and does not mean recovery is needed. It must remain in place while any
writer or recovery might be running. Reading recordings never creates lock files.
Only files listed in the transaction are changed during recovery; unexpected file
identities cause it to stop.

Single sidecar saves also use complete temporary output before replacing an
existing file. The original is intact if
serialization or writing fails before replacement. A post-replacement filesystem
sync error can still occur after the new complete file is visible.

The pair is recoverable rather than simultaneously atomic for every reader.
Coordinate other applications and already-open readers with writing; direct
`AudioFile` access bypasses the sidecar guard. Power-loss durability depends on
the filesystem and platform. Old and new data coexist temporarily during an
overwrite, so leave space for the new recording.

## Integer arguments and migration

Frame positions, counts, channel indices and segment offsets require integers.
Python and NumPy integers are accepted, as are objects implementing Python's
`__index__` protocol. Booleans, numeric strings and ordinary floats are rejected,
including floats with an integer value such as `1024.0`. Wrong types raise
`TypeError`; out-of-range integers raise `ValueError`. Messages identify the
argument or sequence element.

Choose any conversion from seconds or real-valued positions explicitly:

```python
frame = round(seconds * snd.samplerate)  # nearest frame is an explicit choice
samples = snd.read_frames(frame, 1024, channels=[0])
```

Use `math.floor`/`math.ceil` when bounding an interval is the intended operation.
`frame_at` and `read_at` retain their existing nearest-frame rounding.
`Annotation.of` widens intervals with floor/ceil and rounds points to the nearest frame.
With `seconds=True` it first converts seconds using the sample rate. Direct
`Annotation` frame and channel arguments must already be integer indices.
Saving never silently truncates annotation frames.

Empty reads and zero-window/block requests still validate their parameters.
A start outside the recording no longer becomes a zero-window result by
clamping; reversed or out-of-range block intervals raise. Valid empty intervals
at the recording's end and windows too long to fit (with automatic window count)
remain supported. Block parameters are checked when the iterator is consumed.

Channel selectors preserve requested order and duplicates. Ordered iterators
are accepted, but numeric text, mappings, unordered sets and nested non-scalar
entries are not selectors. WAVE data-chunk selection accepts negative indices
from the end, but out-of-range chunks and nonzero chunk selection for fallback
formats raise. Read-thread counts, byte chunk sizes and sample-format bit depths
also require integers.

This strictness applies to direct integer arguments. In imported text tables,
whole decimal notation such as `1.0` is accepted for an integer column, while
`1.5` and `1.00000000000000000001` are rejected. Parsing does not round large
integers through floating point. File-format errors retain their file and row
context.

Gap fill values must be real numeric scalars. Booleans, strings, complex values
and arrays are rejected consistently by construction and writing. Integer fills
must be finite, integral and in range; floating NaN/infinity remain permitted.
Finite overflow raises before a fill array is created. Existing floating-point
rounding to the output dtype remains unchanged.

## Migrating sample conversion code

- Replace `dtype="int16"` or `dtype="int32"` reads with `dtype="native"` when
  you need decoded integer codes, or with an amplitude float dtype for analysis.
  Native codes are not shifted to fill their NumPy container's range.
- To make a PCM16 file, read amplitude and use
  `snd.write("output.wav", encoding="PCM_16")`. Add `clip=True` only if
  saturation is intended. Reading itself never quantizes floats to integers.
- If a visualization needs predictable single precision, open with
  `dtype="float32"` and keep its window arrays in that dtype too. This explicitly
  permits precision loss from wider sources. Subsequent analysis routines may
  promote the dtype; check their output dtype rather than assuming it follows
  the input array.
- Custom integer `Sound` implementations with fewer meaningful bits than their
  dtype must provide `sample_format`, e.g. `SampleFormat("pcm", 24)` for PCM24
  codes in int32. Custom float arrays are interpreted as amplitude.

For custom `Sound` implementations with gaps, pass `coverage=[Extent(...), ...]`
and optionally `fill` to `Sound.__init__` rather than overriding the `coverage`
property or handling fill inside `_read`. The base class validates and caches
coverage and invokes `_read` only for recorded intervals.
