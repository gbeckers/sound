# API reference

The public classes and functions below are imported from `sound`, for example
`from sound import open_sound`. For worked examples, start with
[Reading recordings in Python](reading-waveform.md). This reference is generated from
the implementation's docstrings.

## Opening a recording

```{eval-rst}
.. autofunction:: sound.open_sound

.. autoexception:: sound.UnreadableAudioError
```

## Spectrograms

See [Spectrograms](spectrogram.md) for the time grid, phase convention,
power scaling and handling of gaps.

```{eval-rst}
.. autoclass:: sound.Spectrogram
   :members:

.. autoclass:: sound.SpectrogramGrid

.. autoclass:: sound.SpectrogramBlock
   :members:
```

## Reader settings

Settings control decoding work, not the numerical interpretation of samples.

```{eval-rst}
.. autofunction:: sound.set_read_threads

.. autofunction:: sound.get_read_threads
```

## Export and save recovery

{meth}`~sound.Sound.write` returns the paths published by an export.

```{eval-rst}
.. autoclass:: sound.WriteResult
   :members:
```

See [Recovering an interrupted save](reading-waveform.md#recovering-an-interrupted-save)
for the workflow and limits of paired audio/sidecar publication.

```{eval-rst}
.. autofunction:: sound.recover_save

.. autoexception:: sound.SaveInProgressError

.. autoexception:: sound.SaveRecoveryError
```

## Sounds

```{eval-rst}
.. autoclass:: sound.Sound
   :members:

.. autoclass:: sound.SoundSlice
   :members: source, start_frame
   :show-inheritance:

.. autoclass:: sound.ArraySound
   :show-inheritance:

.. autoclass:: sound.AudioFile
   :members:
   :show-inheritance:

.. autoclass:: sound.Silence
   :members:
   :show-inheritance:

.. autoclass:: sound.SegmentedSound
   :members:
   :show-inheritance:

.. autoclass:: sound.ChannelStackSound
   :members:
   :show-inheritance:

.. autodata:: sound.DateTimeLike

.. autodata:: sound._channels.ChannelSelector
   :no-value:
```

### Raw WAVE metadata

{attr}`~sound.AudioFile.riff` exposes the native WAVE metadata object when
available. Its parsed chunks are separate from the normalized recording
description.

```{eval-rst}
.. autoclass:: sound.audiofile._riffwave.RIFFWAVEMetaData
```

## What a recording is made of

```{eval-rst}
.. autoclass:: sound.SampleFormat
   :members:

.. autoclass:: sound.Channel
   :members:

.. autoclass:: sound.Extent
   :members:

.. autoclass:: sound.AudioMetadata
   :members:
```

## Olympus recordings

These helpers return proposals and leave the source audio, sidecars and
annotation files untouched. See the [LS-5 format observations](design.md#what-a-file-says-about-itself).

```{eval-rst}
.. autofunction:: sound.olympus.index_annotations

.. autofunction:: sound.olympus.suggest_splits

.. autoclass:: sound.olympus.SplitRecording
   :members:
```

## Sidecars

See the [Sound sidecar file format](sidecar-format.md) for the version 1 specification.

```{eval-rst}
.. autoclass:: sound.Sidecar
   :members:

.. autoclass:: sound.Segment
   :members:

.. autofunction:: sound.load_sidecar

.. autofunction:: sound.dump_sidecar

.. autofunction:: sound.save_sidecar

.. autofunction:: sound.write_sidecar

.. autofunction:: sound.arrange_files

.. autofunction:: sound.expand_files

.. autodata:: sound.AUDIO_SUFFIXES

.. autofunction:: sound.default_sidecar_path

.. autofunction:: sound.relative_file_name

.. autofunction:: sound.sound_from_sidecar

.. autofunction:: sound.format_sidecar_yaml

.. autofunction:: sound.strict_yaml_loader
```

## Annotations

See the [Sound annotation file format](annotation-format.md) for the version 1 specification.

```{eval-rst}
.. automodule:: sound._annotations
   :no-members:

.. autoclass:: sound.Annotation
   :members:

.. autofunction:: sound.annotations_path

.. autofunction:: sound.read_annotations

.. autofunction:: sound.read_annotation_file

.. autoclass:: sound.AnnotationFile
   :members:

.. autoclass:: sound.AnnotationSource
   :members:

.. autoclass:: sound.SourceComparison
   :members:

.. autofunction:: sound.write_annotations

.. autofunction:: sound.annotation_table

.. autofunction:: sound.write_raven_selections

.. autofunction:: sound.raven_selections_path

.. autofunction:: sound.file_samplerate

.. autofunction:: sound.read_raven_selections

.. autofunction:: sound.new_annotation_id

```

## Describing a recording

What `python -m sound info` prints, as values.

```{eval-rst}
.. autofunction:: sound.describe

.. autofunction:: sound.describe_path

.. autoclass:: sound.Info
   :members:

.. autofunction:: sound.format_info

.. autofunction:: sound.format_duration

.. autofunction:: sound.format_rate

.. autofunction:: sound.format_bytes
```
