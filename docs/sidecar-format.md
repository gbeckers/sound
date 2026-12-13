# Sound sidecar file format

**Version 1** · This document defines the file format and the recording it
describes. For Python examples, see [Reading recordings in Python](library.md).

A sidecar describes one recording. It lists the audio files, places them in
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
Mapping order has no meaning. Sequence order matters. Keys must be unique,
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
| `segments` | Nonempty sequence | Required |
| `timing` | `contiguous` or `embedded` | `contiguous` |
| `samplerate` | Finite positive number in Hz or null | Use the file rates |
| `start` | Date and time string or null | Use the first segment's start rule |
| `timezone` | String or null | UTC |
| `fill` | Number or null | Fail reads that touch a gap |
| `channels` | Sequence or null | Inherit channel descriptions |
| `metadata` | Mapping | Keep metadata from the first file |
| `usermetadata` | Mapping | No additional user entries |

## Files, segments and channels

Each item in `segments` gives one interval of simultaneous audio. List
segments in time order. Each item takes one of three forms.

| Form | Meaning |
|---|---|
| `a.wav` | All channels of one file |
| `[a.wav, b.wav]` | All channels of A followed by all channels of B, simultaneous |
| `{files: [a.wav, b.wav], start: "2025-05-03T04:00:00Z"}` | A segment with its own start. Only `files` is required. It accepts either of the first two forms. A null `start` counts as omitted. |

Each file name is a nonempty string. Lists of files must be nonempty.
Resolve relative paths against the sidecar's directory, including paths
containing `..`. Use forward slashes for portability. Absolute paths depend
on the host system. Each name identifies one audio file. Readers do not
expand wildcards or apply other sidecars recursively.

Within a segment, frame zero of every file is aligned. Files must have
the same effective sample rate, frame count and recorded frame ranges.
Only the first file supplies the segment timestamp. Other timestamps do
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

1. Place the first segment at frame zero. Its absolute time is the top-level
   `start` or the first segment's `start`. Giving both is an error. If
   neither is set, use the time embedded in the first file when available.
2. For each later segment use its explicit `start` if present. Otherwise,
   with `timing: contiguous`, start at the previous segment's exclusive end,
   ignoring embedded timestamps.
3. With `timing: embedded`, every segment lacking an explicit start must
   have a timestamp in its first file, including the first segment.
4. A later absolute start requires a known first start. Compute the offset
   from the first start, counting elapsed seconds in UTC. Multiply by the
   effective sample rate and round to the nearest frame, ties to even.
   The placed time is the first start plus this integer offset divided by
   the rate. Rounding each segment against the same origin avoids drift.
5. Reject overlaps after rounding. A positive separation creates a gap.
   Readers must preserve the given order.

For example, the following recording uses the first file of each trigger
to place that segment. The recorder keeps a fixed offset all year.

```{literalinclude} ../tests/sidecars/valid/embedded.sound.yaml
:language: yaml
```

### Gaps and fill

Gaps count toward duration and frame indices. A nonempty read crossing a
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

Without this override, corresponding scales and units must agree exactly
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

Start with the metadata of the first file of the first segment. Each key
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
timed segments, calibration and metadata overrides.
