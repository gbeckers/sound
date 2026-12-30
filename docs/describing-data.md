# Describing sound

`Sound` objects in the `sound` library can be based on single audio files or 
collections of audio files, for example when recordings have been segmented or 
written intermittently to multiple files. To describe a sound, including its 
metadata, create a sidecar file using the {func}`~sound.write_sidecar` function, 
as detailed below. Once described, all sound data can be read in the same way, 
independent of how it is stored in underlying audio files.

## Single audio file

In the simplest case, all waveform data is stored in a single audio file, and 
the metadata present in the header of that file is correct and sufficient. If so, 
the description is already complete and there is no need to a sidecar file; the 
{func}`~sound.open_sound` function can access data in that file directly. 

## Single audio file with extra metadata

However, if metadata in the audio file is incomplete or incorrect, provide a 
description by creating a sidecar file using the {func}`~sound.write_sidecar` 
function:

```python
from sound import write_sidecar

write_sidecar('LS_50249.WAV',
              start="2013-09-02T16:47:13-06:00",
              channels=[sound.Channel("left", scale=0.81, unit="Pa"),
                        sound.Channel("right", scale=0.79, unit= "Pa")
              ],
              metadata={"recorder": "Olympus LS-5",
                        "microphones": "Primo EM272 SASS",
                        "location": {"description": "Costa Rica, Rara Avis, Dante trail",
                                     "latitude": 10.28,
                                     "longitude": -84.0447,
                                     "elevation": 722.0
              }
)
```

