# Design

How `sound` is built and why: one place for the logic that is otherwise spread
over the code, its docstrings and the history in git. It is written for those
who work on the library, and for users who want to know exactly what it does.

This page describes the code as it is now. A change to the design goes with a
change to this page, in the same commit. History belongs in git, not here; the
reasons for decisions do belong here.

## Scope

`sound` reads recordings: audio files, and recordings of many files described
by a sidecar. It also writes stretches of recordings to new WAVE files, reads
and writes sidecars, and keeps annotations. It has no graphical interface and
does no analysis.

Two other packages build on it, in a repository of their own:

- `soundexplorer`, the graphical programs: the explorer, the browser of
  oscillogram and spectrogram, the sidecar editor and the inspector, and
  simple annotation by hand.
- `soundlab`, which finds the edges of sounds and has an annotator that uses
  them. It is not stable.

`sound` never imports either, with one exception: {meth}`~sound.Sound.browse`
imports `soundexplorer` when it is called, and says so if it is not installed.
Other programs, notelab among them, read audio through `sound`, so a change to
the public interface reaches them too.

Dependencies are NumPy, PyYAML (sidecars) and `soundfile` (libsndfile, for all
formats other than uncompressed WAVE). `ruamel.yaml` is used if it is
installed, to keep comments when a sidecar is updated; it is not required.

## The core model

A {class}`~sound.Sound` is a rectangular array of `nframes × nchannels`
samples with one sample rate and, optionally, a time at which frame 0 was
recorded. Samples are read from disk only when they are asked for.

**Frames are the unit of position.** Every position inside the library is an
integer frame index. Seconds and times are converted to frames where they come
in (`frame_at`, `read_at`) and back where they go out (`datetime_at`,
`annotation_table`). Annotations, too, are kept in frames, so that they stay
where they are in the sound when a sidecar corrects the sample rate.

**The sample rate is a float.** A file header states a nominal rate, usually a
whole number; a sidecar may replace it with a measured one such as 47998.7 Hz.
{attr}`~sound.Sound.samplerate` is the rate in use; for an
{class}`~sound.AudioFile`, `nominal_samplerate` is the one in the header.
{func}`~sound.file_samplerate` gives the header's rate of a recording of any
kind. Times written by programs that know nothing of sidecars (Praat
TextGrids, Raven tables) count seconds at that rate, so they are converted to
frames with it, and not with the corrected rate.

**`start_datetime` is a time-zone-aware `datetime`, or `None`.** It is when
frame 0 was recorded. It has microsecond resolution, but that limits only how
precisely the start is stated: no arithmetic inside the library goes through
datetimes, and a frame lasts 21 µs at 48 kHz.

**Elapsed time is counted in UTC.** Between a frame and a time,
`seconds_between` and `add_seconds` (in `_datetimes.py`) go through UTC. The
zone of `start_datetime` only decides how a time is written. A change of the
clocks for daylight saving time during a recording therefore does not shift
its frames. Python's own arithmetic between two `datetime`s with the same
`tzinfo` does not do this, and must not be used for it.

**Times as they are given.** A time may be a `datetime` (a `pandas.Timestamp`
included), ISO 8601 text or a `numpy.datetime64`; `as_datetime` (in
`_datetimes.py`) turns each into a plain `datetime`, rounding below a microsecond. A date
without a time of day is refused in every form and every place, sidecars
included: it does not say when a recording started. A time without an offset
stays naive until the place where it is used decides its zone:

- in `frame_at` and `read_at` it is on the clock of the recording, that is in
  the `tzinfo` of `start_datetime`;
- a timestamp embedded in an audio file is in the `timezone` given to
  {class}`~sound.AudioFile` or in the sidecar, and in UTC without one;
- a `start` in a sidecar is in its `timezone`.

A `timezone` is an IANA name, which follows that zone's changes for daylight
saving time, or a fixed offset `±HH:MM` (east positive), for a recorder whose
clock does not change.

**Gaps are part of the timeline.** A recording made of segments with time
between them has frames for that time too, so that frame `N` is always at
`start_datetime + N / samplerate`. {attr}`~sound.Sound.coverage` lists the
stretches backed by recorded samples in every channel. Substituting gap values
never changes those ranges. The coverage of a composite is normalized and
cached when it is constructed.

**Audio samples are not cached by `sound`.** Reads go through the reader each
time, although operating-system and backend caches may serve them. There are
no side files with precomputed overviews. Opening some formats, particularly
MP3, can scan headers or probe decoded data before a window is requested.

