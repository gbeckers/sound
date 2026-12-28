# Sound sidecar file format

**Version 1** · This document defines the file format and the sound it
describes. For Python examples, see [Reading recordings in Python](reading-waveform.md).

A sidecar describes one recording or playback sequence. It lists the audio files, places them in
time and assigns channels. It can supply measured values and descriptions
that take precedence over the file headers. The smallest sidecar needs just
two entries.

```{literalinclude} ../tests/sidecars/valid/minimal.sound.yaml
:language: yaml
```

Save this as `night.sound.yaml` beside `night.wav`. Opening the YAML uses the
description. Opening the WAV reads the audio file alone, even if a sidecar
with the same stem exists. Several descriptions may refer to the same audio.

## File conventions and version

- Use UTF-8. Writers omit the byte order mark (BOM). Readers accept an initial
  UTF-8 BOM. Use LF or CRLF line endings. LF is preferred.
- The conventional suffix is `.sound.yaml`. The library recognizes both
  `.yaml` and `.yml` when opening a recording.
- A file contains exactly one YAML document. Its root is a mapping.
- `sound` is the format version, a required positive integer. Version 1
  requires the integer `1`. The values `1.0`, `"1"`, `true` and `1.1.2` are
  invalid. The library release number and any YAML language directive have
  no bearing on the format version.
- Readers must reject unsupported versions. An editor must preserve the
  version when saving edits. Migration requires an explicit operation.
  Changes to accepted fields or their meaning require a new version.
  Clarifications and corrected examples can retain the current version.

## YAML syntax

