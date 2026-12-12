# Reference

Everything here is imported from `sound`, for example
`from sound import open_sound`.

## Opening a recording

```{eval-rst}
.. autofunction:: sound.open_sound

.. autoexception:: sound.UnreadableAudioError

.. autofunction:: sound.set_read_threads

.. autofunction:: sound.get_read_threads

.. autofunction:: sound.recover_save

.. autoexception:: sound.SaveInProgressError

.. autoexception:: sound.SaveRecoveryError
```

## Recordings

```{eval-rst}
.. autoclass:: sound.Sound
   :members:

.. autoclass:: sound.AudioFile
   :members:
   :show-inheritance:

.. autoclass:: sound.SegmentedSound
   :members:
   :show-inheritance:

.. autoclass:: sound.ChannelStackSound
   :members:
   :show-inheritance:

.. autodata:: sound.DateTimeLike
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

## Sidecars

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

.. autofunction:: sound.default_sidecar_path

.. autofunction:: sound.relative_file_name

.. autofunction:: sound.sound_from_sidecar

.. autofunction:: sound.strict_yaml_loader
```

## Annotations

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

.. autoclass:: sound.Box

.. autofunction:: sound.write_annotations

.. autofunction:: sound.annotation_table

.. autofunction:: sound.write_raven_selections

.. autofunction:: sound.raven_selections_path

.. autofunction:: sound.file_samplerate

.. autofunction:: sound.read_raven_selections

.. autofunction:: sound.new_annotation_id

.. autofunction:: sound.find_parent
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
