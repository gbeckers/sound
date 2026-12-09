# Using the sound lab

The sound lab is the [explorer](explorer.md) and its [browser](browser.md)
with tools for bioacoustics added: at present an **annotation mode** for
marking many sounds quickly and exactly, in which the edges of each sound are
found in the sound itself. Everything the explorer and the browser do, the
lab does in the same way; this page is about what it adds.

The lab is in development. What it finds and the settings it finds it with
can change from one version to the next. Each annotation keeps all that its
edges were found with, so that what was done stays known.

## Starting it

```
soundlab [FOLDER or FILE]
```

or `python -m soundlab`. It opens as the explorer does: a folder of
recordings on the left, and the one you choose on the right. Without a
folder, the one that was open last time is shown again. The lab's tools are
in the **Annotate** menu, and its settings in the **Annotation** section at
the end of the settings panel (the **Settings** button, or Ctrl+,).

From Python, `soundlab.lab.LabBrowserWindow` is the browser of one recording
with the same tools.

## Annotation mode

For marking many parts of a recording, such as each syllable of a bird's
song, choose **Annotate ▸ Annotation mode** (Ctrl+M). Then:

1. **Draw a rough box** around a sound with Shift and drag, in the
   spectrogram of the channel where it is clearest. Leave a little room
   before and after it. The lab finds where the sound starts and stops in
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
[the library](library.md#annotations). Started as `soundlab --annotator NAME`,
the lab starts in annotation mode and writes that name with each annotation;
`--variant NAME` keeps them in a file of their own,
`<stem>.<NAME>.annot.json`, apart from those of others.

## How edges are found

The **Annotation** section of the settings panel sets how the edges of a sound are found in a box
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

## In Python

What the annotation mode does to find edges is available without a window:
`from soundlab import snap, split, SnapSettings`. See
[Reading recordings in Python](library.md#annotations) and the
[reference](api.md#finding-edges).
