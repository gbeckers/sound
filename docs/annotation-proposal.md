# Proposal: structured annotation of song

Status: draft, 2026-11-23. Steps 1–4 of §7 are implemented: §2 and §3 in
`sound/_annotations.py` and `sound/_edges.py`, §4.1–4.3 in
`soundgui/_annotating.py`, §4.4 in `soundgui/_exemplars.py`, §4.5 in the
view. Where they differ from this text, the code is right. §4.6–4.7 are not
implemented.

Since 2026-11-24 the file is JSON, `<stem>.annot.json`, not CSV: one
annotation per line, `snap` as an object of all settings rather than
`key=value` text, and a header that keeps the recording's own snap settings
(see the `sound._annotations` docstring). Read `.annot.csv` below as
`.annot.json` and "columns" as "keys".

As built for §4.4–4.5: the exemplar is the *first* annotation of each label
in time; the frequency scale is the band all annotations of the level span
together, and the time scale makes the longest exemplar 160 px. Levels are
hidden from the Annotate menu, not the settings panel; song bars sit inside
the top of the spectrogram rather than above it.

The browser can already mark a stretch of a recording, between two
frequencies, with a label and a note, and keep it in `<stem>.annot.csv`. This
proposal extends that into a tool for annotating bird song at three levels
(bout, song, syllable) quickly and consistently. The first users are two
research assistants annotating about 1,500 xeno-canto recordings for the
synevo project, about 400 hours in total; the protocol they follow is
`synevo/docs/annotation_protocol_structure.md`. Their time is the budget, so
every feature below is judged by the seconds it saves per syllable, or by the
inconsistency it removes.

Nothing here is specific to birds except the defaults. The library side (§2,
§3) is plain numpy and should be useful for any segmented sound.

## 1. What exists and what is missing