### Metadata ownership

Each `Sound` owns a deep snapshot of its descriptive metadata. Construction
and internal description replacement copy the supplied mapping and its nested
values. Stacks and segmented recordings inherit an independent snapshot of
their first child's metadata unless explicitly overridden; precedence is
unchanged. Later changes to a child or the caller's input do not change the
composite's description.

`Sound.metadata` returns a new deep snapshot on each access. Its outer mapping
is read-only; nested dictionaries, lists and other mutable values belong to
that snapshot and may be edited without affecting the recording. Container
types are preserved according to Python's `deepcopy` protocol rather than
being converted to immutable containers. Copying is performed for metadata,
not audio samples.

`Sidecar.metadata` and `Sidecar.usermetadata` follow the same input/access
contract. `Sidecar.to_dict()` returns independent ordinary editable data.
Editing a sidecar description requires constructing a replacement, for example
with `dataclasses.replace`; changes to a retrieved snapshot are local.
The cached `AudioMetadata` object instead has immutable `location` and `sources`
mappings: these harvested mappings contain scalar values and are copied before
being protected. Raw RIFF chunk access remains a separate interface.

Custom metadata values must implement independent deep copying correctly;
the library relies on their copy protocols and does not infer their mutability.
A failed copy raises `TypeError` with the original exception as its cause,
on input or access, without returning the internal value. Copyability does not
imply YAML serializability. No new metadata schema, units or scientific meaning
is defined by this ownership contract.

## The `Sound` class and its kinds

{class}`~sound.Sound` is an abstract base class. A subclass passes the shape,
dtype, start time, channels, metadata and `source_path` to `Sound.__init__`,
plus `coverage` and `fill` for a source with gaps, and implements one method:

```python
def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
    ...
```

It returns frames `[start, stop)` as an array that the caller owns, of shape
`(stop - start, n)` and dtype `self.dtype`. The arguments are already checked:
`0 <= start < stop <= nframes`, and `channels` is `None` (all, in order) or a
non-empty list of valid indices. The entire interval is inside recorded
coverage. Composite readers call their children's `_read` only for such
intervals, bypassing child fill settings. A custom source supplies its coverage
to the base constructor rather than overriding the coverage property.

Everything else is written once, in `Sound`: `read_frames`, `read_at`,
`read_strided_frames`, `iter_blocks`, the conversions between frames and
times, `write`, `describe` and `browse`. So every kind of Sound behaves the
same at its bounds: a read outside `[0, nframes]` raises, and nothing is
silently clipped. A selection of one channel as an `int` drops the channel
axis; a list keeps it, as in NumPy indexing.

The kinds in the library:

| Class | Is | Children must share |
|---|---|---|
| {class}`~sound.AudioFile` | one audio file | – |
| {class}`~sound.ChannelStackSound` | simultaneous Sounds whose channels are put side by side | sample rate, number of frames, recorded coverage; compatible sample representation |
| {class}`~sound.SegmentedSound` | Sounds placed one after the other at frame offsets, with or without gaps | sample rate, number of channels; compatible sample representation and inherited per-channel calibration unless explicitly replaced |

They nest. A recorder with separate channel files and successive parts can
be a `SegmentedSound` of channel stacks, or a stack of segmented channels.
For identical frame placements and root policy these layouts have identical
samples and coverage. Within a part the channel lengths must match, but the
parts themselves may differ in length, including a shorter final part.

`SegmentedSound` takes offsets in frames. The first is 0 and children may not
overlap. Its coverage is the union of child coverage shifted by the offsets,
with adjacent extents merged. `SegmentedSound.from_datetimes` places children
by their own start times.

`ChannelStackSound` requires identical canonical coverage in every child. File
boundaries may differ if coverage is the same. Different missing intervals
raise even if children have fill values; no intersection, union, trimming or
padding silently discards samples or claims absent channel data exists.
Stacking asserts frame alignment; equal lengths do not prove synchronization.

`Sound.read_frames` owns gap policy for every Sound. Its `fill=None` rejects a
nonempty read touching any gap before reading samples. An explicit fill applies
to every missing frame, including nested gaps, regardless of child fill values.
The parent does not inherit fill: wrapping a filled child without specifying
parent fill makes gap reads strict. A child retains its own policy when read
directly. Empty frame reads and empty channel selections return empty arrays
without reading children or requiring fill. `read_at`, window reads and block
iteration use the same policy.

