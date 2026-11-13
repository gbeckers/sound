# Reading recordings in Python

A recording is a {class}`~sound.Sound`: something with a sample rate, a number
of frames and channels, and perhaps a time at which it started. Its samples
are read from disk when you ask for them, as NumPy arrays of shape
`(frames, channels)`.

## Opening

{func}`~sound.open_sound` opens a single audio file, or a sidecar
(`.sound.yaml`) that describes a recording of several files:

```python
from sound import open_sound

with open_sound("night.wav") as snd:
    print(snd)
    print(snd.duration)          # seconds
    print(snd.samplerate)        # Hz
    print(snd.nframes, snd.nchannels)
    print(snd.channel_names)
    print(snd.start_datetime)    # None if the recording does not know
```

If a sidecar named after the audio file lies next to it (`night.sound.yaml`
for `night.wav`), what it says is applied: a corrected sample rate, a start
time, channel names.

## Reading

```python
with open_sound("night.wav") as snd:
    rate = int(snd.samplerate)

    # One minute, starting ten minutes in; all channels.
    minute = snd.read_frames(10 * 60 * rate, 60 * rate)

    # The first channel only: a one-dimensional array.
    left = snd.read_frames(0, rate, channels=0)

    # The whole recording, a million frames at a time.
    for block in snd.iter_blocks(1_000_000):
        ...
```

Samples come as `float32` unless you ask {func}`~sound.open_sound` for another
`dtype`. What was recorded as integers (PCM, which is what most recorders
write) is scaled so that the full scale is -1 to 1. What was recorded as
floating point numbers (32-bit float recorders) is given as it is in the file,
and can therefore be beyond -1 and 1: such files have room above full scale,
and `sound` does not cut it off.

A recording that knows when it started can be read by the clock with
{meth}`~sound.Sound.read_at`, and {meth}`~sound.Sound.frame_at` and
{meth}`~sound.Sound.datetime_at` translate between frames and times.
{meth}`~sound.Sound.read_strided_frames` reads windows at regular distances,
which is what a spectrogram of a long recording needs.

## Recordings of several files

A recording that consists of several files, one after the other or with
channels in separate files, is opened through its sidecar and then behaves as
one {class}`~sound.Sound`:

```python
with open_sound("night.sound.yaml") as snd:
    print(snd.coverage)    # the stretches in which something was recorded
```

The format of sidecars is described in
[the design document](design-proposal.md); {func}`~sound.load_sidecar` and
{func}`~sound.write_sidecar` read and write them from Python.

All classes and functions are listed in the [reference](api.md).
