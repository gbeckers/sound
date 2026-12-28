# Sound annotation file format

**Version 1** · This document defines how to store points and intervals on
the timeline of a recording or playback sequence. For Python examples, see
[working with annotations](reading-waveform.md#annotations).

An annotation file can describe one event or a collection of related events.
This example marks an onset at frame 48,000. It leaves the choice of sound open.

```{literalinclude} ../tests/annotations/valid/minimal.annot.json
:language: json
```

For work you want to revisit or share, include the source and its layout.
They let a reader check that the annotations still refer to the intended
frames and channels.

## File conventions and version

Append `.annot.json` to the complete name of the audio file or
[sidecar](sidecar-format.md). An optional variant distinguishes independent
annotation sets. A variant contains one or more ASCII letters, digits,
underscores or hyphens.

| Source | Variant | Conventional filename |
| --- | --- | --- |
| `night.wav` | None | `night.wav.annot.json` |
| `night.sound.yaml` | None | `night.sound.yaml.annot.json` |
| `night.sound.yaml` | `joan` | `night.sound.yaml.joan.annot.json` |

These names help applications find files. Only the contents establish a
source association. Custom names and separate directories are allowed.

- Store one JSON object in UTF-8. Writers omit the byte order mark (BOM).
  Readers accept an initial UTF-8 BOM. LF and CRLF line endings are allowed.
- Object keys are case-sensitive strings and must be unique at every depth,
  including in application data. Compare keys after decoding JSON escapes.
  Object key order and whitespace have no meaning. The Python writer puts
  each annotation on one line to make changes easy to review.
- Numbers must be finite. For integer fields use decimal integers without a
  fraction or exponent. Booleans and numeric strings are distinct from numbers.
  Preserve integer frame values exactly, including values above 2⁵³.
- `version` is the integer `1`. Values such as `1.0`, `"1"`, `true` and
  `"1.1.2"` are invalid. The annotation format has its own version,
  independent of the sidecar format and the library release. Readers must
  reject unsupported versions. Editors must preserve the format version.

## Document fields

| Key | Type | When omitted |
| --- | --- | --- |
| `format` | String `"sound-annotations"` | Required |
| `version` | Integer `1` | Required |
| `source` | Relative path string | Unbound if `layout` is also absent |
| `layout` | [Layout object](#source-and-layout) | Unbound if `source` is also absent |
| `annotations` | Array of annotation objects in document order | Empty array |
| `usermetadata` | Object | No user properties |
| `extensions` | Object of named objects | No application data |

Readers must reject unknown keys in the document and in each annotation,
even when the value is null. Use [user metadata and extensions](#user-metadata-and-extensions)
for additional information. Use `null` only where allowed. A document may contain no annotations.
Writers should include `annotations` even when empty. An editor preserves
the order of entries unless the user or application deliberately changes it.

## Annotating a recording

This example describes a stereo file containing a song. The syllable marked
`A` occupies the second channel. At 48,000 Hz it starts one second into the
recording, lasts 100 ms and covers 3,000 to 6,000 Hz.

```{literalinclude} ../tests/annotations/valid/night.wav.annot.json
:language: json
```

### Annotation fields

| Key | Type | When omitted |
| --- | --- | --- |
| `id` | Nonempty string, unique in the document | Required |
| `start_frame` | Nonnegative integer | Required |
| `stop_frame` | Integer greater than `start_frame`, or null for a point | Required |
| `low`, `high` | Numbers or null, interpreted together | All frequencies |
| `channel` | Nonnegative integer or null | All channels |
| `label` | String | Empty string |
| `note` | String, may contain line breaks | Empty string |
| `level` | String, for example `song` or `syllable` | Empty string |
| `parent` | String naming another annotation in this document | No parent |
| `flags` | Array of nonempty strings without whitespace | Empty array |
| `annotator` | String identifying a person or agent | Empty string |
| `usermetadata` | Object | No user properties |
| `extensions` | Object of named objects | No application data |

### Time, frequency and channel coordinates

All coordinates refer to the **arranged sound**. Frame zero is the beginning
of the timeline, including any leading gap or silence. The frame count
continues across file boundaries. Channels are numbered from zero in their
arranged order.

- An interval covers `[start_frame, stop_frame)`. It includes the start and
  excludes the stop. Equal endpoints are invalid. Intervals may overlap.
- A point has `"stop_frame": null` and no duration. Omitting `stop_frame`
  is an error. A point can mark the final boundary at `nframes`.
- Where dimensions are known, both endpoints must be at most `nframes`
  and a specified channel must be less than the total channel count.
  An annotation may lie in or span a recording gap or sequence silence.
- With `channel` absent or null the annotation applies to all channels.
  With both frequency bounds absent or null it covers all frequencies.
  Otherwise both must be numbers with `0 <= low < high <= 0.5`.

At the effective sample rate *r* in Hz, divide a frame position by *r* to
obtain elapsed seconds. Multiply each frequency bound by *r* to obtain Hz.
The bounds are fractions of the sample rate, so `0.5` is the Nyquist
frequency. A rate correction changes these conversions. It may also change
the layout if timestamps determine segment offsets.

### Identity and relationships

Each annotation must include a nonempty ID. A reader must reject a missing
ID. The Python constructor generates an ID when creating a new annotation
without one. Treat IDs as opaque, case-sensitive strings. Preserve them across edits,
reordering and saves. An ID is local to one document. To reference an
annotation from a research dataset, retain the document identity as well.

Each annotation can name one parent by ID. An empty string means no parent.
Forward references are allowed. A parent must exist in the same document.
Self-references and cycles are invalid. Levels are free text. The format
imposes no ordering of levels, temporal containment or matching of channels
between a parent and a child.

Use single-line strings without leading or trailing whitespace for `id`,
`level`, `parent` and `annotator`. Flags form a set.
Repeated flags have the same meaning as one occurrence, and writers may
remove duplicates and sort them.

## Source and layout

A **bound** document includes both `source` and `layout`. An **unbound**
document omits both. A reader must reject a document containing just one.
Reading the document requires no access to the named files.

`source` names the audio file or sidecar used to open the sound. All paths,
including those in `layout.files`, are relative to the **annotation file's
directory**. Use forward slashes, including on Windows. Absolute paths,
drive-qualified paths and backslashes are invalid. For example, an
annotation in `notes/` can name `../audio/night.sound.yaml` and
`../audio/night.wav`. Recalculate the relative paths when saving the
document in another directory. On Windows, the document and all referenced
files must be on the same drive or share for relative paths to work.

The layout records the resolved arrangement when the annotations were
associated with the sound. All fields in the following table are required.
Only the listed keys are allowed in layout, file and segment objects.

| Key | Meaning |
| --- | --- |
| `kind` | `"recording"` for missing audio between segments or `"sequence"` for digital silence |
| `nframes` | Nonnegative integer length of the entire timeline, including trailing gaps or silence |
| `files` | Nonempty array of unique audio files, each used at least once |
| `files[].path` | Relative path to an audio file |
| `files[].nframes` | Nonnegative integer frame count of this file |
| `files[].nchannels` | Positive integer channel count of this file |
| `segments` | Nonempty array of placements in timeline order |
| `segments[].offset` | Nonnegative integer frame position of the start of the segment |
| `segments[].files` | Nonempty array of zero-based integer indices into `files`, in channel order |

Each distinct path appears once in the file list. Resolve relative paths
before comparing them. A segment stacks the listed files simultaneously,
retaining each file's internal channel order. All files in the segment must
have the same frame count. Their channel counts add up to the channel count
of the sound, which must be the same for every segment.

The end of a segment is its offset plus its frame count. Each subsequent
offset must be at least the preceding end. The final end must be at most
`layout.nframes`. These rules concern the underlying audio segments.
Annotations themselves may overlap freely.

### Repeated stimuli

The following document goes with this [playback sequence](sidecar-format.md#recordings-and-playback-sequences).
Assume both mono files have 12,000 frames.

```{literalinclude} ../tests/sidecars/valid/sequence.sound.yaml
:language: yaml
```

```{literalinclude} ../tests/annotations/valid/sequence.sound.yaml.annot.json
:language: json
```

File index 0 occurs twice. At 48,000 Hz, `t2` marks the second presentation
of the standard from 1.5 to 1.75 seconds. It has no effect on the first
presentation or on annotations of `standard.wav` itself. The point `p3`
marks the onset of the deviant at 2.5 seconds.

### Checking compatibility

Compare the saved layout with the layout resolved from the open sound.
Compare kind, total length and the ordered placements. For each placement
compare its offset and the ordered file paths and dimensions after looking
up the indices. Equivalent numbering of the file list makes no difference.

| Source path | Layout | Result |
| --- | --- | --- |
| Same | Same | `match` |
| Different | Same | `compatible` |
| Same | Different | `changed` |
| Different | Different | `different` |
| Absent | Absent | `unbound` |

Validation accepts matching and compatible layouts and rejects changed or
different layouts. For an unbound document only coordinate bounds can be
checked against the open sound. Validation never changes the association or
moves annotations. Reassociation is an explicit operation that preserves
coordinates and requires the caller to check their meaning.

A change to a channel name, calibration or recording date is compatible if
the arrangement stays the same. Swapping two equally long files changes
the layout. Replacing the samples at the same path without changing the
dimensions is undetectable by this check. Layout compatibility alone cannot
establish that earlier measurements are still valid.

## User metadata and extensions

Both the document and each annotation may have their own `usermetadata`
and `extensions`. Neither inherits values from the other or from the sidecar.

- `usermetadata` maps user-defined strings to JSON values, including arrays,
  objects and null. Use it for information such as an animal identifier.
- `extensions` maps application names to JSON objects. Each name must contain
  at least one non-whitespace character. The application defines the meaning
  and version of its object. Other applications must preserve its contents.

Editors must preserve user properties and application data when saving
unrelated edits. An editor may change formatting and key order and omit
empty optional fields. Changes to a method or its settings belong in the
application's own extension.

For example, [Soundlab](https://github.com/gbeckers/soundexplorer/blob/main/soundlab/docs/boundaries.md) records boundary estimates
and review decisions under `extensions.soundlab`. When
[Notelab imports intervals](https://github.com/gbeckers/notelab/blob/main/docs/projects.md#importing-annotation-files-from-sound),
it records the original annotation IDs in the note set's provenance.
Keep the source document for its hierarchy and extensions.

### Raven selection tables

The Python Raven importer stores additional columns under the annotation's
`extensions.raven.columns` object. For example, a column named `id` can
hold the original selection identifier without replacing the annotation ID.

```json
{
  "raven": {
    "columns": {"id": "007", "Scientific name": "Parus major"}
  }
}
```

The example shows the value of `extensions`. Column names and cell values
are strings. The exporter checks this extension when writing a table.
Column names must be nonempty and distinct from the standard output
columns. Names and values must fit in one tab-separated cell.
Other extensions remain in the annotation document.

## Validation examples

1. Check encoding, JSON syntax, unique keys, format and version. The two
   stops below give different meanings to the same entry. Reject the file.

   ```{literalinclude} ../tests/annotations/invalid/duplicate.annot.json
   :language: json
   ```

2. Check field types, coordinates, ID uniqueness and parent links.
   Here each annotation is an ancestor of itself.

   ```{literalinclude} ../tests/annotations/invalid/cycle.annot.json
   :language: json
   ```

3. Check layout structure and bounds. These placements overlap by ten frames.

   ```{literalinclude} ../tests/annotations/invalid/overlap.annot.json
   :language: json
   ```

4. When a sound is available, check compatibility. In Python,
   `read_annotation_file(path)` performs the offline checks.
   `read_annotation_file(path, sound=snd)` also performs this last step.

## Format history

**1** is the initial format. It defines point and interval annotations,
persistent IDs, parent relationships, source layouts, user metadata and
application extensions.