Coverage is immutable, ordered, non-overlapping half-open integer frame ranges
inside `[0, nframes)`. Adjacent extents merge; empty coverage is allowed, but
empty individual extents are not. A cached stop-index tuple allows binary search
to locate a small read without walking all segments. Only touched recorded
ranges are dispatched; filling allocates memory proportional to the requested
array, not to the total recording length. Fill values are checked against the
promoted output dtype; integer fills must be integral, finite and in range.
Float NaN and infinity are allowed, while finite values that overflow the output
dtype are rejected.

`ChannelStackSound` takes its start time from its first child and does not
compare the others': recorders that write one file per channel often stamp
them a moment apart. When the children's channels have the same names, as
mono files that all call their channel `ch0` do, the channels are renamed
`ch0`, `ch1`, ….

Sample rates and the relevant dimensions must agree exactly. Floating
representations promote to a common dtype without changing their amplitude
convention; every read returns that dtype. Decoded integer codes must have
identical meaningful bit depth and signedness, and cannot mix with amplitude
floats. No resampling or implicit integer quantization is performed.

**Channels.** Each channel is a {class}`~sound.Channel`: a name and, for
calibration, a `scale` and `unit` (a sample normalized to full scale, times
`scale`, is a value in `unit`). Ordinary reads leave the scale unapplied.

**Calibrated reads.** With `calibrated=True`, the result at frame `i` and
channel `c` is `amplitude[i, c] × scale[c]` in that channel's declared unit.
The scale must be finite and nonzero and the unit must contain non-whitespace
text. Negative scales reverse polarity. The `is_calibrated` properties check
these declarations independently of dtype. Reading also requires floating
samples and scales that remain finite and nonzero in the output dtype.

The public reader validates scales once per request in channel selection
order before sample I/O, including repeated indices. Block iterators validate
when iteration starts. The outer Sound multiplies the owned array in place
after gap filling and before creating overlapping window views. Child
`_read` methods always return ordinary samples. This avoids applying multiple
scales to nested recordings or overlapping frames. The output retains the
read dtype and follows NumPy arithmetic without clipping or unit conversion.
Exports use ordinary samples and retain calibration metadata separately.

When `SegmentedSound` inherits channel descriptions, every child's scale and
unit must agree exactly with the first child's at each channel position.
Missing values compare as missing: unknown calibration is not equivalent to
a scale of 1, and matching incomplete descriptions remain incomplete. Scales
have no comparison tolerance; units are compared literally, without parsing
aliases or converting units. A mismatch raises `ValueError` identifying the
child, channel and both descriptions. Different names are accepted without a
warning, and the first child's names are retained. Channel correspondence is
positional; matching descriptions do not establish microphone identity.

Explicit `channels=` descriptions replace the inherited compatibility check.
They assert that one description applies to the whole result, without
rescaling samples or modifying children. Supplying names alone explicitly
removes calibration from the composite's description. Dimensions, sample rates
and sample representations must still be compatible. Sidecar channel overrides
are passed during segment construction, so they have the same semantics.
`from_datetimes` and nested composites follow the same rules, comparing the
descriptions each child advertises. Stacked simultaneous channels may have
different calibrations; segmentation compares corresponding output channels.

These are checks of declared metadata, not measurements of calibration.
Genuinely different factors over time require separate recordings or explicit
sample transformations before constructing a uniformly calibrated result.

**Metadata** is an independent snapshot with a read-only outer mapping:
recordist, description, location, recorder, microphones, technique, notes, copyright,
and `usermetadata`, which is free-form.

**`source_path`** is the file the recording's description comes from: the
sidecar if one was applied, and otherwise the audio file. `open_sound` sets
it, so `open_sound(sound.source_path)` opens the same recording again. It
belongs only to the object that was opened:

- the parts of a recording keep their own (an `AudioFile` its path, a
  `ChannelStackSound` part `None`);
- a recording put together in code has `None`, because no file describes it;
- {func}`~sound.sound_from_sidecar`, given a `Sidecar` in memory, returns
  `None`, because that sidecar need not be a file;
- a slice or view of a recording, should those ever exist, does not inherit
  its parent's: opening that file gives the whole recording.

Values given in code, such as a `samplerate` passed to `AudioFile`, come from
no file and are not covered by it. For an `AudioFile`, `path` is the file the
samples are read from; it differs from `source_path` exactly when a sidecar
was applied.

**Threads.** Several threads may read from one open Sound at the same time.
The reader of uncompressed WAVE opens the file anew for each read; the reader
for libsndfile reads one thread at a time, with a lock.

