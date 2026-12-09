# sound

A Python library for scientists and nature recordists who work with audio
recordings: one standard way to read them and what is known about them,
however long they are and however they are stored.

A night in the forest is easily ten hours and ten gigabytes, often cut into
several files by the recorder. `sound` treats such a recording as one thing.
It reads only the part you ask for, so a recording of a night opens as quickly
as one of a second, and nothing is converted, copied or cached on the way.
What the audio files leave out or get wrong (the true sample rate, when the
recording started, what each channel measured) is said in a small text file
next to them, a sidecar.

:::{note}
`sound` is in an early stage. It is in daily use by the author, but names,
file formats and behaviour can still change between versions. Audio files are
never modified: everything `sound` writes goes into small text files next to
them.
:::

`sound` has no windows. To look at recordings and listen to them, to browse
folders of them, and to describe them without writing Python, there is
[soundexplorer](https://github.com/gbeckers/soundexplorer), a set of programs built on this library.

## Where to go

- New here: [Installing](installing.md), then
  [Reading recordings in Python](library.md).
- All classes and functions: the [reference](api.md).
- Which files can be read and how, and what to know about MP3 files:
  [How audio files are read](reading-files.md).
- Recordings of several files, wrong clocks, names of channels: sidecars, in
  [Reading recordings in Python](library.md) and, technically, in
  [the design document](design-proposal.md).

```{toctree}
:caption: Using it
:maxdepth: 2

installing
library
```

```{toctree}
:caption: Reference
:maxdepth: 2

api
reading-files
design-proposal
```
