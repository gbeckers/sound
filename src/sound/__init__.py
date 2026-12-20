"""Recordings and playback sequences, read on demand."""

from importlib.metadata import PackageNotFoundError, version

from ._annotation_source import AnnotationSource, SourceComparison
from ._annotations import (
    Annotation,
    AnnotationFile,
    annotation_table,
    annotations_path,
    file_samplerate,
    new_annotation_id,
    raven_selections_path,
    read_annotation_file,
    read_annotations,
    read_raven_selections,
    write_annotations,
    write_raven_selections,
)
from ._array import ArraySound
from ._channel_stack import ChannelStackSound
from ._datetimes import DateTimeLike
from ._info import (
    Info,
    describe,
    describe_path,
    format_bytes,
    format_duration,
    format_info,
    format_rate,
)
from ._persistence import SaveInProgressError, SaveRecoveryError, recover_save
from ._samples import SampleFormat
from ._segmented import SegmentedSound, Silence
from ._sidecar import (
    AUDIO_SUFFIXES,
    SIDECAR_SUFFIX,
    TIMING_CONTIGUOUS,
    TIMING_EMBEDDED,
    Segment,
    Sidecar,
    arrange_files,
    default_sidecar_path,
    dump_sidecar,
    expand_files,
    format_sidecar_yaml,
    load_sidecar,
    open_sound,
    relative_file_name,
    save_sidecar,
    sound_from_sidecar,
    strict_yaml_loader,
    write_sidecar,
)
from ._slice import SoundSlice
from ._sound import Channel, Extent, Sound, WriteResult
from ._spectrogram import Spectrogram, SpectrogramBlock, SpectrogramGrid
from .audiofile import (
    AudioFile,
    AudioMetadata,
    UnreadableAudioError,
    get_read_threads,
    set_read_threads,
)

try:
    __version__ = version("sound")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

__all__ = [
    "AUDIO_SUFFIXES",
    "SIDECAR_SUFFIX",
    "TIMING_CONTIGUOUS",
    "TIMING_EMBEDDED",
    "Annotation",
    "AnnotationFile",
    "AnnotationSource",
    "ArraySound",
    "AudioFile",
    "AudioMetadata",
    "Channel",
    "ChannelStackSound",
    "DateTimeLike",
    "Extent",
    "Info",
    "SampleFormat",
    "SaveInProgressError",
    "SaveRecoveryError",
    "Segment",
    "SegmentedSound",
    "Sidecar",
    "Silence",
    "Sound",
    "SoundSlice",
    "SourceComparison",
    "Spectrogram",
    "SpectrogramBlock",
    "SpectrogramGrid",
    "UnreadableAudioError",
    "WriteResult",
    "annotation_table",
    "annotations_path",
    "arrange_files",
    "default_sidecar_path",
    "describe",
    "describe_path",
    "dump_sidecar",
    "expand_files",
    "file_samplerate",
    "format_bytes",
    "format_duration",
    "format_info",
    "format_rate",
    "format_sidecar_yaml",
    "get_read_threads",
    "load_sidecar",
    "new_annotation_id",
    "open_sound",
    "raven_selections_path",
    "read_annotation_file",
    "read_annotations",
    "read_raven_selections",
    "recover_save",
    "relative_file_name",
    "save_sidecar",
    "set_read_threads",
    "sound_from_sidecar",
    "strict_yaml_loader",
    "write_annotations",
    "write_raven_selections",
    "write_sidecar",
]
