
# Reading waveform data

Read samples as NumPy arrays of shape `(frames, channels)`.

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
puts the files in natural name order and looks for mono files that may
represent simultaneous channels.

```python
from sound import arrange_files, write_sidecar

segments = arrange_files(["card/"])    # folders, files, or both
print(segments)                        # look at what it made of them
write_sidecar(segments)                # card/….sound.yaml
```

Each stereo or other multichannel file becomes a separate segment, even
if the recorder repeated the same timestamp across a long recording.
Within each folder, mono files with the same known start time are stacked
only when they all have the same frame count and sample rate. A shorter
final file with that timestamp keeps the entire group separate. A later
take with its own timestamp is assessed independently.

Check the proposal before saving. Equal-length mono files with repeated
timestamps can still be consecutive segments. Files without start times
are kept separate.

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