**Open files.** Repeatedly opening files through libsndfile adds work, so its
reader keeps the file open. At most `MAX_OPEN_FILES` (64) readers normally do so
in one process; the one used least recently is closed when another opens, and
reopens itself when read again. Without this, a recording of a few hundred
FLAC files could exceed the operating system's configured open-file limit.
A reader that is reading is never closed to make room, so the limit can be
exceeded briefly when more readers
than that read at once; this avoids any thread waiting for another reader's
lock while holding its own. Reopening checks that the frame count, rate,
channels and encoding are as before, and refuses to read a file that changed.
An MP3 that got a frame count when it was first opened is reopened with the
same one, without being scanned again.

**Large reads are pipelined.** A read of uncompressed WAVE of at least two
chunks (1 MiB each by default) that needs decoding (24-bit samples, or a
dtype other than the stored one) is read in chunks, one after the other from one
open file, by the calling thread, while a shared pool of threads decodes each
chunk into its own part of the result (`audiofile/_pipeline.py`). Decoding,
such as unpacking 24-bit samples and converting to float, is most of the time
of a read from a fast disk, and NumPy releases the GIL while it works. The
storage still sees one sequential read, which matters for spinning disks and
network drives. Each chunk goes through the same `_decode` as a serial read,
and every step of it is element by element, so the result is identical; tests
compare the two for every format and dtype. Raw bytes go through a ring of
two buffers per thread, so a read needs little memory beyond its result. The
pool is reset in a child process after `fork`. Settings are process-wide:
`set_read_threads`, or `SOUND_READ_THREADS` at import; the default is the CPU
count, at most 4. Reported December 2026 measurements found this fastest
or close to it for stereo files on an internal
NVMe SSD, a USB SSD and a NAS over Wi-Fi. Those notes also report no gain from
pipelining reads that return samples as stored, such as float32 read as
float32; those reads are not pipelined. These observations do not establish
expected performance on other systems.
`python -m sound benchmark` compares methods on the user's own storage.

### Integer parameter validation

`_indices.as_index` is the shared boundary for integer positions and counts.
It uses Python's `operator.index`, accepts Python/NumPy integers and genuine
`__index__` implementations, and returns a Python int before arithmetic. This
prevents NumPy unsigned arithmetic from wrapping range checks. Booleans,
including NumPy booleans, are rejected explicitly. Ordinary floats (even 1.0),
strings and objects offering only `__int__` are not integer indices.

Wrong index types raise TypeError with the argument or sequence-element name;
valid integers outside the operation's permitted range raise ValueError.
This covers shapes, channels, segment offsets, coverage endpoints, read/write
ranges, windows, block iteration, datetime frame positions, sample bit depth,
read-thread settings and WAVE data-chunk selection. Negative/extrapolated frames
remain valid for `datetime_at`; negative data-chunk indices still select from
the end of native WAVE's chunk list. Nonzero chunk selection for fallback
formats raises instead of silently ignoring the request.

Channel selections accept a scalar index or ordered integer entries; strings,
bytes, mappings, sets and nested non-scalar entries are rejected. Duplicates,
order, one-channel dimensionality, empty selections and ordered iterators are
preserved. Window/block APIs normalize selectors once so iterators are not
consumed repeatedly. Empty operations still validate type, range and channels.
Window bounds are checked before the first sample read; a default zero-window
result when a valid window does not fit remains allowed. Block arguments are
validated when iteration starts, including an empty iteration.

Direct Annotation construction normalizes frame and channel indices before
checking ranges. Rough Box records retain NamedTuple behavior; endpoints are
validated when attached to an Annotation. Extent endpoint types are normalized
on construction and coverage ranges are validated by Sound. Serialization
rechecks indices and does not truncate malformed positions. JSON readers retain
contextual ValueError reporting for format violations.

Table integer cells are parsed with Decimal, not through float. Whole decimal
and exponent forms such as `1.0` and `1e0` are accepted in text columns; genuine
fractions and non-finite numbers are rejected. Channel bounds are checked before
converting extreme exponents into Python integers. Floating table coordinates
must be finite. Explicit conversions in `frame_at`, `read_at`, annotation `of`
and Raven time conversion retain their existing rounding/widening conventions;
integer validation does not choose a rounding policy on a caller's behalf.

Gap fill accepts real numeric scalars, excluding booleans, strings, complex
values and arrays. Integer fills must be integral, finite and in range. Floating
NaN/infinity remain allowed; finite overflow is rejected. NumPy comparisons use
a common floating dtype so checking a scalar cannot itself overflow or round
an integer bound into an invalid accepted value. Ordinary float rounding and
underflow into the requested output dtype remain unchanged.

