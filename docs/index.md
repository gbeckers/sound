# sound

Tools for scientists and nature recordists who work with audio recordings:
look at them, listen to them, describe them, and read them in Python, however
long they are.

A night in the forest is easily ten hours and ten gigabytes, often cut into
several files by the recorder. `sound` treats such a recording as one thing.
It reads only the part you ask for, so a recording of a night opens as quickly
as one of a second, and nothing is converted, copied or cached on the way.

![The browser showing an hour of a recording](images/browser-overview.png)

:::{note}
`sound` is in an early stage. The tools are in daily use by the author, but
names, file formats and behaviour can still change between versions. Audio
files are never modified: everything `sound` writes goes into small text files
next to them.
:::

## Where to go

- New here: [Installing](installing.md), then
  [Using the explorer](explorer.md) for a folder of recordings, or
  [Using the sound browser](browser.md) for one recording.
- Recordings of several files, wrong clocks, names of channels:
  [Describing a recording](editor.md).
- What is in a file: [Using the inspector](inspector.md).
- Analysing recordings in Python: [Reading recordings in Python](library.md)
  and the [reference](api.md).
- Which files can be read and how, and what to know about MP3 files:
  [How audio files are read](reading-files.md).

```{toctree}
:caption: Using it
:maxdepth: 2

installing
explorer
browser
editor
inspector
lab
library
```

```{toctree}
:caption: Reference
:maxdepth: 2

api
reading-files
design-proposal
```
