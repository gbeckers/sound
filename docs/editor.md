# Describing a recording

Audio files do not say everything about a recording, and some of what they say
is wrong. A long recording is cut into several files. The clock of the
recorder was not set. The sample rate in the header is the nominal one, not the
one you measured. The files do not know which microphone was on which channel,
or where you were.

A **sidecar** is a small text file that says these things. It lies next to the
audio files and its name ends in `.sound.yaml`. The audio files themselves are
never changed. Everything in `sound` that opens a recording reads its sidecar:
the browser, the explorer and `open_sound` in Python.

The **sidecar editor** makes and changes sidecars, so that you do not have to
write them by hand. It is the Sidecar tab of the [explorer](explorer.md), and
a program of its own.

## Starting it

In the explorer, select audio files or a sidecar and look at the **Sidecar**
tab; see [Making one recording of several files](explorer.md#making-one-recording-of-several-files).

On its own:

```
sound-editor
sound-editor night.sound.yaml
sound-editor night.wav
```

With an audio file it starts a new sidecar for that file. **File ▸ Open
sidecar…** (Ctrl+O) opens another one, **File ▸ New** (Ctrl+N) starts an empty
one.

![The sidecar editor](images/editor.png)

*The sidecar of a night that the recorder cut into six files. The upper half
says which files the recording is made of; the lower half, here on its Metadata
tab, what there is to say about it.*

## Which sidecar belongs to which file

- A sidecar named after one audio file belongs to it: `night.sound.yaml` to
  `night.wav`. It is used whenever `night.wav` is opened.
- A sidecar of several files has a name of its own. To see those files as one
  recording you open the sidecar, not one of the files.

## The files: segments

The upper half lists the **segments** of the recording, in the order of time.
A segment is a stretch that was recorded without a break. Mostly it is one
file. If the recorder wrote a file for each microphone, a segment is several
files that were recorded at the same time, and their channels are stacked:
those of the first file come first.

| Column | What it says |
|---|---|
| Segment / file | The file, or the number of files stacked with the files under it |
| Start | A start time that you gave this segment; double-click to type one |
| Duration, Channels | Of the file |
| Time in file | When the file says it started; `none` if it does not say |

The buttons under the list:

| Button | What it does |
|---|---|
| Add files… | Adds audio files, each as a segment of its own |
| Remove | Takes the selected segments out of the recording (the files stay on disk) |
| Move up, Move down | Moves the selected segment earlier or later |
| Stack as channels | Makes one segment of the selected ones, their files recorded at the same time |
| Unstack | Makes a segment of each file of the selected segments |
| Sort by name | Orders the segments by file name, `rec2` before `rec10` |
| Sort by time in file | Orders them by the time that their first file says it started |

All files of a segment must have the same length, and all segments the same
number of channels.

### Where the segments are in time

**Segments follow** says how the segments lie in time:

- **One directly after the other.** Each segment begins where the one before
  ended. This is right for a recorder that cuts one long recording into files.
- **By the time in each file (gaps allowed).** Each segment begins when its
  first file says it started. This is for recorders that record now and then,
  such as triggered recorders, where time passed between the files.

A segment with a **Start** of its own begins there, whatever this setting
says. Type it as `2025-05-04T04:10:00`, or with an offset from UTC as
`2025-05-04T04:10:00+02:00`.

When there is time between segments, the recording has **gaps**: time in which
nothing was recorded. **Fill gaps with** says what is read there, for example
`0` or `nan`. If you leave it empty, reading in a gap is an error, which is
safest for analyses that should not take silence for sound.

## Overrides

What you fill in here replaces what the files say. Leave empty what the files
have right.

| Field | What it is |
|---|---|
| Sample rate (Hz) | The real sample rate, if you measured it. The clocks of recorders are a little off, which matters when you compare long recordings of several recorders. May be a fraction, such as `47998.7` |
| Start of recording | When the first sample was recorded, as `2025-05-03T04:12:10` or with fractions of a second and an offset from UTC: `2025-05-03T04:12:10.250+02:00` |
| Time zone | The zone in which times without an offset are meant, in the files and in this sidecar; for example `Europe/Amsterdam`. Empty means UTC |

Recorders mostly write their time without a zone. Give the zone that the clock
of the recorder was set to, and times are shown and compared rightly.

## Channels

A row for each channel of the recording:

| Column | What it is |
|---|---|
| Name | For example `left`, or the microphone. Without a name a channel is called `ch0`, `ch1`, … or what the recorder called its track |
| Scale | What a full-scale sample is worth, in the unit |
| Unit | What was measured, for example `Pa` |

Scale and unit are for calibrated recordings. With them the browser gives
levels as sound pressure levels (dB re 20 µPa for `Pa`) rather than relative to
full scale; see [Calibrated channels](browser.md#calibrated-channels). Leave
them empty if you did not calibrate.

## Metadata

Who recorded, with what, and where. All of it is optional, and none of it
changes how the recording is read. Several microphones are separated with
commas. Latitude and longitude are in degrees, north and east positive, and
elevation is in metres.

When you save a selection as a new audio file from the browser, this
description goes into that file.

**Your own fields** takes anything else, as lines of `name: value`:

```yaml
experiment: playback-07
trial: 3
```

## Checking and saving

The line at the bottom always says what the sidecar amounts to:

```
✓ 6 segments · 13:02:51.275 · 2 channels · 44,100 Hz · starts 2013-09-02 16:47:13-06:00
```

or, in red, what is wrong with it, for example that a file cannot be found or
that two files of a segment differ in length. A sidecar that is not right
cannot be saved.

**Inspect result** (Ctrl+I; in the explorer **Sidecar ▸ Inspect unsaved
result**) shows the recording that the sidecar describes in the
[inspector](inspector.md), before you save.

**Save** (Ctrl+S) writes the sidecar. For a new one the editor asks where, and
proposes a name: that of the file for a sidecar of one file, and for several
files one made of the first and the last, such as
`LS_50249-LS_50254.sound.yaml`. **Save as…** writes it under another name. In the sidecar the audio files are named relative to where the
sidecar is, so a folder with recordings and sidecars can be moved or copied as
a whole.

## What a sidecar looks like

A sidecar is text (YAML) that you can read, and change in any text editor:

```yaml
sound: 1
segments:
- LS_50249.WAV
- LS_50250.WAV
- LS_50251.WAV
start: '2013-09-02T16:47:13'
timezone: America/Costa_Rica
metadata:
  recordist: Gabriël Beckers
  recorder: Olympus LS-5
  location:
    description: Costa Rica, Rara Avis, Dante trail
    latitude: 10.28
    longitude: -84.0447
```

If you write comments in a sidecar, or order it in your own way, the editor
keeps them when it saves: it only rewrites the entries that changed.

Everything that a sidecar can hold is in the
[design document](design-proposal.md). In Python, `write_sidecar` makes one;
see [Reading recordings in Python](library.md).