## Reading files

{class}`~sound.AudioFile` reads uncompressed WAVE (RIFF, RF64, BW64; PCM or
IEEE float) itself: it reads the header and metadata chunks once, then goes
straight to the bytes of the frames asked for. Everything else, and WAVE files
with compressed samples, it hands to libsndfile through `soundfile`. MP3 files
get help first, so that their length is right. What happens in each case, and
what it means for frame numbers, is described in
[How audio files are read](reading-files.md).

### Sample conversion contract

`dtype="auto"` returns float32 for PCM8/16/24 and IEEE float32, and float64
for PCM32 and IEEE float64. Selection depends only on source encoding, not
sample contents. Explicit float32 permits precision reduction, overflow and
underflow; explicit float64 requests double precision.

Signed PCM amplitude is `code / 2**(bits - 1)`. Unsigned PCM8 subtracts 128
first. The scale is fixed by the encoding; no peak normalization is performed.
The positive PCM endpoint is below +1. Floating samples retain their values,
including values outside full scale, signed zero, NaN and infinity.

`dtype="native"` retains decoded codes, with PCM24 right-aligned in int32,
PCM8 retaining signedness, and floats retaining their precision. Integer dtype
conversion requests are not supported. Other libsndfile codecs decode to
float64 by default, offer explicit float32 conversion, and reject native-code
requests. For these codecs, float64 describes decoder output precision, not
recovered original precision or a lossless guarantee.

`_samples.py` owns `SampleFormat`, dtype selection, full-scale scaling,
composite compatibility and PCM quantization. Backends decode bytes and adapt
their code conventions before using these rules. In particular libsndfile's
left-aligned integer results are converted back to right-aligned codes.
`AudioFile.source_format` describes decoded source values; `Sound.sample_format`
describes returned values, including meaningful bits for integer containers.

WAVE extensible files whose valid bits differ from container width are rejected
explicitly, without falling back to another interpretation. Support for those
layouts requires a separate decision and tests. Existing equal-width extensible
PCM and IEEE float remain supported.

Conversion tests use analytically known codes and hand-packed WAVE fixtures.
Backend comparisons and other-container round trips supplement those checks;
libsndfile is not the definition of expected numerical behavior.

A file that exists but is not audio that can be read raises
{class}`~sound.UnreadableAudioError`, a `ValueError`; a missing file raises
`FileNotFoundError`.

### What a file says about itself

`AudioFile.embedded_metadata` is an `AudioMetadata`: a small set of common
fields gathered from the `bext`, `olym` (Olympus recorders), `iXML`,
`LIST-INFO` and `PEAK` chunks of a WAVE file, or from libsndfile's tags for
other formats. Where several chunks could give a field, the order of
preference is documented at the field, and `AudioMetadata.sources` records
the chunk that did. `AudioFile.riff` gives the chunks themselves.

From this, `AudioFile` takes:

- **the start time**, only from sources that carry a time of day (`bext`,
  `olym`). For `bext`, the `timereference` field (samples since midnight)
  gives the start to the sample; it is used when it agrees with the
  origination time to within a second, because some recorders put unrelated
  timecode there;
- **channel names** from the `iXML` track list, if it names as many tracks as
  there are channels and no name twice;
- **descriptive metadata**: description, recordist, recorder, notes,
  copyright and location.

`AudioFile.sources` says where the sample rate, start time and channels came
from: a chunk such as `"fmt"`, `"bext/timereference"` or `"iXML/TRACK_LIST"`,
`"sndfile"`, `"override"` for a value given in code, or `"sidecar"`.

## Sidecars

A sidecar is a YAML file that says which audio files make up a recording, how
they sit on its timeline, and what to use instead of what the files say about
themselves. It is named `<stem>.sound.yaml` by convention, and file names in
it are relative to its own folder. The schema, version 1, with every key:

