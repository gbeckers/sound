# sound

A Python library for scientists and nature recordists working with audio recordings.

Field or lab recording sessions can easily be hours or days long and are often saved as multiple audio files by 
recording hardware. `sound` treats chunked or segmented recordings as one object and enables easy and efficient reading 
of potentially very long recordings. In addition, `sound` enables the use of metadata that audio files do not support 
but that may be important for scientific work, such as floating-point sampling rates for precise timing, calibrated 
sound levels, location data, and arbitrary notes.

`sound` is designed as a pure Python library and has only minimal dependencies. It provides a Python API and is intended 
for programmatic use, e.g. in other Python programs, from a Python command line interpreter, or a Jupyter notebook. It 
contains no graphical user interface (GUI) functionality. Looking for a program that lets you visually explore 
recordings and describe them without writing Python? Have a look at 
[soundexplorer](https://github.com/gbeckers/soundexplorer), which is built on this library.

:::{note}
`sound` is in an early stage. It is in daily use by the author, but names,
file formats and behaviour can still change between versions. Audio files are
never modified: everything `sound` writes goes into small text files next to
them.
:::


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