In this case, we added a datetime stamp of the start of the recording
([see section on time and sample rate](sidecar-format.md#time-and-sample-rate)), 
channel names plus calibration information (see 
[section on channel descriptions and calibration](sidecar-format.md#channel-descriptions-and-calibration), 
and some recording metadata (see [section on recording metadata](sidecar-format.md#recording-metadata)).
We did not provide a file name for the sidecar, in which case the audio file 
name stem with a '.sound.yaml' suffix is the default.

The function created a `LS_50249.sound.yaml` sidecar file containing the 
information provided. This is what it looks like:

```yaml
sound: 1
segments:
- LS_50249.WAV
start: '2013-09-02T16:47:13-06:00'
channels:
- name: left
  scale: 0.81
  unit: Pa
- name: right
  scale: 0.79
  unit: Pa
metadata:
  recorder: Olympus LS-5
  microphones:
  - Primo EM272 SASS
  location:
    description: Costa Rica, Rara Avis, Dante trail
    latitude: 10.28
    longitude: -84.0447
    elevation: 722.0
```

Since it is a text file, it can always be read and even edited without the 
`sound` library using a simple text editor.

For a full overview of the sidecar YAML format, see the 
[section on sound sidecar file format](sidecar-format.md).

## Segmented recording without gaps

Many recorders write long recordings in 2-Gb sequential segments, with a 
separate audio file for each segment. A `sound` sidecar can (virtually) join 
them together again so that they are treated as one `Sound` object from the 
user's perspective, facilitating the reading of data as they don't have to keep 
track of file boundaries and time.

```python
from sound import write_sidecar

write_sidecar(['LS_50249.WAV','LS_50250.WAV','LS_50251.WAV'],
                    start="2013-09-02T16:47:13-06:00",
)
```

For brevity, we just provided that start date and time, and omitted other 
metadata. The generated `LS_50249-LS_50251.sound.yaml` sidecar file stores:

```yaml
sound: 1
segments:
- LS_50249.WAV
- LS_50250.WAV
- LS_50251.WAV
start: '2013-09-02T16:47:13-06:00'
```

If there is just a list of segments without indication of segment start times, 
the audio files are considered to contain contiguous recording data, in the 
provided order. The segments can be any size, as long as they are contiguous.

## Segmented recording with gaps

If a recording contains gaps, use the {class}`~sound.Segment` class to describe 
the timing of individual audio files. Each segment has either its own `start` 
(absolute start datetime) or `offset` (a nonnegative integer frame index 
relative to frame zero of the whole sound). Here we'll provide start datetimes:

```python
from sound import write_sidecar, Segment

write_sidecar([Segment('LS_50249.WAV', start="2013-09-02T16:47:13-06:00"),
               Segment('LS_50251.WAV', start="2013-09-02T21:17:43.934059-06:00")],
              path='LS_50249,LS_50251.sound.yaml'
)
```

The resulting sidecar file:

```yaml
sound: 1
segments:
- files:
  - LS_50249.WAV
  start: '2013-09-02T16:47:13-06:00'
- files:
  - LS_50251.WAV
  start: '2013-09-02T21:17:43.934059-06:00'
```

## Split channels recording

Some recording hardware writes each audio channel to a separate mono file.
The {class}`~sound.Segment` class takes a sequence of files as argument, which 
are taken to be simultaneous channels:

```python
from sound import write_sidecar, Segment

write_sidecar(Segment(('LS_50249_right.WAV', 'LS_50249_left.WAV')), 
              start="2013-09-02T16:47:13-06:00"
              path='LS_50249_stereo.sound.yaml'
)
```
The resulting sidecar file:

```yaml
sound: 1
segments:
- - LS_50249_left.WAV
  - LS_50249_right.WAV
start: '2013-09-02T16:47:13-06:00'
```

## Segmented and split channels recording, with gaps

```python
from sound import write_sidecar, Segment

write_sidecar((Segment(('LS_50249_right.WAV',
                        'LS_50249_left.WAV'),
                       start="2013-09-02T16:47:13-06:00"),
               Segment(('LS_50251_right.WAV',
                        'LS_50251_left.WAV'),
                       start="2013-09-02T21:17:43.934059-06:00")
              ),
              path='LS_50249,LS_50251_stereo.sound.yaml'
)
```

The resulting sidecar file:

```yaml
sound: 1
segments:
- files:
  - LS_50249_right.WAV
  - LS_50249_left.WAV
  start: '2013-09-02T16:47:13-06:00'
- files:
  - LS_50251_right.WAV
  - LS_50251_left.WAV
  start: '2013-09-02T21:17:43.934059-06:00'
```

## Describe playback sequences


Since a sidecar provides a timeline on which audio files occur, they can also
describe sounds you want to create. For example, two recordings of short calls,
can each recur multiple times to define a stimulus sequence. Save the following
as `stimuli.sound.yaml` beside them.

```yaml
sound: 1
kind: sequence
samplerate: 48000
nframes: 192000
segments:
  - { files: standard.wav, offset: 24000 }
  - { files: standard.wav, offset: 72000 }
  - { files: deviant.wav, offset: 120000 }
```

Each offset counts frames from the beginning of the sequence. The standard
plays at 0.5 and 1.5 seconds and the deviant at 2.5 seconds. The rest of
the four seconds is silence.

Open the sequence like a recording to read any part of it, or write the
whole sequence to a WAVE file.

In practice, instead of specifying each stimulus occurrence by hand, a few lines 
of code would generate the segments. For example, in an experiment 900 standards 
and 100 deviants should be presented in random order at one-second intervals:

```python
import random
from sound import Segment, open_sound, write_sidecar

stimuli = 900 * ["standard.wav"] + 100* ["deviant.wav"]
random.shuffle(stimuli)
trials = [
    Segment((name,), offset=i * 48000)
    for i, name in enumerate(stimuli)
]
path = write_sidecar(
    trials, "oddball.sound.yaml", kind="sequence",
    nframes=48000 * len(trials), channels=["speaker"],
)
with open_sound(path) as sequence:
    if sequence.samplerate != 48000:
        raise ValueError("This schedule requires 48 kHz sources")
    sequence.write("oddball-playback.wav")
```

For an in-memory arrangement use `SegmentedSound(children, offsets,
kind="sequence", nframes=...)`. The children can include repeated references
to the same Sound. Unoccupied frames are silent automatically. For a
standalone silent sound use `Silence(samplerate=48000, nframes=24000)`.


## Sound from a NumPy array

To create sounds in memory, use {class}`~sound.ArraySound`. For example, 
generate one second of a 1 kHz tone at half full-scale amplitude.

```python
import numpy as np
from sound import ArraySound

fs = 48_000
t = np.arange(fs) / fs
tone = ArraySound(0.5 * np.sin(2 * np.pi * 1_000 * t), samplerate=fs)
block = tone.read_frames(0, 480)              # shape (480, 1)
mono = tone.read_frames(0, 480, channels=0)  # shape (480,)
```

Pass a one-dimensional array for mono or a two-dimensional array with one
row per frame and one column per channel. The sound owns a copy, so you can
reuse the input array. Editing a read also leaves the sound unchanged.

The array's dtype determines how samples are interpreted. Floating amplitudes
retain their original precision and level. Integer samples are full-width
PCM codes by default. For right-aligned 24-bit codes in an `int32` array,
pass `sample_format=SampleFormat("pcm", 24)` after importing `SampleFormat`
from `sound`. Codes outside the signed 24-bit range raise an error.

Use `coverage` and `fill` to describe gaps. Masked arrays are rejected because
a per-sample mask need not describe the same gaps in every channel.
