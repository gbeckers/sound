# Using the inspector

The inspector lists everything that is known about an audio file or a
recording: how long it is, when it started, its channels, what the recorder
wrote into it, and where each of these comes from. Use it to find out what a
recorder stores in its files, or why a recording has the start time it has.

It is the Info tab of the [explorer](explorer.md), and a program of its own.

## Starting it

```
sound-inspector
sound-inspector night.wav
sound-inspector night.sound.yaml
```

**File ▸ Open…** (Ctrl+O) opens another file or sidecar, and you can drop one
on the window. **File ▸ Reload** (F5) reads it again.

The same list comes as text in a terminal, without a window:

```
python -m sound info night.wav
```

![The inspector showing one audio file](images/inspector.png)

*One file of an Olympus recorder, with everything opened. The start of the
recording comes from the `olym` chunk, which this recorder writes.*

## What it lists

The list has sections. The first ones are open, the others open when you click
the arrow in front of them.

**Recording** is the recording as `sound` reads it: duration, frames,
channels, sample rate, start and end. Where it matters, a value says where it
comes from: `(from bext)` after a start time that the file holds in its `bext`
chunk, `(from sidecar)` after one that a sidecar gives. A sample rate that a
sidecar corrects says what the header of the file says.

**Channels** names each channel, with its scale and unit if it has them.

**Metadata** is the description: recordist, recorder, location, notes. It
comes from the sidecar, and otherwise from what the file itself holds.

**Sidecar**, the first row, names the sidecar that was used, if there is one.

**Warnings** appears when something was found that is not as it should be,
and says what.

**File**, for an audio file, is the file itself: where it is, its size, how
the samples are stored, and what the recorder embedded. The source of each
piece is in square brackets. For a WAVE file every chunk is listed under
**RIFF chunks** with all its fields, also chunks that `sound` makes no further
use of.

**Parts**, for a recording of several files, lists each segment with the frame
at which it begins, and under it the same as above for each file.

## Finding something

Type in the field above the list to see only the rows in which the property or
the value holds that text, for example `rate`, `bext` or `2013`. The sections
in which something was found open by themselves.

**View ▸ Expand all** opens everything; **Collapse to sections** goes back to
how the list started.

## Copying

Select rows (Shift + click and Ctrl + click select several) and choose
**Edit ▸ Copy selected rows** (Ctrl+C) to put them on the clipboard as text.
**Copy everything as text** (Ctrl+Shift+C) copies the whole list, which is
handy for notes, or to send along when you ask a question about a file.

## From here to the sidecar

If a value is wrong, the start time for example, you correct it in a sidecar
and not in the file. **File ▸ Edit sidecar…** (Ctrl+E) opens the
[sidecar editor](editor.md) on the sidecar of what is shown, or on a new one
if it has none.
