# Using the explorer

The explorer shows a folder of recordings. On the left is a list of the audio
files in it; on the right is what you select there, in three tabs: its sound,
what is known about it, and its description.

It is the program to start with when you come home with a card full of files.

## Starting it

```
sound-explorer
sound-explorer ~/recordings/rara_avis_2013
```

Without a folder it shows the one that was open last time. **File ▸ Open
folder…** (Ctrl+O) chooses another, and you can also drop a folder on the
window. Dropping a file shows its folder with that file selected.

![The explorer with a recording of a night selected](images/explorer-overview.png)

*A night in the Costa Rican rainforest that the recorder cut into six files.
The first row is a sidecar that describes them as one recording of thirteen
hours; it is selected, and the Browser tab shows its first two hours.*

## The list

The list holds only what the explorer can do something with: folders, audio
files and sidecars. Other files, and files and folders whose names begin with a
dot, are left out. A folder is read when you open it.

A **sidecar** is a small text file that describes a recording: which audio
files it is made of, and what the files do not say or say wrongly. Its name
ends in `.sound.yaml`. See [Describing a recording](editor.md).

Next to each file is what it holds:

| Column | What it says |
|---|---|
| Duration, Channels, Sample rate | Of an audio file as it is, of a sidecar the whole recording that it describes |
| Start | When the recording began, if the file knows |
| Sidecar | For an audio file, the sidecars in the same folder that use it; for a sidecar, how many files it describes |

These columns are filled in a moment after the list appears, file by file, so
that a folder of thousands of files can be used at once. A file that cannot be
read says so in red; rest the pointer on it to see why.

**File ▸ Reload** (F5) reads the folder again, after you added or removed files
outside the explorer.

In the picture above the six audio files all say that they started on
2 August at 21:46: the clock of the recorder was wrong, and it wrote the start
of the first file into all of them. The sidecar gives the real start, and the
row of the sidecar shows it.

## The three tabs

What you select in the list is shown in the tab that is in front. A tab is only
filled when you look at it, so selecting a file is quick whichever tab is in
front.

**Browser** shows the sound, as oscillogram and spectrogram. Everything in
[Using the sound browser](browser.md) works here too: moving and zooming,
selecting, playing, saving a selection, annotating. Select a sidecar to look at
a recording of several files as one.

**Info** lists everything that is known about the file or sidecar; see
[Using the inspector](inspector.md). **Edit ▸ Copy selected info rows**
(Ctrl+C) and **Copy all info as text** (Ctrl+Shift+C) put it on the clipboard.

![The Info tab](images/explorer-info.png)

**Sidecar** is where you describe a recording; it is the
[sidecar editor](editor.md). What it shows depends on what is selected:

| Selected | The Sidecar tab shows |
|---|---|
| A sidecar | That sidecar, to change |
| An audio file that has a sidecar of its own (`night.sound.yaml` for `night.wav`) | That sidecar |
| An audio file without one | A new sidecar for that file, not saved yet |
| Several audio files | A new sidecar that makes them one recording |

The title of the tab gets a star while there are changes that are not saved.
**Sidecar ▸ Save** (Ctrl+S) writes them; the list then shows the sidecar, and
the Browser tab shows the recording as it is described now. If you select
something else while there are unsaved changes, the explorer asks first.

## Making one recording of several files

Recorders cut long recordings into files, and some write a file for each
microphone. To describe such files as one recording:

1. Select them in the list: click the first and Shift + click the last, or
   Ctrl + click one by one.
2. Look at the **Sidecar** tab. The files are arranged already: files that were
   recorded at the same time are stacked as channels of one segment, and the
   segments follow each other in the order of their names.
3. Change what is not right (see [Describing a recording](editor.md)), and
   save. The explorer proposes a name made of the first and the last file, such
   as `LS_50249-LS_50254.sound.yaml`.

Files count as recorded at the same time when they are in the same folder,
start at the same moment, and have the same length and sample rate. Files that
do not say when they started are never stacked; you can do that yourself with
**Stack as channels** in the editor.

### Whole folders

Some recorders make a folder for every take. Select the folders, or folders
and files together, and choose **New recording from selection** in the menu of
the right mouse button, or in the **Sidecar** menu (Ctrl+Shift+N). All audio
files in those folders, and in folders within them, are arranged in the same
way.

![Six folders of a recorder made into one recording](images/explorer-new-recording.png)

*Six takes of a recorder that writes a folder for each take, with a file for
each of its six tracks. Together they are one recording of six segments and six
channels. The line at the bottom says what it amounts to; nothing is written
until you save.*

If the selection holds more than 200 audio files the explorer asks whether you
mean it.

## What is written, and where

The explorer never changes an audio file. It writes:

- sidecars, when you save them in the Sidecar tab;
- annotations (`.annot.json`) and tables for Raven, from the Browser tab; see
  [Annotations](browser.md#annotations);
- new audio files, when you save a selection in the Browser tab.

All of these go next to the recording unless you choose another place.
