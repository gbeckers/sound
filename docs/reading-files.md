# How audio files are read

`sound` reads uncompressed WAVE files directly. Other formats are read through
[libsndfile](https://libsndfile.github.io/libsndfile/) via `soundfile`.
For supported MP3 layouts without a stored frame count, it first supplies
that count to the decoder. This page explains the reader paths and their
implications for positions and durations.

Source files are opened read-only. Requested windows are decoded on demand,
but opening a file can also read metadata, scan MP3 frame headers, or probe
decoded data to determine a usable length. Opening does not always have
constant cost with respect to file size.

## Uncompressed WAVE

The native reader handles WAVE files with PCM or floating-point samples,
including the large variants RF64 and BW64. In such a file every frame takes
the same number of bytes, so that the place of any frame follows from its
number. `sound` reads the header and the metadata chunks (`bext`, `iXML` and
others) once, and after that goes straight to the bytes of the frames that are
asked for. The byte position can be calculated directly, without decoding
all the preceding samples; actual read time still depends on storage.

An interrupted recording can have inconsistent header lengths, for example
after a recorder loses power. Where the WAVE parser can identify the available
data, it warns and uses the readable extent. This is not a general repair
guarantee for damaged files.

libsndfile is not used for these files.

## Other formats

Any file that is not uncompressed WAVE is handed to libsndfile, through the
[`soundfile`](https://python-soundfile.readthedocs.io) package, which is
installed with `sound`. It covers FLAC, Ogg, AIFF,
WAVE files with compressed samples, and MP3 when supported by the backend.
Which formats there are exactly depends on the libsndfile that `soundfile`
finds on your computer.

Whichever way a file is read, it is the same kind of object in Python, and the
programs treat it the same. `AudioFile.encoding` says what a file contains
(`"WAVE/PCM_24"`, `"FLAC/PCM_16"`, `"MP3/MPEG_LAYER_III"`), and
`AudioFile.sources` says where its sample rate came from: `"fmt"` for a WAVE
file that `sound` read itself, `"sndfile"` for one read through libsndfile.

FLAC is lossless for the PCM samples it encodes. Converting a source to a
different sample representation before FLAC encoding can still change its
values. Reader selection does not define the library's amplitude convention:
both paths follow the [shared sample conversion rules](library.md#reading).

## MP3

MP3 is lossy, and reported durations and sample positions also depend on
decoder handling of frame counts and padding. It should not be treated as
a preservation format for exact sample values or positions. Collections such
as [xeno-canto](https://xeno-canto.org) include MP3 recordings, so `sound`
supports reading them while retaining these limitations.

### Files that do not say how long they are

An MP3 stream contains MPEG frames with their own headers. The scanner used
here counts 1152 audio frames per MPEG frame, or 576 at low sample rates.
A Xing or Info tag can provide the stream's frame count, but it may be absent.

Without that tag, a decoder that wants to know the length without walking
through the whole file can only guess: the size of the file, divided by the
bitrate of the first frame. The libsndfile behavior addressed by this reader
uses such an estimate. It can go wrong in two ways.

**Too long.** The size of the file includes tags with the name of the species,
the recordist and so on, and those are counted as sound. If the bitrate
varies and the recording starts quietly, with a low bitrate, the guess can be
far off. Reading up to the reported end can then fail because those frames
are not there.

**Too short.** If the bitrate varies and the recording starts loudly, the
first frame has a high bitrate and the guess is too low. libsndfile does not
read beyond the length that it reports, so the end of the recording cannot be
reached through that reader, without an indication that it is missing.

### Reported observations

A reported survey examined 1318 MP3 files from xeno-canto.
Of these, 725 lacked a Xing or Info tag. Estimated lengths were too long for
714: usually by a fraction of a second, for 39 by more than a second, and for
one by six and a half minutes. The remaining 11 estimates were too short,
omitting between 0.3 and 26 seconds; the worst lost more than a third of the
recording.

These are retained observations from that collection, not prevalence estimates
for other collections or guarantees about current decoder versions. The
dataset identifiers, backend version, and reproduction procedure are not
recorded here, so this page alone does not provide a reproducible validation
record.

### What `sound` does

When an MP3 file is opened, `sound` walks along its frames. Each frame starts
with a header used to determine its length, so counting requires no sample
decoding. This scan adds startup work proportional to the frame count.
If the file has no Xing or Info tag and its layout passes the scanner's checks,
`sound` then gives libsndfile the file with one frame added in front that
holds the number of frames it counted. The reader uses that view if the
decoder's reported format and length pass additional checks.

The frame is added in memory, in what libsndfile is given to read. The file on
disk is not changed, and no modified copy is written to disk.

`sound` leaves a file as it is when it is not sure of it: when the file has
such a tag already, or when it is not a plain row of frames between tags (for
instance because it is damaged in the middle). For those files, and for
other MPEG files where libsndfile reports more frames than it can give, `sound`
probes for the decodable end and lowers an excessive reported length.
This cannot make arbitrary damaged files readable. A file whose length was
guessed too short can remain too short.

For the reported 1318-file collection, the survey also reported that
all 725 untagged files acquired exact lengths and could be read to the end;
the other files were read as before. One file contained no decodable MP3 audio:
opening it succeeded, but reading failed. This result is specific to that
reported exercise, not a guarantee for every file accepted by the backend.

### What this means for frame numbers

The decoder behavior documented for this implementation trims 529 leading
audio frames when a Xing or Info tag is present, but retains them without
one. Adding the synthetic tag can therefore change the decoded origin by
529 frames, about 0.012 seconds at 44.1 kHz. This applies when the synthetic
view is accepted; unsupported layouts are left to the original decoder path.

For those files, a position in `sound` can be 529 audio frames lower than in
a program that decodes the unmodified stream without trimming. Do not assume
sample positions agree across MP3 decoders; compare their delay and padding
handling when importing annotations or aligning recordings.

Files with a tag written by the LAME encoder also say how much silence the
encoder itself added at the start and at the end, and that is left out too.
The returned audio frame count may therefore be lower than the MPEG frame
count multiplied by the number of audio frames per MPEG frame.

### In Python

Nothing has to be asked for; {func}`~sound.open_sound` and
{class}`~sound.AudioFile` do this by themselves.

```python
from sound import open_sound

with open_sound("XC859013.mp3") as snd:
    print(snd.duration)       # the length reported by this reader
    samples = snd.read_frames()   # all of it
```

The code is in `sound.audiofile._mp3` (counting frames, and the file with the
added frame) and `sound.audiofile._audioreaderlibsndfile` (reading through
libsndfile, and finding the end of the data).