```yaml
sound: 1                      # schema version, required

segments:                     # required, at least one, in time order
  - [day1_001_A.wav, day1_001_B.wav]    # two files, channels stacked
  - [day1_002_A.wav, day1_002_B.wav]    # no start: follows the previous one
  - files: [day2_001_A.wav, day2_001_B.wav]
    start: 2025-05-04T04:10:00+02:00    # its own start: a gap may precede it

timing: contiguous            # contiguous (default) | embedded
fill: 0                       # value for gap frames; omit: gap reads raise

samplerate: 47998.7           # Hz; replaces the rate in the file headers
start: 2025-05-03T04:12:10.250+02:00    # time of frame 0
timezone: Europe/Amsterdam    # for times without an offset; or "+01:00"
channels:                     # one entry per channel of the whole recording
  - name: left
    scale: 0.0012             # normalized sample × scale = value in unit
    unit: Pa
  - right                     # just a name

metadata:                     # these keys only
  recordist: ...
  description: ...
  location: {description: ..., latitude: ..., longitude: ..., elevation: ...}
  recorder: ...
  microphones: [...]
  technique: ...
  notes: ...
  copyright: ...
usermetadata:                 # free-form, never checked
  anything: goes
```

The module docstring of `sound._sidecar` holds the same schema; the two should
agree.

### Rules

**Segments.** A segment is written as a file name, a list of file names whose
channels are stacked, or a mapping with `files` and an optional `start`.

**Where a segment sits on the timeline**, by the first of these that applies:

1. its own `start` (for the first segment, the top-level `start`);
2. with `timing: embedded`, the start time embedded in its first file;
3. otherwise, it directly follows the previous segment.

The first segment without a `start` takes the time embedded in its first file,
whatever `timing` is; that is the start of the recording, or there is none.
`timing: embedded` is for triggered recorders, whose many files are placed by
their own timestamps without a `start` for each; a file without a timestamp is
then an error. A segment with a `start` in a recording without a start time is
an error too.

Offsets are computed once, when the recording is opened, as
`round((segment start − recording start) × samplerate)` with the sample rate
in use, and the elapsed time counted in UTC. Segments that overlap after this
rounding are an error, to be fixed with an explicit `start`; nothing is
guessed. Every segment then gets the start time that its place on the timeline
implies, which need not be what its file says; where that differs, the source
of its start time becomes `"sidecar"`.

**Overrides.** `samplerate`, `start`, `timezone`, `channels` and every key of
`metadata` replace the corresponding descriptions from the files. They are
explicit assertions rather than measurements verified against the files;
normal shape, coverage and representation checks still apply. Explicit channel
descriptions replace inherited calibration comparison without rescaling samples.
The metadata of the recording is that of its first file, updated with
the sidecar's. Giving both the top-level `start` and a `start` on the first
segment is an error.

**Strictness.** Unknown keys, at the top level, in `metadata` or in
`location`, raise: a typo such as `samplerates` is not silently ignored. A
sidecar of a later schema version is not read.

**YAML.** PyYAML follows YAML 1.1, which turns `14:12:10` into the integer
51130, `no` into `False` and `007` into 7, and builds datetimes itself. The
loader (`strict_yaml_loader`) converts only plain decimal numbers,
`true`/`false` and `null`; everything else stays text, and times are parsed by
`Sidecar`. A fixed offset such as `+10:00` is best quoted all the same, for
other YAML readers.

**Files are listed, never matched by a pattern**, so that a sidecar is a
complete description that gives the same recording every time.

### Opening

{func}`~sound.open_sound` opens a `.yaml` or `.yml` file as a sidecar. Any
other path opens the audio file alone. Neighboring sidecars are ignored,
including malformed ones. The path therefore identifies which description
was used, even when several descriptions refer to the same audio. The naming
convention still determines companion paths for exports and recovery.
Pending-save checks apply to both kinds of input.

{func}`~sound.sound_from_sidecar` builds the recording: every file is opened
as an `AudioFile` with the sidecar's sample rate and time zone, each segment
of several files becomes a `ChannelStackSound`, the offsets are computed, and
the segments become a `SegmentedSound`. A recording of one segment is returned
as that segment itself. If anything fails, the files that were opened are
closed again.

### Writing sidecars

- {func}`~sound.write_sidecar` makes a new sidecar for audio files. By default
  it is placed next to the first file: `<stem>.sound.yaml` for one file, which
  pairs the two, and `<first stem>-<last stem>.sound.yaml` for several.
  It does not replace an existing sidecar unless asked to.
- {func}`~sound.arrange_files` proposes the segments for the files of a
  recorder: files in natural order of their names, and files in one folder
  that say they start at the same moment, with the same length and sample
  rate, together as the channels of one segment. Files without a start time
  are never put together. The result is a proposal to look at.
- {func}`~sound.dump_sidecar` writes a sidecar from scratch, without comments.
  {func}`~sound.save_sidecar` updates an existing one and rewrites only what
  changed, so that comments and layout survive; that needs `ruamel.yaml`, and
  without it the file is rewritten, with a warning.

## Annotations

