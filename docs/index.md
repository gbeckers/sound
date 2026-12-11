# sound

A Python library for scientists and nature recordists working with audio recordings.

Field or lab recording sessions can easily be hours or days long and recording devices often save them as multiple audio 
files. `sound` treats chunked or segmented recordings as one object and enables easy and efficient reading of 
potentially very long recordings. In addition, `sound` enables the use of metadata that audio files do not support but 
that may be important for scientific work, such as floating-point sampling rates for precise timing, calibrated sound 
levels, location data, and arbitrary notes.  `sound` never changes your original recordings, as it only adds information 
in separate files that provide context that audio files can't provide. With scientific use in mind, metadata information 
is always written in text-based sidecar files that can easily be inspected by hand without specialized tools or 
knowledge about formats that go beyond what is obvious from the files themselves. This helps keeping data future-proof 
and allows for easy tracking of changes and versions in tools such as git.


`sound` is designed as a pure Python library and has only minimal dependencies. It provides a Python API and is intended 
for programmatic use, e.g. in other Python programs, from a Python command line interpreter, or a Jupyter notebook. It 
contains no graphical user interface (GUI) functionality. 

Looking for a program that lets you visually explore recordings and describe them without writing Python? Check out 
[soundexplorer](https://github.com/gbeckers/soundexplorer), which is built on `sound`.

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
  [the design document](design.md).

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
```

```{toctree}
:caption: For developers
:maxdepth: 2

design
```
