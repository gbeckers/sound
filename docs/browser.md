# Using the sound browser

The browser shows a recording as an oscillogram and a spectrogram that you can
zoom, select in and listen to. It opens recordings of any length at once,
because it only reads what is needed for the pixels on screen.

- [Starting it](#starting-it)
- [What you see](#what-you-see)
- [Moving and zooming](#moving-and-zooming)
- [Selecting](#selecting)
- [Playing](#playing)
- [Saving a selection](#saving-a-selection)
- [Annotations](#annotations)
- [Channels](#channels)
- [Settings](#settings)
- [All gestures and keys](#all-gestures-and-keys)

## Starting it

```
sound-browser [FILE]
python -m soundgui browse [FILE]
```

`FILE` is an audio file or a sidecar (`.yaml`) that describes a recording of
several files. Without one, open a file with **File ▸ Open…** (Ctrl+O) or drop
it on the window.

From Python, for example in a Jupyter notebook, any recording that you have
opened can be looked at with its `browse` method:

```python
from sound import open_sound

s = open_sound("recording.wav")
s.browse()
```

This also works for a recording that you have put together in Python from
several files. `from soundgui import browse` gives the same as a function,
which also takes the path of a file: `browse("recording.wav")`.

In Jupyter and IPython the window stays open while you go on working in the
notebook. In a script, `browse` waits until you close the window. The window
reads from the recording for as long as it is open, so close the window
before you close the recording. It opens on the computer that runs Python,
which is not your own if the notebook runs on a server.

The browser is also the **Browser** tab of the explorer (`sound-explorer`),
where it shows the recording that is selected in the list. It is the first
tab there, so a recording is shown as soon as you select it.

## What you see

![The browser showing an hour of a recording](images/browser-overview.png)

*A recording of an hour from the Costa Rican rainforest. The status line says
that this picture is a sample of the sound.*

From top to bottom:

- **The toolbar**: Play and Stop, the **Channel** button, and on the right the
  **Settings** button.
- **The oscillogram**: a narrow strip with the waveform. The number to its
  left is the level of the largest sample in view, in decibels relative to
  full scale. For a [calibrated channel](#calibrated-channels) it is the
  largest sample in its unit, such as `0.98 Pa`.
- **The spectrogram**: time runs from left to right, frequency from bottom
  (0) to top (half the sample rate), in kHz. The bar in the top-left corner
  shows how long a round stretch of time is at the current zoom.
- **The time axis**: time of day if the recording knows when it started,
  otherwise time since its beginning.
- **Details of the selection**: two or more lines that appear when something
  is selected (see [Selecting](#selecting)).
- **The status line**: where the pointer is (time and frequency), how much
  time is in view, and how the picture was made. It also says how much is
  selected if that is not written at the selection itself (see
  [Times and frequencies at the selection](#times-and-frequencies-at-the-selection)).

### How the picture is made

When you look at a long stretch, the browser does not read all of it. It reads
a sample of short windows for each pixel, shows a coarse picture at once and
then refines it while you leave the view alone. The status line says so:

- `sampled: 32 windows per pixel, 19 % of the sound` means the picture is an
  estimate. Short sounds can be missed; zoom in to be sure.
- `all of it read` means the picture is exact.
- `refining 40 %` means it is still improving.

A stretch in which nothing was recorded (a gap between files) is drawn in a
flat colour that no level has.

## Moving and zooming

Scrolling and dragging in the picture zoom and move in time only. The
frequencies have gestures of their own; see
[Zooming in frequency](#zooming-in-frequency).

| To | Do this |
|---|---|
| Zoom in or out at the pointer | Scroll up or down |
| Move earlier or later | Drag with the left button, or scroll sideways, or Shift + scroll |
| Move by a fifth of the view | Left and Right arrow keys |
| Zoom in or out at the centre | Up and Down arrow keys, or `+` and `-`, or **View ▸ Zoom in / Zoom out** |
| Show the whole recording | Home, or **View ▸ Whole recording** (Ctrl+0) |
| Zoom to what is selected | Enter, or **View ▸ Zoom to selection** (Ctrl+E) |

Zooming with the scroll wheel keeps the moment under the pointer where it is,
so point at what you want to see and scroll. Zooming in stops when a pixel is
four samples wide.

The arrow keys, Home, Enter and Escape act on the picture when it has the
keyboard focus; click in it once if they do not respond.

### Zooming in frequency

At first the frequency axis shows everything from 0 to half the sample rate.
To look at a part of it:

| To | Do this |
|---|---|
| Zoom in or out at the pointer | Ctrl + scroll in a spectrogram, or scroll on the frequency axis (the numbers at the left) |
| Move to higher or lower frequencies | Drag the frequency axis up or down, or Page Up and Page Down |
| Zoom in or out at the centre | Ctrl + Up and Ctrl + Down |
| Zoom to the selected time and frequencies | Shift + Enter, or **View ▸ Zoom to selection, also in frequency** (Ctrl+Shift+E) |
| Show all frequencies again | Double-click the frequency axis, or **View ▸ All frequencies** (Ctrl+Shift+0) |

- The frequencies stay as you set them while you zoom and move in time, and
  also when you open another recording, so that you can look at the same band
  in one recording after another.
- All channels show the same frequencies.
- Zooming in does not make the picture sharper than its windows allow: for
  more detail in frequency choose a longer **Window** or more **Zero padding**
  in the settings.
- With **Levels** on **Follow the view**, the brightest colour is the highest
  level among the frequencies shown. Zooming in on a band of soft sound
  therefore brings it out, also if there is loud sound elsewhere.
- What is played does not depend on the frequencies shown. To hear a band
  alone, select it.

### If you are used to pyqtgraph

- Dragging with the left button moves the view, as there, but only in time.
- The scroll wheel zooms, as there, but only in time; with Ctrl it zooms in
  frequency.
- The right mouse button does nothing: there is no right-drag zoom and no
  context menu. Use the scroll wheel or the keys.
- There is no "auto range" button; press Home.
- Dragging the frequency axis moves the frequencies; it does not stretch
  them. Scroll on it to zoom.

## Selecting

A selection is a stretch of time, with or without a band of frequencies. It is
drawn as a rectangle in the spectrogram and as a coloured stretch in the
oscillogram.

| To select | Do this |
|---|---|
| A stretch of time and a band of frequencies | Shift + drag in the spectrogram |
| A stretch of time, all frequencies | Ctrl + drag anywhere, or Shift + drag in the oscillogram |
| Nothing (let go of the selection) | Escape, or Shift + click, or Ctrl + click |

On a Mac, Ctrl is the Command key.

![A selection of time and frequencies](images/browser-selection.png)

*A minute of the same recording, with a few calls selected between 9.5 and
15.5 kHz. The small squares mark the sides that can be dragged; the lines under
the picture describe the selection.*

### Changing a selection

You do not have to draw a selection again to correct it.

- Move the pointer onto a side of the rectangle. It turns into a resize arrow,
  and dragging moves that side. No key is needed.
- A corner moves two sides at once.
- The small squares mark the sides. You can take hold of a side anywhere
  along it, not only at the square.
- In the oscillogram, the left and right ends of the selection can be dragged
  in the same way.
- Dragging the top or bottom of a selection of all frequencies turns it into a
  band.
- Dragging a side past the opposite one turns the selection over; it does not
  disappear.

Away from the sides, dragging still moves the view.

### Times and frequencies at the selection

In the spectrogram, small labels at the sides of the selection say what it
covers:

- when it begins, at its left side, and when it ends, at its right side;
- how long it is, above it;
- its highest and lowest frequency, at its top and bottom, if you selected a
  band of frequencies. For a band that is too flat for two labels, one label
  gives both.

The labels stand outside the selection where there is room, so that they do
not cover what you selected, and move inside or to another side near the edges
of the picture. A label for which there is no free place is left out, and so
is the time of a side that is out of view. They follow while you drag. With
several channels shown they are in the channel you last clicked in.

They can be turned off in the settings (**Selection labels**), for instance if
you find them in the way; the same is said in the lines under the picture.

### Details of the selection

Under the picture, the first line says where the selection begins and ends,
how long it is, which samples (frames) it covers, and the band of frequencies
if there is one. The next line gives measurements:

- **Peak frequency**: where the spectrum is highest within the selected band.
- **Level**: the mean level within the selected band.
- **Largest sample**: the largest sample in the selected time, at any
  frequency.

Levels are in decibels relative to a sine as large as the recording can hold.
For a [calibrated channel](#calibrated-channels) the level is of what was
measured and says what it is relative to, such as `67.3 dB re 20 µPa`, and
the largest sample is given in the unit of the channel.
For a long selection the measurements are made from a sample of it; the line
then ends with `estimated from … % of it`.

The text can be selected with the mouse and copied. The lines can be turned
off in the settings (**Selection details**).

## Playing

| To | Do this |
|---|---|
| Play, pause, go on | Space, or the Play button |
| Stop | The Stop button, or **Play ▸ Stop** |

- **What is played**: the selection if there is one. Otherwise playing starts
  at the left of the view and goes on to the end of the recording, or until
  you stop it.
- **Which frequencies**: if the selection has a band of frequencies, only that
  band is played, so that a soft sound is not drowned by what is above and
  below it. Turn off **Selected band only** in the settings to hear
  everything.
- **Which channel**: one channel is played, or two in stereo. With one
  channel shown it is that one; with several, see [Channels](#channels).
- A line moves through the picture at the place that is heard. When it
  reaches the right side, the view moves on to what comes next, like turning a
  page, so that you can keep watching while you listen at any zoom. If you
  move the view away from the line yourself, it stays where you put it; bring
  the line back into view and it is followed again.

To hear sounds that are too high for the ear, such as bats, set **Speed** in
the settings to a fraction. Slower is also lower: at 1/8 everything is three
octaves down. A new speed counts from the next time that playing starts.
**Gain** makes soft recordings louder.

## Saving a selection

**File ▸ Save selection as…** (Ctrl+Shift+S) writes what is selected to a new
WAVE file. The recording itself is never changed.

- **What is written**: the selected time, of all channels and of all
  frequencies. A band of frequencies in the selection is not cut out: the
  file holds the sound as it was recorded.
- **How**: the samples are copied as they are in the recording, in the same
  format (for instance 24-bit), so nothing is lost and nothing is converted.
- **The name** that is proposed is that of the recording with the time at
  which the selection starts, for instance `night_041210.wav`.
- **What the file knows**: when it starts, to the sample, if the recording
  knows that; the names of the channels; the description, recordist, notes,
  copyright and location of the recording; and which part of which files it
  was made from. Other programs can read this too (it is a Broadcast Wave
  file with an iXML chunk).
- **A sidecar next to it**, with the same name and `.sound.yaml`, is written
  if there is something that a WAVE file cannot say, such as the time zone,
  the unit of a channel, or the microphones. Keep the two together. Without
  anything of the kind there is only the WAVE file.
- **Gaps**: if nothing was recorded in a part of the selection, you are asked
  whether to write silence there.

A long selection takes a moment; a window shows how far it is and has a
**Stop** button, which leaves nothing behind. When the file is there, the
status line says so. In the explorer the new file appears in the list if it
is in the folder that is shown.

To make one file of a recording that consists of several, select all of it,
or use `Sound.write` in Python (see
[Reading recordings in Python](library.md)).

## Annotations

An annotation marks a stretch of a recording that you want to find again or
count: a time, optionally between two frequencies, with a label and a note.

To make one, select what you want to mark and choose **File ▸ Annotate
selection…** (Ctrl+L), or press the right mouse button in the picture and
choose it there. Give it a label, such as `song`, and if you like a note. The
labels you used before in the recording are offered, so that the same thing
gets the same name.

![Two annotations in the spectrogram](images/browser-annotations.png)

*Two annotations in the minute shown before.*

Annotations are drawn in the spectrogram as dashed outlines with their label.
Point at one and press the right mouse button to **select** what it marks,
for instance to listen to it or measure it, to **edit** its label and note,
or to **remove** it. To change the time or the frequencies of one, select it,
change the selection, annotate that, and remove the old one. They can be
hidden in the settings (**Annotations**).

They are saved at once, in a file beside the recording: `night.annot.json`
for `night.wav` or `night.sound.yaml`. It is JSON text, one annotation per
line, so that it can be read and compared, and kept in git:

```
{
 "format": "sound-annotations",
 "version": 1,
 "annotations": [
  {"start_frame": 481200, "stop_frame": 502800, "low": 0.0417, "high": 0.125, "label": "song", "note": "male, perched"}
 ]
}
```

Times are in samples (frames) from the start of the recording, and
frequencies are fractions of the sample rate, so `0.125` at 48 kHz is 6 kHz.
They are not in seconds and hertz because a sidecar can correct the sample
rate of a recording, and what you marked should stay where it is in the sound
when that happens. [Reading recordings in Python](library.md) shows how to
get them in seconds, hertz and time of day, as a table that pandas or R takes.
Keys that you add to the file or to an annotation yourself are kept.

To use the annotations in Raven (Raven Pro or Raven Lite), choose **File ▸
Export annotations for Raven…**. It writes a selection table,
`night.Table.1.selections.txt`, in seconds and hertz, that Raven opens on the
recording; the label is in its **Label** column and the note in **Note**.
The table is a copy for Raven: the annotations file stays what the browser
reads and writes, so export again after you change annotations.

Raven reads the audio files themselves and knows nothing of a sidecar. The
table is therefore written by the sample rate that the files state, also when
the sidecar corrects it, so that the selections are in the right place in
Raven. For the same reason, time between the files of a recording in which
nothing was recorded is not counted.

Annotations made with **Annotate selection…** are of all channels; those
made in annotation mode (below) are of one. They belong to the recording as
it is put together: if you later add a file before the others in its sidecar,
they are no longer in the right place.

### Annotation mode

For marking many parts of a recording, such as each syllable of a bird's
song, choose **Annotate ▸ Annotation mode** (Ctrl+M). Then:

1. **Draw a rough box** around a sound with Shift and drag, in the
   spectrogram of the channel where it is clearest. Leave a little room
   before and after it. The browser finds where the sound starts and stops in
   that band and channel: the box you drew stays dotted, and the selection
   shows the edges found. The status line says if the box cut the sound off.
2. **Give it a label** by typing a letter or digit, and **flags** with Shift
   and a letter (see below).
3. **Keep it** with Enter. If the edges found are wrong, drag them first;
   the annotation then says its edges were placed by hand.

Tab keeps the box and places a box of the same size, band and channel right
after it, for the next sound. Move it over the sound, or press Enter to look
in it as it is, and Enter again to keep it. A run of like sounds, such as the
elements of a trill, needs one box: Ctrl+R splits it into each of them.
Where it would split is shown before you press it, in cyan, whenever it would
make more than one, and the status line says how many ("Ctrl+R would make
6"); so too for a song chosen while syllables are marked. Ctrl+Shift+R (or
**Annotate ▸ Preview split**) turns this off and on.

How edges are found can be changed for each recording, and for a single box,
in the **Annotation** section of the [settings](#how-edges-are-found): a
higher threshold for a noisy recording, splitting at dips for one fast
trill. A box being made is looked in again at once when one is changed, so
that you see what it does, and where Ctrl+R would split it moves with them. When the background is taken from noise you
marked, the status line says which.

Annotations are of a **level**: songs (Ctrl+1), syllables (Ctrl+2) or noise
(Ctrl+3). A syllable is kept as a part of the song it lies in. A box of noise
is kept as drawn; the background level in it is then used to find the edges
of boxes that have no room around them.

Below the picture, a **strip** shows the first annotation of each label at
the level that is marked, with how often the label is used. All are drawn to
one scale of time and of frequency, so that a sound that is higher, lower,
shorter or longer than another looks so. Compare a new sound with them
before you give it a label; the label you are about to give is outlined, and
a click on one chooses that annotation.

Songs are drawn as a bar along the top of the spectrogram, with their label,
over a light band; a focal song in orange. Noise is hatched. A box whose
edges were placed by hand is orange, and flags are marked by their letter at
the bottom of a box. **Annotate ▸ Show songs**, **Show syllables** and **Show
noise** hide or show each level.

Click an annotation to **choose** it: a label or flag typed then is its own,
its edges can be dragged, Delete removes it, and Space plays it, in its band
and channel. Shift+Enter **looks in it again**: it becomes a box being made,
with room around it, and its edges are found with the settings as they are
now, which can then be changed while you watch, or split with Ctrl+R. Of
what is found in the room, only what overlaps the annotation is taken, not
the sounds next to it. Enter keeps it in place of the annotation, with its
label, flags and note; Esc leaves the annotation as it was. `[` and `]` choose the one before and after. Ctrl+Z takes back
any change to the annotations, and Ctrl+Shift+Z makes it again.

| Key | In annotation mode |
|---|---|
| Shift + drag | A rough box, looked in at once |
| Enter | Keep the box (a box placed with Tab: look in it first) |
| Shift + Enter | Look again in the annotation chosen, with the settings as they are now |
| Tab | Keep it, and place the next |
| Esc | Let go of the box or the annotation chosen |
| A letter or digit | The label of the box, or of the annotation chosen, and of those that follow |
| Shift + O, B, L, S, G, Z | Flags: overlapped, uncertain-boundary, uncertain-label, shifted, graded, buzz |
| Shift + T, I, W, C, N, F | Flags: uncertain-type, incomplete, other-bird?, continuous, window, focal |
| Ctrl + 1, 2, 3 | Mark songs, syllables, noise |
| Ctrl + R | Split the box into each sound in it |
| Ctrl + Shift + R | Show where Ctrl+R would split, or stop showing it |
| `[` and `]` | Choose the annotation before or after, of the level marked |
| Delete | Remove the annotation chosen |
| Ctrl + Z, Ctrl + Shift + Z | Undo, redo |

Each annotation is written with its level, the song it is a part of, its
flags, how its edges were placed, with which settings, in which rough box,
and against which level of background (in dB, and whether it came from the
margins of the box or from which noise marked), so that its edges can be
found again exactly, even after that noise is moved or removed; see
[the library](library.md#annotations). Started from the command line as
`sound-browser --annotator NAME`, the browser starts in annotation mode and
writes that name with each annotation; `--variant NAME` keeps them in a file
of their own, `<stem>.<NAME>.annot.json`, apart from those of others.

## Channels

The **Channel** button shows which channels you are looking at. Click it for a
menu:

- **All channels** shows every channel.
- Below it is each channel with a tick mark. Click a channel to add it or take
  it away; the menu stays open so that you can tick several. Click outside the
  menu to close it. The last tick cannot be removed.

With several channels shown:

- They are stacked, each with its own oscillogram and spectrogram and its name
  in the top-right corner. There is one time axis at the bottom.
- They are drawn to the same scale, in colour and in the height of the
  oscillogram, so that a sound that is louder in one channel looks louder
  there.
- A thin vertical line follows the pointer through all channels, to compare
  when something happens in each.
- A selection is the same in all channels. You can make it or change it in any
  of them.
- The details of the selection have one line of measurements for each channel,
  beginning with its name. Comparing the levels tells you in which channel a
  sound was louder.

![Two channels, one below the other](images/browser-channels.png)

*Both channels of the recording. The selection is in both, there is a line of
measurements for each, and `ch1` is highlighted: it is the one that is played.*

### Which channel is played

The channel you last clicked in is the one that is played. Its name in the
corner is highlighted. Any click with the left button counts, also the start
of a drag. Clicking in another channel while sound is playing switches to that
channel.

### Stereo

Tick **Stereo** in the settings to hear two channels at once, one in each ear.
It counts when more than one channel is shown:

- With two channels shown, both are played: the upper one on the left, the
  lower one on the right.
- With more than two, it is the channel you last clicked in and the one shown
  below it. If you clicked in the lowest one, it is that one and the one above
  it. The upper of the two is always on the left.
- Both names are highlighted, and say **left** and **right**.

To hear two channels that are not next to each other, show only those two.
With one channel shown, or with **Stereo** off, one channel is played and you
hear it on both sides. All of this can be changed while sound is playing.

Each spectrogram gets less height as you add channels, so with many channels
tick only the ones you want to compare.

## Settings

![The settings panel](images/browser-settings.png)

The **Settings** button (Ctrl+,) shows or hides a panel on the right. Settings
are kept between sessions. Each has a tooltip.

**Spectrogram**

- **Window**: samples in each window that a spectrum is taken of (256 to
  4096). More shows frequency more finely and time less finely.
- **Zero padding**: draws the spectrum more smoothly along frequency. It does
  not tell frequencies apart any better and takes more work.
- **Show**: what a pixel shows of the windows read for it. **Mean** shows the
  background; **Maximum** brings out short sounds, which is useful when zoomed
  far out.

**Colours**

- **Colormap**: the colours used.
- **Levels**: with **Follow the view**, the highest colour is the highest
  level in view, and **Range** sets how many decibels below it the lowest
  colour is. The same sound can then get another colour when you zoom or move.
  With **Fixed**, colours run from **Lowest** to **Highest** and mean the same
  level wherever you look, so that views can be compared. For
  [calibrated channels](#calibrated-channels) the fixed levels are set apart,
  as **Highest, calibrated** and **Lowest, calibrated**.

**Playing**

- **Speed**: from 2 × down to 1/32.
- **Gain**: how much louder sound is played than it was recorded. What gets
  louder than full scale is cut off, which you hear as distortion.
- **Selected band only**: see [Playing](#playing).
- **Stereo**: play two of the channels shown, left and right; see
  [Stereo](#stereo).

**Also show**

- **Scale bar**: the bar of a round duration in the top-left corner of the
  spectrogram.
- **Selection labels**: see
  [Times and frequencies at the selection](#times-and-frequencies-at-the-selection).
- **Selection details**: see [Details of the selection](#details-of-the-selection).
- **Annotations**: see [Annotations](#annotations).
- **Pointer guides**: two lines that cross where the pointer is in the
  spectrogram, with the frequency and the level there written beside it, for
  example `3.42 kHz · -41.7 dB`. With several channels shown, the line of the
  time goes through all of them and the level is that of the channel you
  point in.

![Guides at the pointer](images/browser-guides.png)

*The guides on the loud band at 6 kHz.*

  The level is in decibels relative to a sine as large as the recording can
  hold, as the colours are. It is the level of the pixel under the pointer:
  of one frequency band of the spectrogram, over the time that the pixel
  stands for. So it depends on the **Window** setting, and on **Show**:
  the mean or the highest of what was read for that pixel. A pure
  tone reads as its own level. When the status line says that the picture is
  a sample of the sound, zoom in until all of it is read before you rely on
  the number.

  For a [calibrated channel](#calibrated-channels) the level is that of what
  was measured, and the label says what it is relative to:
  `3.42 kHz · 67.3 dB re 20 µPa`.

### How edges are found

The **Annotation** section sets how the edges of a sound are found in a box
drawn in [annotation mode](#annotation-mode), and how Ctrl+R splits a run.
Every recording has its own noise and background, so these settings are the
recording's: changed here, they are kept in its annotations file at once,
and the recording is opened with them the next time. Changing them is not
undone with Ctrl+Z. A recording without settings of its own uses the
defaults; the line at the top of the section says which are in use.

- **Threshold**: how far above the background a sound must rise to be found.
  Raise it in a noisy recording, so that noise is not taken for sound.
- **Shortest gap**: sounds closer together than this are one. Lower it to
  split a fast trill; raise it to keep a sound that flickers in noise whole.
- **Shortest sound**: what is shorter is not a sound, such as a click.
- **Split at dips**: split a sound where its level dips this many dB below the
  sound on both sides, even if it does not fall to the background there, as
  between the elements of a fast trill whose gaps are filled with echo. The
  parts then meet at the bottom of the dip. A gap that **Shortest gap** would
  join is split too, if it is that deep. **Off** at the lowest value.
- **Cut echo**: end a sound where it has fallen this many dB below its own
  peak, which cuts off a tail of echo. **Off** at the lowest value.
- **Advanced**: the **Window** and **Step** of the spectrum the level is
  taken from, the **Smoothing** of the level, and how much of each end of a
  box is taken for the background (**Background from**), unless noise has
  been marked: then the nearest noise marked is.

**Only for this box** gives the box being made settings of its own, for a
sound unlike the rest of the recording, such as one trill that needs
splitting at dips. Changes then apply to that box alone: they are kept with
its annotation, and the recording keeps its settings. The next box has the
recording's settings again; unticking it looks in the box with them too.

The line under the settings says what the **background** of the box being
made was taken from: the nearest stretch marked as noise, in the box's band
and channel, or else the margins of the box. Mark a stretch of noise where
sounds follow each other too closely to leave the margins quiet.

**Use defaults** lets the recording go back to the defaults, and keeps no
settings in its file. **Make default** makes the settings shown the defaults,
for recordings that have none of their own; the defaults are kept between
sessions. Each annotation keeps all the settings its edges were found with,
whatever they are changed to later.

### Calibrated channels

The sidecar of a recording can say what the samples of a channel stand for,
with a `scale` and a `unit`: a sample as large as the recording can hold is
`scale` of `unit`.

```yaml
channels:
  - name: mic
    scale: 2.0
    unit: Pa
```

For such a channel the browser shows what was measured instead of how much of
the recorder's range was used:

- **Levels**, at the guides and of a selection, are in decibels relative to
  20 µPa if the unit is `Pa`, which is the reference for sound in air, and
  relative to 1 of the unit otherwise. A hydrophone channel whose scale is
  stated in `µPa` so reads in dB re 1 µPa, the reference for sound in water.
  What a level is relative to is written after it. The references are
  effective (RMS) values: a sine with an amplitude of 1 Pa reads 91 dB re
  20 µPa.
- **The largest sample**, beside the oscillogram and of a selection, is given
  in the unit. Beside the oscillogram there is little room: a number too long
  for it, with several channels shown, gives way to decibels relative to full
  scale.
- **Colours and oscillograms** of channels that are shown together are to one
  scale of what was measured: the same colour is the same sound level, also
  when one microphone was recorded with more gain than the other. Channels
  that are not calibrated, or are relative to something else, keep a scale of
  their own.

## All gestures and keys

**Mouse**

| Gesture | What it does |
|---|---|
| Scroll | Zoom in or out at the pointer |
| Scroll sideways, or Shift + scroll | Move earlier or later |
| Drag | Move earlier or later |
| Ctrl + scroll, or scroll on the frequency axis | Zoom in or out in frequency at the pointer |
| Drag the frequency axis | Move to higher or lower frequencies |
| Double-click the frequency axis | All frequencies |
| Right button | Annotate the selection; on an annotation, select what it marks, edit its label and note, or remove it |
| Drag a side or corner of the selection | Change the selection |
| Shift + drag in a spectrogram | Select time and frequencies |
| Shift + drag in an oscillogram | Select time |
| Ctrl + drag | Select time |
| Shift + click, Ctrl + click | Let go of the selection |
| Click in a channel | Make it the channel that is played (with **Stereo**: it and the one below it) |

**Keys**

| Key | What it does |
|---|---|
| Space | Play, pause, go on |
| Left, Right | Move by a fifth of the view |
| Up, `+` | Zoom in |
| Down, `-` | Zoom out |
| Home, Ctrl+0 | Whole recording |
| Enter, Ctrl+E | Zoom to the selection |
| Shift + Enter, Ctrl+Shift+E | Zoom to the selection, also in frequency |
| Ctrl + Up, Ctrl + Down | Zoom in or out in frequency |
| Page Up, Page Down | Move to higher or lower frequencies |
| Ctrl+Shift+0 | All frequencies |
| Escape | Let go of the selection |
| Ctrl+, | Show or hide the settings |
| Ctrl+O | Open a file |
| Ctrl+Shift+S | Save the selection as a new file |
| Ctrl+L | Annotate the selection |