An {class}`~sound.Annotation` is a stretch of a recording, in frames
`[start, stop)`, optionally with a band of frequencies (as fractions of the
sample rate, 0 to 0.5) and a channel, and with a label, a note and a structure
(`id`, `level`, `parent`, `flags`). The annotations of a recording are kept in
`<stem>.annot.json` next to it; `night.wav` and `night.sound.yaml` share
`night.annot.json`. Each annotator may keep a file of their own,
`<stem>.<variant>.annot.json`. The format is described in full in the module
docstring of `sound._annotations`.

- **Frames and fractions, not seconds and hertz,** so that annotations stay
  where they are in the sound when a sidecar corrects the sample rate. Frames
  are counted in the recording as it is arranged: adding files before an
  annotation, or changing a gap before it, moves it.
  {func}`~sound.annotation_table` converts to seconds, hertz and times with
  the sample rate and start time that the recording has now.
- **One annotation per line** in the file, so that a change shows as a change
  to one line in git or diff.
- **What the library does not understand, it keeps.** Unknown keys of the
  file or of an annotation are written back as they were. The `snap` settings
  (of the file, and of an annotation whose edges were found in the sound)
  belong to `soundlab`, which finds edges; `sound` keeps them as an opaque
  mapping and does not look inside.
- **A file of a later version is not read**, rather than read wrongly.
- **Raven.** {func}`~sound.write_raven_selections` and
  {func}`~sound.read_raven_selections` convert to and from Raven's selection
  tables. They use the files' own sample rate by default, because Raven knows
  nothing of sidecars, and count time as Raven does when it opens the files of
  a recording one after the other: without the gaps.

## Writing audio

{meth}`~sound.Sound.write` writes frames `[start, stop)` of any Sound to a new
WAVE file. The files that are read are never changed or replaced.

- **Samples are copied exactly by default.** A shared source encoding is
  preserved when the returned representation holds it exactly; otherwise the
  returned floating representation is written. Automatic reads preserve PCM32
  and float64 precision. Default PCM copying rejects values off its sample grid.
- **Encoding conversion is explicit.** `encoding` on `write` authorizes
  quantization or float precision changes. PCM uses
  `roundEven(amplitude * 2**(bits - 1))`. Rounded codes outside the target
  range raise unless `clip=True` explicitly enables saturation. Non-finite
  values always raise for integer PCM. There is no implicit dither or NaN
  replacement. Encoding conversion and clipping policy are added to coding history.
- **A file over 4 GB is written as RF64,** not BW64: the two differ only in
  their first four bytes here, and libsndfile reads RF64 but not the same
  file marked BW64.
- **The file says what WAVE can say**: the start time to the sample (`bext`
  date and `timereference`), channel names (`iXML`), and the description,
  recordist, notes, copyright and location (`bext`, `LIST-INFO`, `iXML`). A
  line in the `bext` coding history says which frames of which files it was
  made from.
- **What WAVE cannot say goes in a sidecar** next to it: a time zone other
  than UTC, a sample rate that is not a whole number, scale and unit of
  channels, other metadata. Which of these are needed is not decided by rule
  but by looking: the new file is opened, and whatever it says differently
  from the Sound goes into the sidecar. Without differences no sidecar is
  written by default. After commit, the frozen `WriteResult` records the
  published `audio_path` and optional `sidecar_path`. Its `source_path` selects
  the written sidecar when present and the audio path otherwise. It never
  searches the directory for a description.
- **Gaps** are written only with an explicit write fill or the root Sound's
  fill, never an inherited child fill. A write fill overrides root fill for
  every gap. Coverage drives both writing and Raven time conversion, so child
  fill values do not change which frames Raven skips. Exporting gap values to
  WAVE materializes samples: reopening that file has full coverage, with no
  retained missing-data mask. The source Sound's coverage remains unchanged.
- **Recoverable publication.** Audio and its associated sidecar are published
  as a recoverable transaction, including removal of obsolete sidecars. The
  guarantees and recovery protocol are described below.

## Saving and recovery

`_persistence.py` handles filesystem publication. Single sidecar saves serialize
completely before replacing the destination with a uniquely named sibling
file. That includes comment-preserving ruamel output, which is merged and
serialized in memory. Temporary files are flushed and fsynced before replacing
names. Existing permission bits are retained. The overwrite check is repeated
under the destination lock. Serialization or pre-replacement I/O failures leave
the previous destination intact; after replacement, a directory-sync failure may
be reported even though the complete new file is already visible.

