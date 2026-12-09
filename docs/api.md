# Reference

Everything here is imported from `sound`, for example
`from sound import open_sound`.

## Opening a recording

```{eval-rst}
.. autofunction:: sound.open_sound

.. autoexception:: sound.UnreadableAudioError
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
```

## What a recording is made of

```{eval-rst}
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

## Finding edges

This is imported from `soundlab`, not from `sound`: it is in development, and
what it finds and its settings can change from one version to the next.

```{eval-rst}
.. automodule:: soundlab._edges
   :no-members:

.. autofunction:: soundlab.snap

.. autofunction:: soundlab.split

.. autofunction:: soundlab.snapped

.. autofunction:: soundlab.split_into

.. autofunction:: soundlab.find_again

.. autofunction:: soundlab.overlapping

.. autofunction:: soundlab.floor_of

.. autoclass:: soundlab.SnapSettings
   :members:

.. autoclass:: soundlab.Edges
   :members:

.. autofunction:: soundlab.band_level

.. autofunction:: soundlab.find_sounds
```

## Looking at a recording

This is imported from `soundexplorer`, the graphical part, which needs the `gui`
extra (see [Installing](installing.md)). {meth}`sound.Sound.browse` does the
same for a recording that is already open.

```{eval-rst}
.. autofunction:: soundexplorer.browse
```
