# How audio files are read

`sound` reads audio files in two ways. Uncompressed WAVE files it reads
itself. Everything else it leaves to
[libsndfile](https://libsndfile.github.io/libsndfile/), with one exception:
MP3 files that do not say how long they are get some help first. This page
describes what happens in each case, and what it means for the frame numbers
and durations that you get.

In all cases the file is opened for reading only, and only the part that you
ask for is read.

## Uncompressed WAVE

This is what recorders write: WAVE files with PCM or floating point samples,
including the large variants RF64 and BW64. In such a file every frame takes
the same number of bytes, so that the place of any frame follows from its
number. `sound` reads the header and the metadata chunks (`bext`, `iXML` and
others) once, and after that goes straight to the bytes of the frames that are
asked for. It makes no difference whether those are at the start of a file of
ten hours or at the end.

A file that was not closed properly, for instance because the recorder lost
power, has a header that says something else than what is in the file. `sound`
then goes by what is in the file, and reads the frames that are there.

Nothing else is needed for these files: the `sndfile` extra does not have to
be installed.

## Other formats

Any file that is not uncompressed WAVE is handed to libsndfile, through the
[`soundfile`](https://python-soundfile.readthedocs.io) package. That is the
`sndfile` extra; see [Installing](installing.md). It covers FLAC, Ogg, AIFF,
WAVE files with compressed samples, and, with libsndfile 1.1 or newer, MP3.
Which formats there are exactly depends on the libsndfile that `soundfile`
finds on your computer.

Whichever way a file is read, it is the same kind of object in Python, and the
programs treat it the same. `AudioFile.encoding` says what a file contains
(`"WAVE/PCM_24"`, `"FLAC/PCM_16"`, `"MP3/MPEG_LAYER_III"`), and
`AudioFile.sources` says where its sample rate came from: `"fmt"` for a WAVE
file that `sound` read itself, `"sndfile"` for one read through libsndfile.

FLAC is compressed without loss: the samples are exactly those of the WAVE
file that it was made from. That makes it a good choice when recordings have
to be smaller.

## MP3

MP3 is not a good format for measurements. Part of the sound is thrown away
when the file is made, and as described below, even the length of a recording
is not a simple matter. If you have the choice, use WAVE or FLAC. Often there
is no choice: much of what is shared, in collections such as
[xeno-canto](https://xeno-canto.org), is MP3. `sound` therefore tries to read
these files as well as they can be read.

### Files that do not say how long they are

An MP3 file has no header. It is a row of short frames, each with 1152 samples
per channel (576 at low sample rates), and each taking as many bytes as the
encoder gave it. Most encoders add one silent frame at the start that says how
many frames follow, in what is called a Xing or Info tag. Many files do not
have it. Of 1318 MP3 files taken from xeno-canto, 725 did not.

Without that tag, a decoder that wants to know the length without walking
through the whole file can only guess: the size of the file, divided by the
bitrate of the first frame. libsndfile does this. The guess goes wrong in two
ways.

**Too long.** The size of the file includes tags with the name of the species,
the recordist and so on, and those are counted as sound. If the bitrate
varies and the recording starts quietly, with a low bitrate, the guess can be
far off. Reading up to the reported end then fails, because the frames are
not there. This was so for 714 of the 725 files: usually by a fraction of a
second, for 39 files by more than a second, and for one by six and a half
minutes.

**Too short.** If the bitrate varies and the recording starts loudly, the
first frame has a high bitrate and the guess is too low. libsndfile does not
read beyond the length that it reports, so the end of the recording cannot be
reached, and nothing shows that it is missing. This was so for 11 of the 725
files, which lost between 0.3 and 26 seconds; for the worst of them that was
more than a third of the recording.

This is not particular to libsndfile. Other programs that guess the length in
the same way show a recording that stops early, or silence after its end.

### What `sound` does

When an MP3 file is opened, `sound` walks along its frames. Each frame starts
with four bytes that say how long it is, so this takes no decoding, and a few
milliseconds for an ordinary recording. If the file has no Xing or Info tag,
`sound` then gives libsndfile the file with one frame added in front that
holds the number of frames it counted. With that, libsndfile reports the right
length and reads all of it.

The frame is added in memory, in what libsndfile is given to read. The file on
disk is not changed, and no copy is made.

`sound` leaves a file as it is when it is not sure of it: when the file has
such a tag already, or when it is not a plain row of frames between tags (for
instance because it is damaged in the middle). For those files, and for
anything else where libsndfile reports more frames than it can give, `sound`
looks for the place where the data really ends and reports that as the length,
so that reading up to the end always works. In this case a file whose length
was guessed too short stays too short.

For the 1318 files mentioned above this means that all 725 without a tag now
have their exact length and can be read to the end, and that the other files
are read as before. One file of the 1318 contains nothing that can be decoded
as MP3; it opens, but reading it fails.

### What this means for frame numbers

MP3 decoding puts 529 frames of silence in front of the sound. A decoder that
finds a Xing or Info tag leaves those out; one that does not find it, does
not. Because `sound` adds the tag, the 529 frames are left out for all files,
which is about a hundredth of a second.

So for an MP3 file without a tag, a frame number in `sound` is 529 lower than
the frame number of the same sound in a program that decodes the file as it
is. If you compare times between programs at that precision, MP3 is the wrong
format to begin with: different decoders do not agree on where such a file
starts.

Files with a tag written by the LAME encoder also say how much silence the
encoder itself added at the start and at the end, and that is left out too.
The number of frames that you get for such a file is therefore somewhat lower
than its number of MP3 frames times 1152.

### In Python

Nothing has to be asked for; {func}`~sound.open_sound` and
{class}`~sound.AudioFile` do this by themselves.

```python
from sound import open_sound

with open_sound("XC859013.mp3") as snd:
    print(snd.duration)       # the real length
    samples = snd.read_frames()   # all of it
```

The code is in `sound.audiofile._mp3` (counting frames, and the file with the
added frame) and `sound.audiofile._audioreaderlibsndfile` (reading through
libsndfile, and finding the end of the data).