| Exists | Missing |
|---|---|
| `Annotation(start, stop, low, high, channel, label, note, extra)` in frames and fractions of the sample rate | Any notion of level (bout / song / syllable) or of one annotation containing another |
| Other CSV columns are read and written back (`extra`) | Flags as a first-class field |
| Annotate selection (Ctrl+L), label combo of labels used before | Annotating in one keystroke, without a dialog |
| Select, edit label/note, remove | Changing the time or band of an annotation in place |
| Band-limited playback (`_player.band_filter`) | Playback of exactly one annotation's box |
| `channel` field in the model | The GUI always writes `channel = None` ("Annotations made here are of all channels") |
| Raven export | Raven import (the curators' Spectrolipi tables are Raven format) |
| Measurements of a selection (`_measure`) | Finding edges from the signal |

## 2. Model

### 2.1 New columns

Added as ordinary columns of `.annot.csv`. They become dataclass fields with
defaults, so files without them read as before and the order of `_COLUMNS`
only grows at the end.

| column | type | meaning |
|---|---|---|
| `id` | str | Stable id of the annotation within the file (short random or counter). Needed so that `parent` survives re-sorting and edits. Generated on write when empty. |
| `level` | str | Free text; the GUI knows `bout`, `song`, `syllable`. Empty = unstructured (today's annotations). |
| `parent` | str | `id` of the containing annotation, or empty. |
| `flags` | str | Space-separated tokens, e.g. `overlapped shifted`. Parsed to `frozenset[str]`. |
| `edges` | str | How the times were set: `snap`, `hand`, or `split`. Lets the analysis exclude or weigh hand-placed edges. |
| `snap` | str | Parameters of the snap that set the edges, as compact `key=value` pairs (§3.2), so every boundary can be recomputed. Empty for hand edges. |
| `annotator` | str | Who made it. Set from a setting, not typed per annotation. |

`level` is free text and is not an enum, so the library stays neutral; the
levels and their order (`song` contains `syllable`) are a GUI preset (§4.6).

### 2.2 Containment

- `parent` is set automatically: when an annotation of a level is made, its
  parent is the annotation of the level above whose time span contains its
  midpoint, in the same channel. If there is none, `parent` is empty and the
  GUI warns.
- Changing a song's edges does not move its syllables. When a syllable
  ends up outside its parent, the GUI shows it as a warning, not an error.
- Optional convenience: "fit to children" sets a song's start/stop to the
  first/last syllable plus a margin. This is how the focal song box gets
  accurate without anyone placing its edges.

### 2.3 Several annotators on one recording

Double annotation needs two independent files for the same recording. Add an
optional variant to the file name: `<stem>.<variant>.annot.csv`
(`annotations_path(recording, variant="hanna")`). The browser opens the
variant named in its settings; the default (no variant) behaves as today. An
annotator never sees the other variant unless they open it on purpose
(read-only overlay, a later nicety).

### 2.4 Raven import

`read_raven_selections(path, sound) -> list[Annotation]`, the inverse of
`write_raven_selections`: seconds/Hz to frames/fractions, `Channel` (1-based)
to `channel` (0-based), `Annotation`/`Label` to `label`, and every other column
into `extra`. This is how the focal song marked in Spectrolipi in phase 1
(`synevo/data/source/annotation/*.txt`) becomes the starting `song` annotation
with flag `focal`.

## 3. Finding edges (library, no Qt)

A new module `sound/_edges.py`. Pure functions on a `Sound` (or an array plus
sample rate), tested on synthetic tones and noise.

### 3.1 Band envelope

```python
band_envelope(sound, start, stop, low, high, channel,
              *, window=256, hop=32, smooth=0.002) -> (times, level_db)
```

The power in `[low, high]` per STFT column, in dB, smoothed over `smooth`
seconds. Using a spectrogram band sum rather than a time-domain band-pass
gives the same picture the annotator is looking at, and a sharper band edge.

### 3.2 Snap

```python
snap(sound, box, *, threshold_db=..., floor="margins",
     min_gap=0.005, min_duration=0.003, pad=...) -> Edges | None
```

- Takes the rough box from the annotator (time, band, channel).
- Noise floor: by default the median level of the box's own margins (the
  first and last 10% of its time, where the annotator left some room), or of
  a region marked as `noise` in the recording when one exists.
- Onset = first crossing of `floor + threshold_db`; offset = last crossing
  before the level stays below the threshold. Each crossing is refined by
  linear interpolation between columns, so precision is better than one hop.
- Returns `None` when nothing crosses; the GUI then keeps the rough box as a
  `hand` annotation and says so.
- Returns the parameters used, so they can be written into the `snap` column.

Offsets in reverberant recordings are unreliable by nature; the analysis is
expected to rely on onsets (inter-onset intervals). Snap therefore does
nothing clever about echo by default. One optional parameter,
`decay_db`, ends the syllable where the level has dropped `decay_db` below
the syllable's own peak rather than at the floor; that cuts most echo tails,
and the pilot will show whether it is needed.

### 3.3 Split

```python
split(sound, box, **snap_params) -> list[Edges]
```

The same crossings, but every stretch above threshold that is longer than
`min_duration` and separated by at least `min_gap` becomes its own element.
Used for trills (protocol §5.3).

### 3.4 Defaults

Defaults are chosen for birdsong at 44.1–48 kHz and are settings, not
constants: `threshold_db=12`, `min_gap=5 ms`, `min_duration=3 ms`,
`smooth=1 ms`, `window=128`, `hop=16`.

The window shortens every gap as found by up to about its own length, the
more the louder the sound, and `min_gap` is compared with the gap as found.
With the defaults, on synthetic 10 ms elements, a run splits at gaps from
about 8 ms when the sound is ~50 dB above the noise and from about 6 ms when
it is ~20 dB above it. Faster trills need either a smaller `min_gap` for that
box or a split rule on the depth of the dip between elements: `dip_db`
(written 2026-11-24) splits where the level dips that many dB below the
peaks on both sides even if it stays above the threshold, as when echo fills
the gaps; the parts meet at the bottom of the dip. The pilot will tune them; per-recording overrides are kept in
the `snap` column, so nothing is lost when defaults change.

## 4. GUI

All in the browser; no new window.

### 4.1 Annotation mode

A toggle (toolbar + `A`) that switches the mouse and keyboard to annotating:

- Shift+drag (time × band) draws a box, as today; on release it is snapped
  (§3.2) and shown as a *pending* box, with the snapped edges drawn solid and
  the rough box dashed.
- `Enter` accepts: the annotation is written with the current level, the
  current channel, the current label, and parent/annotator filled in. No
  dialog.
- `Esc` drops the pending box.
- Dragging an edge of the pending box, or of a selected annotation, moves that
  edge and sets `edges = hand`. This also fixes "to change the time of one,
  annotate again and remove the old one".

### 4.2 Keys

As built (step 3). Every letter and digit is a label, so the commands are on
other keys; the table in `docs/browser.md` is the user's version.

| Key | Action |
|---|---|
| `Ctrl+M` | Annotation mode on/off |
| `Ctrl+1` / `Ctrl+2` / `Ctrl+3` | Current level: song / syllable / noise region (preset, §4.6) |
| `Enter` | Accept pending box; a box placed with Tab is looked in first, and kept by a second Enter |
| `Tab` | Accept, then place a new pending box right after this one: same band and channel, the width of the rough box, starting where the one kept ends. It is looked in when it is moved or on Enter. |
| `Ctrl+R` | Split the pending box (its rough box) or the chosen annotation into a run of elements (§3.3), all with the current label |
| letter and digit keys | Set the label of the pending/chosen annotation, and of those that follow |
| `Shift` + a letter | Toggle a flag (`O` overlapped, `B` uncertain-boundary, `L` uncertain-label, `S` shifted, `G` graded, `Z` buzz, `T` uncertain-type, `I` incomplete, `W` other-bird?, `C` continuous, `N` window, `F` focal) |
| `Space` | Play the selection: for a chosen annotation its time span, filtered to its band, in its channel |
| `[` / `]` | Choose previous / next annotation of the current level |
| `Del` | Remove the chosen annotation |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / redo of any change to the annotations |
| `Esc` | Drop the pending box / let go of the chosen annotation |

Undo is needed now that edits are cheap; a simple stack of whole annotation
lists is enough (files are small).

### 4.3 Channel

- The current channel for new annotations is the one whose spectrogram the
  box is drawn in (with several channels shown), or a choice in the toolbar.
- Annotations are drawn only on their own channel's spectrogram, and dimmed
  on the others.
- The toolbar shows a per-channel band SNR estimate for the current box
  (peak in box vs floor), to help choose the channel. This reuses `_measure`.

### 4.4 Exemplar strip

A strip below the spectrogram with one small spectrogram thumbnail per label
used at the current level in this recording, in order of first use, with the
label and a count. Clicking a thumbnail selects that annotation; the
thumbnail of the current label is highlighted. This is the main help for
labelling consistently (protocol §5.4), so it should be there from the first
version. Thumbnails use the annotation's own band and channel and a fixed
frequency scale per recording, so pitch shifts are visible.

### 4.5 Drawing levels

- Bout-level songs: a thin bar above the spectrogram with the song-type label,
  plus a light band over the full height; the focal song highlighted.
- Syllables: boxes with the label inside; flags as small marks; `hand` edges
  drawn in a different colour from `snap` edges.
- A level can be hidden (settings), so the syllable view is not cluttered by
  song bars and vice versa.

### 4.6 Presets

A small TOML/YAML preset file (in the settings directory, or passed on the
command line) defines the levels, their keys, which levels contain which, the
flag table with keys, the label scheme per level (letters, digits), snap
defaults, and the annotator name. The synevo preset ships with synevo, not
with sound. This keeps the library free of birdsong vocabulary.

### 4.7 Queue and status

For working through a worklist:

- `soundgui browse --queue list.txt` opens recordings from a text/CSV file of
  paths in order, with `PageDown`/`PageUp` for next/previous.
- A `done` mark per recording (`Ctrl+D`), kept as a one-row annotation with
  level `status` (so it travels with the file, no extra state). The queue view
  shows done/started/untouched.
- Optional time log: when a recording is opened and marked done, written to
  `<queue>.log.csv` (recording, annotator, opened, done). This gives the
  time-per-recording figures the project needs without anyone keeping a diary.

## 5. Audio the annotations refer to

Annotations are in frames of the recording *as decoded*. For mp3 sources
that is not one fixed thing: a repaired or gapless-trimmed decode starts up
to ~529 samples earlier than a raw one (see synevo's `CLAUDE.md`, "Truncated
mp3 decodes"). To avoid ever having two frame counts for one annotation:

- synevo converts each source recording **once** to WAV (its repaired decode,
  all channels, native sample rate) and the annotators open those WAVs.
- The WAV carries the xeno-canto id and the source file's hash in a sidecar,
  so it is clear which decode the frames are of.

This is a synevo task, but it fixes a requirement for sound: nothing in the
annotation path may depend on how a compressed file happens to be decoded.

## 6. Out of scope here, done in synevo

- Building the per-annotator queues from the worklists and copying
  annotations into the curation repo (extends `sync_curation.py`).
- The agreement report for double-annotated recordings: onset matching within
  a tolerance (precision/recall/F1 of syllable onsets), boundary error
  distribution, and label agreement on matched syllables (adjusted Rand index,
  since letters are per recording and need no mapping); song-type agreement
  likewise at the bout level.
- Converting annotations into the analysis tables (syllable features,
  sequences).

## 7. Order of work

Each step is usable on its own, so the pilot can start before everything is
done.

1. **Model** (§2.1–2.3) and **Raven import** (§2.4), with tests. Small.
2. **Snap and split** (§3), with tests on synthetic signals. Small.
3. **Annotation mode**: pending box, accept, edit edges in place, channel,
   label/flag keys, `N`, `Space`, undo (§4.1–4.3). This is the bulk.
4. **Exemplar strip** (§4.4) and **level drawing** (§4.5).
   *Pilot can start here.*
5. **Presets** (§4.6), **queue and status, time log** (§4.7).
6. Refinements from the pilot: `decay_db`, overlay of another annotator's
   variant, defaults.

## 8. Open questions

- Should `parent` be by `id` (proposed) or implicit by time containment only?
  Ids are robust to overlapping songs and to edits; containment needs no
  extra column. Ids are proposed because a syllable that is slightly outside
  its song after an edit should not silently change parent.
- Is a per-annotator variant file (§2.3) better than one file with an
  `annotator` column? Separate files keep double annotation blind and avoid
  write conflicts in the shared repo; one file is simpler to analyse. The
  proposal is separate files plus the `annotator` column.
- Frequency in fractions of the sample rate stays as it is. Thumbnails and
  snap work in Hz internally.
