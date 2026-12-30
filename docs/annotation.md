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
