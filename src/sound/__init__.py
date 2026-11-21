"""Sound recordings for science and field recording, read on demand."""

from importlib.metadata import PackageNotFoundError, version

from ._annotations import (
    Annotation,
    annotation_table,
    annotations_path,
    file_samplerate,
    raven_selections_path,
    read_annotations,
    write_annotations,
    write_raven_selections,
)
from ._channel_stack import ChannelStackSound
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
    "AudioFile",
    "AudioMetadata",
    "Channel",
    "ChannelStackSound",
    "Extent",
    "Segment",
    "SegmentedSound",
    "Sidecar",
    "Sound",
    "UnreadableAudioError",
    "annotation_table",
    "annotations_path",
    "arrange_files",
    "dump_sidecar",
    "file_samplerate",
    "load_sidecar",
    "open_sound",
    "raven_selections_path",
    "read_annotations",
    "save_sidecar",
    "sound_from_sidecar",
    "write_annotations",
    "write_raven_selections",
    "write_sidecar",
]
