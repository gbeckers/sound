"""Sound recordings for science and field recording, read on demand."""

from importlib.metadata import PackageNotFoundError, version

from ._annotations import (
    Annotation,
    AnnotationFile,
    Box,
    annotation_table,
    annotations_path,
    file_samplerate,
    find_parent,
    new_annotation_id,
    raven_selections_path,
    read_annotation_file,
    read_annotations,
    read_raven_selections,
    write_annotations,
    write_raven_selections,
)
from ._channel_stack import ChannelStackSound
from ._edges import (
    Edges,
    SnapSettings,
    band_level,
    find_again,
    find_sounds,
    floor_of,
    overlapping,
    snap,
    snapped,
    split,
    split_into,
)
from ._segmented import SegmentedSound
from ._sidecar import (
    Segment,
    Sidecar,
    arrange_files,
    dump_sidecar,
    load_sidecar,
    open_sound,
    save_sidecar,
    sound_from_sidecar,
    write_sidecar,
)
from ._sound import Channel, Extent, Sound
from .audiofile import AudioFile, AudioMetadata, UnreadableAudioError

try:
    __version__ = version("sound")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

__all__ = [
    "Annotation",
    "AnnotationFile",
    "AudioFile",
    "AudioMetadata",
    "Box",
    "Channel",
    "ChannelStackSound",
    "Edges",
    "Extent",
    "Segment",
    "SegmentedSound",
    "Sidecar",
    "SnapSettings",
    "Sound",
    "UnreadableAudioError",
    "annotation_table",
    "annotations_path",
    "arrange_files",
    "band_level",
    "dump_sidecar",
    "file_samplerate",
    "find_again",
    "find_parent",
    "find_sounds",
    "floor_of",
    "load_sidecar",
    "new_annotation_id",
    "open_sound",
    "overlapping",
    "raven_selections_path",
    "read_annotation_file",
    "read_annotations",
    "read_raven_selections",
    "save_sidecar",
    "snap",
    "snapped",
    "sound_from_sidecar",
    "split",
    "split_into",
    "write_annotations",
    "write_raven_selections",
    "write_sidecar",
]
