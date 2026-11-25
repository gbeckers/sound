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

.. autofunction:: sound.sound_from_sidecar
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

## Finding edges

```{eval-rst}
.. automodule:: sound._edges
   :no-members:

.. autofunction:: sound.snap

.. autofunction:: sound.split

.. autofunction:: sound.snapped

.. autofunction:: sound.split_into

.. autofunction:: sound.find_again

.. autofunction:: sound.overlapping

.. autofunction:: sound.floor_of

.. autoclass:: sound.SnapSettings
   :members:

.. autoclass:: sound.Edges
   :members:

.. autofunction:: sound.band_level

.. autofunction:: sound.find_sounds
```

## Looking at a recording

This is imported from `soundgui`, the graphical part, which needs the `gui`
extra (see [Installing](installing.md)). {meth}`sound.Sound.browse` does the
same for a recording that is already open.

```{eval-rst}
.. autofunction:: soundgui.browse
```