Use block or flow mappings and sequences, scalar values and comments.
Comments, quoting and layout are presentation details. A writer may discard
them when rewriting a document. Store persistent notes in
[user metadata](#user-metadata). Mapping order has no meaning. Sequence order matters. Keys must be unique,
case-sensitive strings at every depth, including in `usermetadata`. A quoted
key and an unquoted key with the same string value count as the same key.
Anchors, aliases, merge keys and explicit tags are forbidden.

Quoted strings and block strings are always text. The following rules
determine the type of a plain scalar before its field is checked.

| Type | Plain forms |
|---|---|
| Null | An empty value, `~`, `null`, `Null` or `NULL` |
| Boolean | `true` or `false`, also with initial capital or all capitals |
| Integer | Optional sign and decimal digits, with no leading zero except for zero itself |
| Float | Optional sign and decimal digits with a point or an exponent or both. At least one digit is required in the mantissa. An exponent is `e` or `E`, an optional sign and one or more digits. Examples include `.25`, `1.`, `1e3` and `-1.2E-3` |
| Special float | `.nan`, `.NaN`, `.NAN`, or optionally signed `.inf`, `.Inf`, `.INF` |
| String | Other plain scalars, including `no`, `007`, `14:12:10` and dates |

A **number** is an integer or float. Booleans are distinct from numbers.
Use quotes for identifiers that could be interpreted as numbers or other
types, including mapping keys. Quote timestamps and offsets for portability
across YAML readers. General-purpose loaders may otherwise interpret them
as dates or sexagesimal integers. This profile uses a subset of
[YAML syntax](https://yaml.org/spec/1.2.2/) with the scalar rules above.

## Top-level entries

Only the following keys are defined. A key with a null value is equivalent
to omission **only** where the table or a nested field definition allows it.

| Key | Type | When omitted |
|---|---|---|
| `sound` | Integer | Required |
| `kind` | `recording` or `sequence` | `recording` |
| `segments` | Nonempty sequence | Required |
| `nframes` | Nonnegative integer | End of the last segment |
| `timing` | `contiguous` or `embedded` | `contiguous` |
| `samplerate` | Finite positive number in Hz or null | Use the file rates |
| `start` | Date and time string or null | Use the first segment's start rule |
| `timezone` | String or null | UTC |
| `fill` | Number or null | Fail reads that touch missing audio |
| `channels` | Sequence or null | Inherit for recordings, use uncalibrated names for sequences |
| `metadata` | Mapping | Inherit for recordings, empty for sequences |
| `usermetadata` | Mapping | No additional user entries |

## Recordings and playback sequences

`kind` determines what the unoccupied frames mean. This applies before the
first segment, between segments and after the last one.

| Property | `recording` (default) | `sequence` |
|---|---|---|
| Unoccupied frames | Missing audio, excluded from coverage | Digital silence, included in coverage |
| Time of frame zero | Explicit or derived from the first file when available | Only an explicitly supplied time |
| File timestamps for placement | Allowed | Ignored |
| Channel descriptions and calibration | Inherited unless replaced | Only as explicitly declared |
| Descriptive metadata | Based on the first file | Only as explicitly declared |

A sequence disallows `timing: embedded` and any non-null `fill`. Every frame
has a known value. A zero in a silent interval is part of the signal, so
playback and analysis include the interval. A recording with `fill: 0` may
yield the same samples but still has missing coverage. There is no separate
interval policy.

### Example of a playback sequence

```{literalinclude} ../tests/sidecars/valid/sequence.sound.yaml
:language: yaml
```

This four-second sequence presents the standard at 0.5 and 1.5 seconds and
the deviant at 2.5 seconds. Each file is mono. The standard must fit in one
second and the deviant in the remaining 1.5 seconds. All unused time,
including the first half-second, is silent. The files are played in full
on every occurrence. The sidecar specifies the actual trial order.

## Files, segments and channels

Each item in `segments` gives one interval of simultaneous audio. List
segments in time order. Each item takes one of three forms.

| Form | Meaning |
|---|---|
| `a.wav` | All channels of one file |
| `[a.wav, b.wav]` | All channels of A followed by all channels of B, simultaneous |
| `{files: [a.wav, b.wav], start: "2025-05-03T04:00:00Z"}` | A mapping. Only `files` is required. It accepts either of the first two forms. |

The only optional segment keys are `start` (an absolute date and time) and
`offset` (a nonnegative integer frame index relative to frame zero of the
whole sound). A null `start` counts as omitted. Supplying both a time and
an offset for one segment is invalid. The same file can appear any number
of times. Each occurrence has its own position.

Each file name is a nonempty string. Lists of files must be nonempty.
Resolve relative paths against the sidecar's directory, including paths
containing `..`. Use forward slashes for portability. Absolute paths depend
on the host system. Each name identifies one audio file. Readers do not
expand wildcards or apply other sidecars recursively.

Within a segment, frame zero of every file is aligned. Files must have
the same effective sample rate, frame count and recorded frame ranges.
For recordings only the first file supplies the segment timestamp. Other timestamps do
not shift the channels. Keep the original channel order within each file.

Across segments, the effective sample rate and total channel count must
match. Channels correspond by position. The requested sample representations
must be compatible. Floating amplitudes can be promoted to a common precision.
Integer reads require identical decoded PCM code conventions and types.

### Example with two channels in two successive takes

```{literalinclude} ../tests/sidecars/valid/stacked.sound.yaml
:language: yaml
```

Here all four files are mono. The left file in each take supplies channel
zero. The measured rate applies to every file. The second take starts
immediately after the first.

## Time and sample rate

`samplerate` replaces the rate used to interpret **all** files. It changes
the duration of a frame and the corresponding frequency scale. It does
not resample the audio. Frame indices start at zero.

Use an ISO 8601 date and time for `start`. A portable form is
`YYYY-MM-DDThh:mm:ss` with optional fractional seconds and an optional
`Z` or signed UTC offset such as `+02:00`. A space may replace `T`.
A date alone is invalid. The Python reader accepts the date-time forms of
`datetime.fromisoformat` and retains up to six fractional digits in text.
Use at most six digits to avoid losing precision.

An explicit UTC offset takes precedence. Interpret a time without an
offset, including a recorder's local clock, in `timezone`. This is an IANA
name such as `Europe/Amsterdam` or a fixed offset `±HH:MM` with hours 00–23
and minutes 00–59, positive east of UTC. A named zone follows clock
changes. A fixed offset stays constant. Give an explicit offset around
clock changes to avoid ambiguous or nonexistent local times. The Python
reader attaches the zone with the default `fold=0` and does not check
whether the local time existed.

### Placement on the timeline

1. Place the first segment at its `offset`, defaulting to zero. A top-level
   `start` gives the time of frame zero even with a leading interval.
   Alternatively the first segment may specify `start` at frame zero.
   Giving both times is an error. When neither is supplied, a recording
   uses the first file's timestamp if available, subtracting the first
   offset divided by the effective sample rate to obtain the time of frame
   zero. A sequence has no inferred time.
2. Place each later segment at its explicit `offset` or `start`. If neither
   is given, `timing: contiguous` places it at the previous exclusive end.
   A frame offset works without a time anchor and requires no rounding.
3. With `timing: embedded`, each segment without an explicit position
   requires the timestamp of its first file. A top-level `start` supplies
   the first position and time.
4. A later absolute start requires a known time for frame zero. Count
   elapsed seconds in UTC from that origin, multiply by the effective
   sample rate and round to the nearest frame, ties to even. The placed
   time is the origin plus the integer offset divided by the rate.
5. Preserve the given order and reject overlaps after placement. Each
   segment occupies the half-open interval from its offset up to its offset
   plus the file length. If supplied, `nframes` must be at least the last
   exclusive end. Otherwise that end determines the length.

For example, the following recording uses the first file of each trigger
to place that segment. The recorder keeps a fixed offset all year.

```{literalinclude} ../tests/sidecars/valid/embedded.sound.yaml
:language: yaml
```

### Gaps and fill

In a recording, gaps count toward duration and frame indices. A nonempty read crossing a
gap fails unless a fill value is supplied. Fill applies to all channels
and leaves recorded coverage unchanged. Its units are those of the ordinary
read, before calibration. An integer read requires a finite, integral value
in range. For floating reads, finite values must not overflow the output
type. NaN and infinity are allowed for floating reads.

```{literalinclude} ../tests/sidecars/valid/segmented.sound.yaml
:language: yaml
```

With 2,000 frames per file the second file begins at frame 3,000. The
recording spans 5,000 frames. Reads return zeros for frames 2,000 through
2,999. Recorded coverage is `[0, 2000)` and `[3000, 5000)`.

## Channel descriptions and calibration

When supplied, `channels` must have one entry per output channel. Each is
a nonempty name string or a mapping with the following keys.

| Key | Type | Meaning |
|---|---|---|
| `name` | Nonempty string, required | Channel label |
| `scale` | Number or null | Physical value per unit of normalized amplitude |
| `unit` | String or null | Unit of the physical value |

Omitting either optional field leaves that part of the description
unknown. Supplying `channels` replaces the whole inherited description
for every segment. A name alone therefore clears inherited calibration.
The declaration asserts that one calibration applies throughout. It does
not change any stored samples.

A sequence without `channels` uses `ch0`, `ch1`, etc. with no scale or unit.
Calibration of a microphone used to record a stimulus does not establish
the pressure produced by a playback system.

For recordings without this override, corresponding scales and units must agree exactly
across segments, including missing values. Use the first segment's names.
When inherited names collide within a stack, the library assigns `ch0`,
`ch1`, etc. in order and keeps the calibration at each position.

Ordinary reads leave calibration unapplied. A calibrated read requires
floating amplitudes and, for each selected channel, a nonblank unit and a
finite nonzero scale that remains finite and nonzero in the output type.
A description can be incomplete or unusable for calibrated reads.

```text
physical value = normalized amplitude × scale
```

For signed PCM with B bits, the normalized amplitude is the signed code
divided by 2 raised to the power B − 1. Subtract 128 first for unsigned
8-bit PCM. Floating audio supplies the amplitude directly. A negative
scale reverses polarity. For example, an amplitude of 0.5 and a scale
of −0.0011 Pa give −0.00055 Pa. Apply the scale once, after gap filling,
without clipping or converting units.

## Recording metadata

For recordings, start with the first file’s metadata. For sequences,
start with an empty mapping. Each key
in `metadata` replaces that entire entry, including the whole `location`
mapping if supplied. All entries are optional. Null is invalid here.

| Key | Type | Meaning |
|---|---|---|
| `recordist` | String | Person or group who made the recording |
| `description` | String | Description of the recording |
| `location` | Mapping | Recording site, as defined below |
| `recorder` | String | Recording device |
| `microphones` | Sequence of strings | Microphone descriptions |
| `technique` | String | Recording technique |
| `notes` | String | Additional observations |
| `copyright` | String | Rights statement |

### Location

All four keys are optional. The reader checks their types. It does not
verify geographic ranges or infer a geodetic or vertical datum.

| Key | Type | Meaning |
|---|---|---|
| `description` | String | Site name or description |
| `latitude` | Number | Decimal degrees, positive north |
| `longitude` | Number | Decimal degrees, positive east |
| `elevation` | Number | Metres |

### User metadata

`usermetadata` accepts arbitrary string keys and nested values from the
YAML subset above, including null. A nonempty mapping is stored as the
recording's `usermetadata` metadata entry. These values have no effect on
sample interpretation. Use this mapping for project-specific fields.

For example, a multiline note belongs in a string field. The key `comment`
is a suggestion and has no special meaning.

```yaml
usermetadata:
  comment: |
    Rain stopped at 04:15.
    The recorder stayed in place until sunrise.
```

The text survives a save even if the writer changes the YAML string style.

## Validation

1. Check encoding and YAML syntax, including scalar types and unique keys.
2. Check the version, required entries, field types and constraints.
   Reject unknown keys in every structured mapping. In Python,
   `load_sidecar` performs these first two steps without opening audio.
3. Open the referenced audio to check file availability, timestamps,
   alignment, channel counts, representations, fill and compatibility.
   In Python, use `open_sound` on the sidecar for this step. Calibration
   requirements for selected channels apply when requesting calibrated reads.

For example, this document is invalid. A reader must reject it even if
one of the two rates happens to match the WAV header.

```{literalinclude} ../tests/sidecars/invalid/duplicate.sound.yaml
:language: yaml
```

## Format history

**1** is the initial format. It defines explicit file lists, channel stacks,
timed segments, recording and sequence timelines, calibration and metadata
overrides. The sequence fields were added during development of version 1.
Earlier development builds reject the new keys.
