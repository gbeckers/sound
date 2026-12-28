# Creating acoustic data sets

This page describes how to create `Sound` objects from within a Python 
environment. Looking for a graphical user interface that lets you create, edit 
and browse `Sound` objects without using any Python? Have a look at 
[soundexplorer](https://github.com/gbeckers/soundexplorer/blob/main/soundexplorer/docs/index.md).

`Sound` objects in the `sound` library can be based on single audio files, or 
collections of audio files when recordings have been segmented or written 
intermittently to multiple files. A sidecar file is created to describe the 
recording of playback sequence, and add metadata.

## Single audio file with extra metadata

In the simplest case, the acoustic data has been recorded or generated already 
and is stored in a single audio file, and the metadata present in the header of 
that file is correct and sufficient. If so, there is no need to create a sidecar 
file; the {func}`~sound.open_sound` function can be used to access data in that 
file directly. However, if metadata in the audio file is incomplete or 
incorrect, create a sidecar file using the {func}`~sound.write_sidecar` 
function to provide that information:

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

## Segmented recording without gaps

Many recorders write long recordings in 2-Gb sequential segments, with a 
separate audio file for each segment. A `sound` sidecar will (virtually) glue 
them together again so that they become one `Sound` object from the user's 
perspective, facilitating the reading of data as they don't have to keep track 
of file boundaries, time, and potentially .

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

If there is just a list of segments, the audio files are considered to have 
contiguous recording data, in the provided order. The segments can be any size, 
as long as they are contiguous.

## Segmented recording with gaps

If a recording contains gaps, use the {class}`~sound.Segment` class to describe 
the timing of individual audio files. Each segment has its own start datetime:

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

Some recording hardware with write each audio channel to a separate mono file.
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
