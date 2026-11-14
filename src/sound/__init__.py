"""Sound recordings for science and field recording, read on demand."""

from importlib.metadata import PackageNotFoundError, version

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
from .audiofile import AudioFile, AudioMetadata

try:
    __version__ = version("sound")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

__all__ = [
    "AudioFile",
    "AudioMetadata",
    "Channel",
    "ChannelStackSound",
    "Extent",
    "Segment",
    "SegmentedSound",
    "Sidecar",
    "Sound",
    "arrange_files",
    "dump_sidecar",
    "load_sidecar",
    "open_sound",
    "save_sidecar",
    "sound_from_sidecar",
    "write_sidecar",
]