Paired saves use a hidden record, `.<stem>.sound.yaml.save.json`, and unique
sibling `.part` and `.backup` paths. The original audio is backed up by rename,
not by copying gigabytes of samples. The record stores sibling basenames and
file identities (device, inode, size and modification time), with these states:

1. `preparing`: originals remain at their destination names while new outputs
   are written, flushed and validated.
2. `publishing`: the record contains prepared-file identities. Originals are
   renamed to backups, then new outputs take their final names. An obsolete
   sidecar is backed up without replacement.
3. `committed`: the complete new pair is installed and its commit record has
   been atomically published. Backups and transaction files can be removed.
4. `rolled_back`: the complete original state has been restored; remaining
   transaction files can be removed.

Record updates use a flushed temporary record and atomic replacement. Directory
fsync is attempted on POSIX; platforms and filesystems differ in what durability
they provide. In-memory state follows record replacement, so a sync error after
publishing a commit record never triggers rollback under that committed record.

Before commit, handled exceptions (including KeyboardInterrupt) trigger rollback.
If rollback also fails, `SaveRecoveryError` retains both exceptions and identifies
recovery files; originals are not discarded. After commit, errors keep the new
consistent pair and retry cleanup. A cleanup error may therefore be reported
although publication succeeded. A process killed between steps leaves a record.

`recover_save(audio_or_sidecar)` acquires the writer lock and validates the whole
record and all relevant identities before changing destinations. Uncommitted
saves restore the previous files and their original presence or absence.
Committed saves retain the new pair and finish cleanup. Recovery can itself be
interrupted and repeated. A missing transaction is a no-op; malformed records,
unsafe paths, links, or unexpected file identities cause recovery to stop and
retain available files for inspection. Identity checks are not content hashes.

Writer and recovery exclusion uses OS file locks (`flock` on POSIX and msvcrt
byte-range locking on Windows). The small `.<stem>.sound.yaml.lock` file is
retained: unlinking a lock file can let different writers lock different inodes
for the same destination. It is not an unfinished-save indicator. OS locks are
released when the process exits, so a persistent lock file is not a stale lock.

`open_sound`, `load_sidecar`, and sidecar construction check for pending paired
saves without creating any files. They raise `SaveInProgressError` while a record
is present. Direct `AudioFile` access reads only audio and bypasses this paired-save
guard. Already-open readers and other applications require caller coordination;
this protocol does not give a universally atomic two-file snapshot or universal
power-loss durability. Non-cooperating writers and external edits are outside the
locking contract. Temporary data can require space for old and new recordings
until commit, but backing up originals requires no second copy of the old audio.

Annotation and Raven-table persistence are separate from this protocol.

## Describing a recording

{func}`~sound.describe` turns any Sound into an {class}`~sound.Info` tree: a
label, a value, and children. The same tree is shown by
`Sound.describe()` at the prompt, by `python -m sound info`, and by the
inspector of `soundexplorer`, so that all three say the same.

- The top line is the name of `source_path` with the class of the Sound as
  its value, or the class alone when there is no `source_path`. A sidecar
  gets a section of its own with its full path.
- Values are text for reading, not numbers to compute with: those are the
  properties of the Sound.
- `repr` and `str` of an `Info` are the tree as indented text. In Jupyter it
  is HTML, with sections that open and close; only the top and the
  `Recording` section are open at first (`Info.expanded`). Labels and values
  come from inside files and are escaped.
- `describe_path` opens a path and adds the warnings raised while opening it,
  which a Sound does not keep.

## Conventions

- **Raise rather than guess.** Overlapping segments, files that do not fit
  together, unknown keys, a later
  format version, a read past the end or into a gap without `fill`: all
  raise, with a message that says what to change.
- **Warn about the file, not the code.** A file that is damaged but can be
  read, such as a WAVE file whose header says more frames than there are, is
  read as far as it goes, with a warning.
- **Keep what is given.** Paths stay as they were given, relative or not;
  unknown entries in annotation files are kept; a sidecar is updated rather
  than rewritten where possible.
- **Text for people.** Error messages and documentation are written for
  scientists and recordists, not only for programmers.

## Open questions and limits

- **Generating sidecars.** {func}`~sound.arrange_files` proposes segments by
  what the files say. Recognising the naming schemes of particular recorders
  is not done.
- **One recording, one format.** All files of a recording must have the same
  sample rate and compatible sample representation, and the channel files of
  a segment the same number of frames. Floating representations may differ in
  precision and are promoted to a common dtype.
- **Clock drift** between recorders that each keep their own clock is not
  corrected.
