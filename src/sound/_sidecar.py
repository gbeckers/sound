"""Sidecar files — a YAML description of a recording or playback sequence.

A sidecar says which audio files make up a recording and how they sit on its
timeline, and it overrides what the files say about themselves: sample rate,
start time, channel descriptions and descriptive metadata. By convention it is
named ``<stem>.sound.yaml`` and lives next to the audio; paths in it are
relative to its own directory.

See the Sound sidecar file format specification (docs/sidecar-format.md)
for the versioned schema and its interpretation.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import warnings
from collections.abc import Mapping, MutableMapping, Sequence
from contextlib import suppress
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import yaml

from ._channel_stack import ChannelStackSound
from ._datetimes import (
    DateTimeLike,
    add_seconds,
    as_datetime,
    in_utc,
    seconds_between,
)
from ._indices import as_index
from ._metadata import copy_metadata, metadata_snapshot
from ._persistence import _write_text, check_pending_save, destination_lock
from ._segmented import SegmentedSound
from ._sound import Channel, Sound
from .audiofile._audioreader import AudioFile, as_tzinfo

SCHEMA_VERSION: Final = 1
SIDECAR_SUFFIX: Final = ".sound.yaml"
#: Extensions, in lower case, by which audio files are found in a folder.
AUDIO_SUFFIXES: Final = frozenset(
    {".wav", ".bwf", ".rf64", ".flac", ".ogg", ".mp3", ".aiff", ".aif"}
)

TIMING_CONTIGUOUS: Final = "contiguous"
TIMING_EMBEDDED: Final = "embedded"

_TOP_KEYS: Final = frozenset(
    {
        "sound",
        "segments",
        "kind",
        "nframes",
        "timing",
        "fill",
        "samplerate",
        "start",
        "timezone",
        "channels",
        "metadata",
        "usermetadata",
    }
)
_METADATA_TYPES: Final[dict[str, type | tuple[type, ...]]] = {
    "recordist": str,
    "description": str,
    "location": Mapping,
    "recorder": str,
    "microphones": Sequence,
    "technique": str,
    "notes": str,
    "copyright": str,
}
_LOCATION_TYPES: Final[dict[str, type | tuple[type, ...]]] = {
    "description": str,
    "latitude": (int, float),
    "longitude": (int, float),
    "elevation": (int, float),
}


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _check_keys(where: str, data: Mapping[str, Any], allowed: Sequence[str]) -> None:
    unknown = set(data) - set(allowed)
    if unknown:
        raise ValueError(
            f"unknown key(s) in {where}: {sorted(map(str, unknown))}. "
            f"Allowed: {sorted(allowed)}"
        )


def _parse_datetime(where: str, value: Any) -> dt.datetime:
    """A start time from a sidecar's data, with :class:`ValueError` for any fault."""
    try:
        return as_datetime(value, where)
    except TypeError:
        raise ValueError(
            f"`{where}` must be an ISO 8601 date and time such as "
            f"2025-05-03T04:12:10+02:00; got {value!r}"
        ) from None


def _frame(value: Any, name: str) -> int:
    try:
        index = as_index(value, name)
    except TypeError as e:
        raise ValueError(str(e)) from e
    if index < 0:
        raise ValueError(f"{name} must be nonnegative")
    return index


@dataclass(frozen=True)
class Segment:
    """Simultaneous files and, optionally, when they start.

    ``offset`` places the segment at a frame relative to the beginning of
    the sound. It is mutually exclusive with ``start``.
    ``start`` may also be given as ISO 8601 text or a ``numpy.datetime64``
    (see :data:`~sound.DateTimeLike`); it is kept as a ``datetime``, naive if
    it has no offset or zone.
    """

    files: tuple[str, ...]
    start: dt.datetime | None = None
    offset: int | None = None

    def __post_init__(self) -> None:
        if self.offset is not None:
            if self.start is not None:
                raise ValueError("a segment cannot have both start and offset")
            object.__setattr__(self, "offset", _frame(self.offset, "offset"))
        if self.start is not None:
            object.__setattr__(self, "start", as_datetime(self.start, "start"))

    @classmethod
    def _from_item(cls, i: int, item: Any) -> Segment:
        where = f"segments[{i}]"
        start = offset = None
        if isinstance(item, Mapping):
            _check_keys(where, item, ("files", "start", "offset"))
            if "files" not in item:
                raise ValueError(f"`{where}` needs a `files` entry")
            if item.get("start") is not None:
                start = _parse_datetime(f"{where}.start", item["start"])
            if "offset" in item:
                offset = _frame(item["offset"], f"{where}.offset")
            item = item["files"]
        if isinstance(item, str):
            item = [item]
        if (
            not isinstance(item, Sequence)
            or not item
            or not all(isinstance(f, str) and f for f in item)
        ):
            raise ValueError(
                f"`{where}` must be a file name, a list of file names, or a "
                f"mapping with `files`; got {item!r}"
            )
        return cls(tuple(item), start, offset)

    def _to_item(self) -> Any:
        files: Any = self.files[0] if len(self.files) == 1 else list(self.files)
        if self.offset is not None:
            return {"files": files, "offset": self.offset}
        if self.start is None:
            return files
        return {"files": list(self.files), "start": self.start.isoformat()}


def _parse_channel(i: int, item: Any) -> Channel:
    where = f"channels[{i}]"
    if isinstance(item, str):
        if not item:
            raise ValueError(f"`{where}` needs a `name`")
        return Channel(item)
    if not isinstance(item, Mapping):
        raise ValueError(f"`{where}` must be a name or a mapping; got {item!r}")
    _check_keys(where, item, ("name", "scale", "unit"))
    name, scale, unit = item.get("name"), item.get("scale"), item.get("unit")
    if not isinstance(name, str) or not name:
        raise ValueError(f"`{where}` needs a `name`")
    if scale is not None and not _is_number(scale):
        raise ValueError(f"`{where}.scale` must be a number; got {scale!r}")
    if unit is not None and not isinstance(unit, str):
        raise ValueError(f"`{where}.unit` must be a string; got {unit!r}")
    return Channel(name, None if scale is None else float(scale), unit)


def _check_types(
    where: str, data: Any, types: Mapping[str, type | tuple[type, ...]]
) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ValueError(f"`{where}` must be a mapping; got {data!r}")
    _check_keys(where, data, tuple(types))
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, types[key]):
            raise ValueError(f"`{where}.{key}` has the wrong type: {value!r}")
    return dict(data)


@dataclass(frozen=True)
class Sidecar:
    """A parsed and validated sidecar.

    ``kind`` defaults to ``recording``. A ``sequence`` puts digital silence
    between segments and inherits no description from its sources.
    ``nframes`` optionally sets the total length, including trailing intervals.

    Build one from YAML with :func:`load_sidecar`, from a plain mapping with
    :meth:`from_dict`, or directly. ``start`` may also be given as ISO 8601
    text or a ``numpy.datetime64`` (see :data:`~sound.DateTimeLike`), and is
    kept as a ``datetime``. Timestamps without a UTC offset are interpreted in
    ``timezone`` (UTC if that is ``None``) when the recording is opened.

    Metadata is copied on input and access. Its outer mapping is read-only;
    nested values in a retrieved snapshot are independent editable copies.
    Custom values must support independent deep copying. This does not imply
    that they can be serialized to YAML.
    """

    segments: tuple[Segment, ...]
    timing: str = TIMING_CONTIGUOUS
    fill: float | None = None
    samplerate: float | None = None
    start: dt.datetime | None = None
    timezone: str | None = None
    channels: tuple[Channel, ...] | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    usermetadata: Mapping[str, Any] = field(default_factory=dict)
    kind: str = "recording"
    nframes: int | None = None

    def __getattribute__(self, name: str) -> Any:
        # Keep the public dataclass fields (including replace/repr/equality)
        # while preventing access to their owned mutable dictionaries.
        value = object.__getattribute__(self, name)
        if name in ("metadata", "usermetadata"):
            return metadata_snapshot(value, name)
        return value

    def __post_init__(self) -> None:
        if self.start is not None:
            object.__setattr__(self, "start", as_datetime(self.start, "start"))
        if self.kind not in ("recording", "sequence"):
            raise ValueError("kind must be 'recording' or 'sequence'")
        if self.nframes is not None:
            object.__setattr__(self, "nframes", _frame(self.nframes, "nframes"))
        if self.kind == "sequence":
            if self.fill is not None:
                raise ValueError("a sequence cannot specify fill")
            if self.timing == TIMING_EMBEDDED:
                raise ValueError("a sequence cannot use embedded timing")
        if not self.segments:
            raise ValueError("a sidecar needs at least one segment")
        if self.timing not in (TIMING_CONTIGUOUS, TIMING_EMBEDDED):
            raise ValueError(
                f"`timing` must be {TIMING_CONTIGUOUS!r} or {TIMING_EMBEDDED!r}; "
                f"got {self.timing!r}"
            )
        if self.start is not None and self.segments[0].start is not None:
            raise ValueError(
                "`start` and `segments[0].start` both give the start of the "
                "recording; keep one"
            )
        if self.samplerate is not None and not (
            _is_number(self.samplerate) and 0 < self.samplerate < float("inf")
        ):
            raise ValueError(
                f"`samplerate` must be a positive number; got {self.samplerate!r}"
            )
        if self.fill is not None and not _is_number(self.fill):
            raise ValueError(f"`fill` must be a number; got {self.fill!r}")
        if self.timezone is not None:
            as_tzinfo(self.timezone)
        metadata = _check_types(
            "metadata", object.__getattribute__(self, "metadata"), _METADATA_TYPES
        )
        microphones = metadata.get("microphones", ())
        if isinstance(microphones, str) or not all(
            isinstance(m, str) for m in microphones
        ):
            raise ValueError("`metadata.microphones` must be a list of strings")
        if "location" in metadata:
            _check_types("metadata.location", metadata["location"], _LOCATION_TYPES)
        usermetadata = object.__getattribute__(self, "usermetadata")
        if not isinstance(usermetadata, Mapping):
            raise ValueError("`usermetadata` must be a mapping")
        object.__setattr__(self, "metadata", copy_metadata(metadata))
        object.__setattr__(
            self, "usermetadata", copy_metadata(usermetadata, "usermetadata")
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Sidecar:
        """Validate ``data`` against the schema and build a :class:`Sidecar`.

        Raises
        ------
        ValueError
            A required key is missing, a key is unknown, the schema version
            is not supported, or a value has the wrong form.
        """
        if not isinstance(data, Mapping):
            raise ValueError(
                f"sidecar data must be a mapping; got {type(data).__name__}"
            )
        _check_keys("sidecar", data, tuple(_TOP_KEYS))
        for key in ("sound", "segments"):
            if key not in data:
                raise ValueError(f"sidecar is missing the required key `{key}`")
        if type(data["sound"]) is not int or data["sound"] != SCHEMA_VERSION:
            raise ValueError(
                f"unsupported sidecar version: {data['sound']!r}. This version "
                f"of `sound` reads version {SCHEMA_VERSION}."
            )
        raw_segments = data["segments"]
        if isinstance(raw_segments, (str, Mapping)) or not isinstance(
            raw_segments, Sequence
        ):
            raise ValueError("`segments` must be a list")
        channels = data.get("channels")
        if channels is not None:
            if isinstance(channels, (str, Mapping)) or not isinstance(
                channels, Sequence
            ):
                raise ValueError("`channels` must be a list")
            channels = tuple(_parse_channel(i, c) for i, c in enumerate(channels))
        timezone = data.get("timezone")
        if timezone is not None and not isinstance(timezone, str):
            raise ValueError(
                "`timezone` must be an IANA name or a fixed offset such as "
                f"'+01:00'; got {timezone!r}"
            )
        start = data.get("start")
        return cls(
            segments=tuple(
                Segment._from_item(i, s) for i, s in enumerate(raw_segments)
            ),
            kind=data.get("kind", "recording"),
            nframes=_frame(data["nframes"], "nframes") if "nframes" in data else None,
            timing=data.get("timing", TIMING_CONTIGUOUS),
            fill=data.get("fill"),
            samplerate=data.get("samplerate"),
            start=None if start is None else _parse_datetime("start", start),
            timezone=timezone,
            channels=channels,
            metadata=data.get("metadata", {}),
            usermetadata=data.get("usermetadata", {}),
        )

    def to_dict(self) -> dict[str, Any]:
        """Independent editable plain data, with unset fields left out."""
        data: dict[str, Any] = {
            "sound": SCHEMA_VERSION,
        }
        if self.kind != "recording":
            data["kind"] = self.kind
        if self.nframes is not None:
            data["nframes"] = self.nframes
        data["segments"] = [s._to_item() for s in self.segments]
        if self.timing != TIMING_CONTIGUOUS:
            data["timing"] = self.timing
        if self.fill is not None:
            data["fill"] = self.fill
        if self.samplerate is not None:
            data["samplerate"] = self.samplerate
        if self.start is not None:
            data["start"] = self.start.isoformat()
        if self.timezone is not None:
            data["timezone"] = self.timezone
        if self.channels is not None:
            data["channels"] = [
                c.name
                if c.scale is None and c.unit is None
                else {
                    k: v
                    for k, v in (("name", c.name), ("scale", c.scale), ("unit", c.unit))
                    if v is not None
                }
                for c in self.channels
            ]
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        if self.usermetadata:
            data["usermetadata"] = dict(self.usermetadata)
        return data


# ---------------------------------------------------------------------------
# YAML I/O
# ---------------------------------------------------------------------------


_FLOAT = re.compile(
    r"""^(?:[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+(?=[eE]))(?:[eE][-+]?[0-9]+)?
        |[-+]?\.(?:inf|Inf|INF)
        |\.(?:nan|NaN|NAN))$""",
    re.VERBOSE,
)


def strict_yaml_loader() -> Any:
    """A YAML loader without the implicit conversions that corrupt sidecars.

    PyYAML follows YAML 1.1, which turns ``14:12:10`` into the integer 51130,
    ``no`` into ``False`` and ``007`` into 7, and builds datetimes itself.
    Sidecars use decimal numbers, special floats, booleans and nulls.
    Timestamps remain text until parsed by :class:`Sidecar`. Keys must be
    unique strings. Anchors, aliases, merges and explicit tags are rejected.
    """

    class StrictLoader(yaml.SafeLoader):
        def compose_node(self, parent, index):
            event = self.peek_event()
            if isinstance(event, yaml.AliasEvent) or event.anchor is not None:
                raise yaml.YAMLError(
                    f"anchors and aliases are forbidden {event.start_mark}"
                )
            if event.tag is not None:
                raise yaml.YAMLError(f"explicit tags are forbidden {event.start_mark}")
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            # Do not let SafeLoader flatten merge keys or overwrite duplicates.
            result = {}
            for key_node, value_node in node.value:
                if key_node.tag == "tag:yaml.org,2002:merge":
                    raise yaml.YAMLError(
                        f"merge keys are forbidden {key_node.start_mark}"
                    )
                key = self.construct_object(key_node, deep=deep)
                if not isinstance(key, str):
                    raise yaml.YAMLError(f"expected a string key {key_node.start_mark}")
                if key in result:
                    raise yaml.YAMLError(f"duplicate key {key!r} {key_node.start_mark}")
                result[key] = self.construct_object(value_node, deep=deep)
            return result

    replaced = {
        f"tag:yaml.org,2002:{name}"
        for name in ("timestamp", "int", "float", "bool", "value")
    }
    StrictLoader.yaml_implicit_resolvers = {
        first: [(tag, regexp) for tag, regexp in resolvers if tag not in replaced]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    StrictLoader.add_implicit_resolver(
        "tag:yaml.org,2002:bool",
        re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
        list("tTfF"),
    )
    StrictLoader.add_implicit_resolver(
        "tag:yaml.org,2002:int",
        re.compile(r"^[-+]?(?:0|[1-9][0-9]*)$"),
        list("-+0123456789"),
    )
    StrictLoader.add_implicit_resolver(
        "tag:yaml.org,2002:float",
        _FLOAT,
        list("-+0123456789."),
    )
    return StrictLoader


def load_sidecar(path: str | Path) -> Sidecar:
    """Read and validate a sidecar file.

    Raises
    ------
    FileNotFoundError
        ``path`` does not exist.
    ValueError
        The file is not valid YAML or does not follow the schema.
    SaveInProgressError
        This sidecar belongs to an active or interrupted paired save.
    """
    path = Path(path)
    check_pending_save(path)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise ValueError(f"sidecar {path} must be UTF-8") from e
    check_pending_save(path)
    try:
        data = yaml.load(text, Loader=strict_yaml_loader())
    except yaml.YAMLError as e:
        raise ValueError(f"sidecar {path} is not valid YAML: {e}") from e
    if data is None:
        raise ValueError(f"sidecar {path} is empty")
    try:
        return Sidecar.from_dict(data)
    except ValueError as e:
        raise ValueError(f"sidecar {path}: {e}") from e


class _SidecarDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        # Shared lists in Python must become independent YAML sequences.
        return True


# Also quote strings like "1e3" that SafeDumper alone would emit unquoted.
_SidecarDumper.add_implicit_resolver(
    "tag:yaml.org,2002:float", _FLOAT, list("-+0123456789.")
)


def _sidecar_text(sidecar: Sidecar) -> str:
    text = yaml.dump(
        sidecar.to_dict(),
        Dumper=_SidecarDumper,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
    )
    _validate_output(text)
    return text


def _validate_output(text: str) -> None:
    """Check the serialized form before publishing, including user metadata."""
    try:
        Sidecar.from_dict(yaml.load(text, Loader=strict_yaml_loader()))
    except yaml.YAMLError as e:
        raise ValueError(f"cannot write sidecar: {e}") from e


def _write_sidecar(sidecar: Sidecar, path: Path, *, overwrite: bool) -> None:
    text = _sidecar_text(sidecar)
    with destination_lock(path):
        check_pending_save(path)
        _write_text(path, text, overwrite=overwrite)


def dump_sidecar(sidecar: Sidecar, path: str | Path) -> None:
    """Atomically replace ``path`` with a sidecar serialized as YAML.

    This generates YAML without comments. Existing content is replaced only
    after serialization and writing succeed. A hidden writer lock is retained.
    """
    _write_sidecar(sidecar, Path(path), overwrite=True)


def _same_yaml_value(old: Any, new: Any) -> bool:
    """Keep scalar types distinct even inside collections (True == 1 == 1.0)."""
    if type(old) is not type(new):
        return False
    if isinstance(old, Mapping):
        return old.keys() == new.keys() and all(
            _same_yaml_value(old[k], new[k]) for k in old
        )
    if isinstance(old, list):
        return len(old) == len(new) and all(
            _same_yaml_value(a, b) for a, b in zip(old, new, strict=True)
        )
    return old == new


def _merge_into(document: MutableMapping, old: Mapping, new: Mapping) -> None:
    """Make ``document`` say ``new`` by changing only what differs from ``old``.

    ``document`` is the comment-carrying form of the file whose plain content
    is ``old``. Entries that are equal in ``old`` and ``new`` are not touched,
    so their comments and layout survive.
    """
    for key in [k for k in document if k not in new]:
        del document[key]
    for key, value in new.items():
        if key in document and key in old and _same_yaml_value(old[key], value):
            continue
        if (
            isinstance(value, Mapping)
            and isinstance(document.get(key), MutableMapping)
            and isinstance(old.get(key), Mapping)
        ):
            _merge_into(document[key], old[key], value)
        else:
            document[key] = value


def save_sidecar(sidecar: Sidecar, path: str | Path) -> None:
    """Write ``sidecar`` to ``path``, keeping comments in an existing file.

    A new file is written like :func:`dump_sidecar` does. An existing sidecar
    is merged in memory and atomically replaced: only entries whose values
    changed are rewritten, so comments, key order and layout elsewhere survive. This
    needs the ``ruamel.yaml`` package (``pip install ruamel.yaml``); without
    it the file is rewritten from scratch, with a warning. A hidden writer
    lock is retained. An unfinished paired save must be recovered first.
    Invalid or unsupported existing files raise ValueError. Use
    :func:`dump_sidecar` for intentional replacement.
    """
    with destination_lock(path):
        check_pending_save(path)
        path = Path(path)
        if not path.exists():
            _write_text(path, _sidecar_text(sidecar))
            return
        old = load_sidecar(path).to_dict()
        try:
            from ruamel.yaml import YAML
        except ImportError:
            warnings.warn(
                f"rewriting {path} without its comments; install ruamel.yaml "
                "(pip install ruamel.yaml) to keep them",
                stacklevel=2,
            )
            _write_text(path, _sidecar_text(sidecar))
            return
        yaml = YAML()  # round-trip mode: keeps comments, quoting and order
        yaml.preserve_quotes = True
        yaml.indent(mapping=2, sequence=4, offset=2)
        document = yaml.load(path.read_text(encoding="utf-8"))
        _merge_into(document, old, sidecar.to_dict())
        from io import StringIO

        stream = StringIO()
        yaml.dump(document, stream)
        text = stream.getvalue()
        _validate_output(text)
        _write_text(path, text)


def default_sidecar_path(segments: Sequence[Sequence[str | Path]]) -> Path:
    """Where :func:`write_sidecar` puts the sidecar for these files by default.

    Files of one folder get it next to them: ``<stem>.sound.yaml`` for a
    single file, and ``<first stem>-<last stem>.sound.yaml`` for several.

    Files of several folders get it in the folder that holds them all, named
    after the first and the last of what is in that folder: for the files in
    ``take1/`` to ``take9/`` that is ``take1-take9.sound.yaml`` beside those
    folders.
    """
    files = [Path(f) for segment in segments for f in segment]
    first, last = files[0], files[-1]
    if len(files) == 1:
        return first.with_name(first.stem + SIDECAR_SUFFIX)
    if len({os.path.abspath(f.parent) for f in files}) == 1:
        return first.with_name(f"{first.stem}-{last.stem}{SIDECAR_SUFFIX}")
    folder = Path(os.path.commonpath([os.path.abspath(f.parent) for f in files]))
    # What each end is called where the sidecar is: a folder there, or a file.
    ends = [
        Path(Path(os.path.abspath(f)).relative_to(folder).parts[0]).stem
        for f in (first, last)
    ]
    stem = ends[0] if ends[0] == ends[1] else f"{ends[0]}-{ends[1]}"
    return folder / (stem + SIDECAR_SUFFIX)


def _natural_key(path: Path) -> list[list[Any]]:
    """Sort key that puts ``rec2`` before ``rec10``, folder by folder."""
    return [
        [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", part)]
        for part in path.parts
    ]


def expand_files(paths: Sequence[str | Path]) -> list[Path]:
    """The audio files that ``paths`` stand for, each once, in natural order.

    A file stands for itself. A folder stands for the audio files in it and
    in the folders in it, as far down as they go; those are told by their
    extension (:data:`~sound.AUDIO_SUFFIXES`). Sidecars, and files and folders whose
    name starts with a dot, are left out.
    """
    found: dict[Path, None] = {}
    for given in paths:
        given = Path(given)
        if not given.is_dir():
            found[given] = None
            continue
        for directory, folders, names in os.walk(given):
            folders[:] = [f for f in folders if not f.startswith(".")]
            for name in names:
                path = Path(directory, name)
                if not name.startswith(".") and path.suffix.lower() in AUDIO_SUFFIXES:
                    found[path] = None
    unique: dict[str, Path] = {}
    for path in found:
        unique.setdefault(os.path.abspath(path), path)
    return sorted(unique.values(), key=lambda p: _natural_key(Path(os.path.abspath(p))))


def arrange_files(paths: Sequence[str | Path]) -> list[list[Path]]:
    """Arrange audio files into the segments of one recording.

    This is for the files of a recorder that starts a new file every so often,
    writes each channel to a file of its own, or does both. What it returns
    can be given to :func:`write_sidecar` as it is.

    Parameters
    ----------
    paths :
        Audio files and folders. A folder stands for all audio files in it
        and in the folders in it; see :func:`expand_files`.

    Returns
    -------
    list of list of Path
        One list of files per segment. The segments are in natural order of
        their names (``rec2`` before ``rec10``), folder by folder.

    Notes
    -----
    Files are put together in one segment, as channels recorded at the same
    time, when they are in the same folder and say that they start at the same
    moment, with the same number of frames and the same sample rate. Files
    that do not say when they start are never put together: nothing tells
    that they belong together. Every other file is a segment by itself.

    This is a first arrangement, by what the files say. Look at it before you
    rely on it: a recorder that stamps its files to the second gives two short
    files of the same second and the same length the same start.
    """
    segments: list[list[Path]] = []
    simultaneous: dict[tuple[Any, ...], list[Path]] = {}
    for path in expand_files(paths):
        key = None
        try:
            with AudioFile(path) as af:
                if af.start_datetime is not None:
                    key = (
                        os.path.abspath(path.parent),
                        af.start_datetime,
                        af.nframes,
                        af.samplerate,
                    )
        except Exception:  # an unreadable file is said to be so when it is opened
            key = None
        if key is not None and key in simultaneous:
            simultaneous[key].append(path)
            continue
        segments.append([path])
        if key is not None:
            simultaneous[key] = segments[-1]
    return segments


def relative_file_name(file: str | Path, sidecar_path: str | Path) -> str:
    """``file`` as a sidecar at ``sidecar_path`` should name it.

    Sidecars name their files relative to their own directory, with forward
    slashes on every platform.
    """
    directory = Path(sidecar_path).parent.resolve()
    return Path(os.path.relpath(Path(file).resolve(), directory)).as_posix()


def write_sidecar(
    files: str | Path | Sequence[str | Path | Sequence[str | Path] | Segment],
    path: str | Path | None = None,
    *,
    overwrite: bool = False,
    kind: str = "recording",
    nframes: int | None = None,
    timing: str = TIMING_CONTIGUOUS,
    fill: float | None = None,
    samplerate: float | None = None,
    start: DateTimeLike | None = None,
    timezone: str | None = None,
    channels: Sequence[Channel | str] | None = None,
    metadata: Mapping[str, Any] | None = None,
    usermetadata: Mapping[str, Any] | None = None,
) -> Path:
    """Create a sidecar file for one or more audio files.

    To give ``rec.wav`` a measured sample rate::

        write_sidecar("rec.wav", samplerate=47998.7)

    writes ``rec.sound.yaml`` next to it. Pass the returned sidecar path to
    :func:`open_sound` to use the measured rate.

    Parameters
    ----------
    files :
        One audio file, or a list of segments in time order. A segment is a
        file, a list of files whose channels are stacked, or a
        :class:`Segment` when it needs its own start time.
    path :
        Where to write the sidecar. By default it goes next to the first
        audio file: ``<stem>.sound.yaml`` for a single file, which pairs the
        two by name, and ``<first stem>-<last stem>.sound.yaml`` for several
        files, e.g. ``LS_50331-LS_50332.sound.yaml``. For a recording you
        will keep, a descriptive name of your own is better.
    overwrite :
        Replace an existing sidecar. Off by default, because rewriting loses
        any comments and hand edits in the existing file.
    kind, nframes :
        A recording (default) or a sequence with digital silence between
        segments. The length in frames defaults to the last segment's end.
    timing, fill, samplerate, start, timezone, channels, metadata, usermetadata :
        The sidecar's fields; see the module documentation. Anything left out
        is not written, so the files' own values apply. ``start`` is a
        ``datetime``, ISO 8601 text or ``numpy.datetime64`` (see
        :data:`DateTimeLike`); without an offset it is in ``timezone``,
        which is an IANA name or a fixed offset such as ``"+01:00"``.

    Returns
    -------
    Path
        The path of the sidecar that was written.

    Raises
    ------
    FileExistsError
        The sidecar exists and ``overwrite`` is false.
    ValueError
        A field has an invalid value.
    """
    if isinstance(files, (str, Path)):
        files = [files]
    groups: list[tuple[list[Path], dt.datetime | None, int | None]] = []
    for item in files:
        if isinstance(item, Segment):
            groups.append(([Path(f) for f in item.files], item.start, item.offset))
        elif isinstance(item, (str, Path)):
            groups.append(([Path(item)], None, None))
        else:
            groups.append(([Path(f) for f in item], None, None))
    if not groups or not all(names for names, _, _ in groups):
        raise ValueError("write_sidecar needs at least one audio file per segment")
    if path is None:
        path = default_sidecar_path([names for names, _, _ in groups])
    else:
        path = Path(path)
    if path.exists() and not overwrite:
        raise FileExistsError(
            f"{path} already exists; pass overwrite=True to replace it"
        )
    sidecar = Sidecar(
        segments=tuple(
            Segment(
                tuple(relative_file_name(f, path) for f in names), segment_start, offset
            )
            for names, segment_start, offset in groups
        ),
        kind=kind,
        nframes=nframes,
        timing=timing,
        fill=fill,
        samplerate=samplerate,
        start=None if start is None else as_datetime(start, "start"),
        timezone=timezone,
        channels=(
            None
            if channels is None
            else tuple(Channel(c) if isinstance(c, str) else c for c in channels)
        ),
        metadata={} if metadata is None else metadata,
        usermetadata={} if usermetadata is None else usermetadata,
    )
    _write_sidecar(sidecar, path, overwrite=overwrite)
    return path


# ---------------------------------------------------------------------------
# Opening a recording
# ---------------------------------------------------------------------------


def sound_from_sidecar(
    sidecar: Sidecar, directory: str | Path, *, dtype: str = "auto"
) -> Sound:
    """Open the recording that ``sidecar`` describes.

    Parameters
    ----------
    sidecar :
        The description.
    directory :
        Directory that relative file paths are resolved against.
    dtype :
        Passed to every :class:`~sound.AudioFile`.

    Returns
    -------
    Sound
        A :class:`~sound.SegmentedSound` of segments, each an
        :class:`~sound.AudioFile` or, for several files, a
        :class:`~sound.ChannelStackSound`. A single recording segment at zero
        with no explicit total length is returned directly. The result's
        :attr:`~sound.Sound.source_path` is ``None``, as ``sidecar`` need not
        be a file; :func:`open_sound` sets it to the sidecar file.

    Raises
    ------
    FileNotFoundError
        A listed file does not exist.
    ValueError
        The files do not fit together as described.
    """
    directory = Path(directory)
    tz = as_tzinfo(sidecar.timezone)

    def aware(when: dt.datetime | None) -> dt.datetime | None:
        if when is not None and when.tzinfo is None:
            return when.replace(tzinfo=tz)
        return when

    sequence = sidecar.kind == "sequence"
    opened: dict[Path, AudioFile] = {}
    try:
        segments: list[Sound] = []
        starts: list[dt.datetime | None] = []
        for i, segment in enumerate(sidecar.segments):
            files: list[Sound] = []
            for name in segment.files:
                path = directory / name
                audio = opened.get(path)
                if audio is None:
                    check_pending_save(path)
                    if not path.exists():
                        raise FileNotFoundError(f"sidecar lists a missing file: {path}")
                    audio = AudioFile(
                        path, dtype=dtype, samplerate=sidecar.samplerate, timezone=tz
                    )
                    opened[path] = audio
                    check_pending_save(path)
                elif not sequence:
                    # Each recording occurrence gets its own placed time below.
                    # Share only the underlying decoder and source data.
                    audio = copy(audio)
                files.append(audio)
            explicit = aware(segment.start)
            if i == 0 and sidecar.start is not None:
                explicit = aware(sidecar.start)
            embedded = files[0].start_datetime
            start: dt.datetime | None
            if explicit is not None:
                start = explicit
            elif not sequence and (
                i == 0 or (sidecar.timing == TIMING_EMBEDDED and segment.offset is None)
            ):
                start = embedded
            else:
                start = None
            if (
                start is None
                and sidecar.timing == TIMING_EMBEDDED
                and segment.offset is None
            ):
                raise ValueError(
                    f"`timing: embedded` needs a timestamp in {segment.files[0]}, "
                    f"which has none; give segments[{i}] a `start`"
                )
            starts.append(start)
            try:
                if len(files) == 1:
                    segments.append(files[0])
                else:
                    segments.append(ChannelStackSound(files))
            except ValueError as e:
                raise ValueError(f"segments[{i}]: {e}") from e

        anchor = starts[0]
        samplerate = segments[0].samplerate
        offsets = [sidecar.segments[0].offset or 0]
        if offsets[0] and anchor is not None and sidecar.start is None:
            anchor = add_seconds(anchor, -offsets[0] / samplerate)
        for i in range(1, len(segments)):
            previous_end = offsets[-1] + segments[i - 1].nframes
            frame = sidecar.segments[i].offset
            if frame is not None:
                offsets.append(frame)
                continue
            start = starts[i]
            if start is None:
                offsets.append(previous_end)
                continue
            if anchor is None:
                raise ValueError(
                    f"segments[{i}] has a start time but the recording has "
                    f"none; add a top-level `start`"
                )
            offset = round(seconds_between(anchor, start) * samplerate)
            if offset < previous_end:
                raise ValueError(
                    f"segments[{i}] ({sidecar.segments[i].files[0]}) starts "
                    f"{previous_end - offset} frames before segments[{i - 1}] "
                    f"ends; correct its `start`"
                )
            offsets.append(offset)

        if (
            sidecar.channels is not None
            and len(sidecar.channels) != segments[0].nchannels
        ):
            raise ValueError(
                f"`channels` describes {len(sidecar.channels)} channels but "
                f"the recording has {segments[0].nchannels}"
            )
        sound: Sound
        if (
            not sequence
            and len(segments) == 1
            and not offsets[0]
            and sidecar.nframes is None
        ):
            sound = segments[0]
        else:
            try:
                sound = SegmentedSound(
                    segments,
                    offsets,
                    fill=sidecar.fill,
                    channels=sidecar.channels,
                    kind=sidecar.kind,
                    nframes=sidecar.nframes,
                    start_datetime=anchor,
                )
            except ValueError as e:
                message = str(e).replace("at child", "at segment")
                raise ValueError(f"the segments do not fit together: {message}") from e
        # A one-segment recording can be a file or stack, not a SegmentedSound.
        # Its root policy must still reflect the sidecar's fill setting.
        sound._set_fill(sidecar.fill)
        metadata = {} if sequence else dict(segments[0].metadata)
        metadata.update(sidecar.metadata)
        if sidecar.usermetadata:
            metadata["usermetadata"] = dict(sidecar.usermetadata)
        # Sequence children describe sources and may occur at many offsets.
        if not sequence:
            for segment_sound, offset in zip(segments, offsets, strict=True):
                placed = (
                    None if anchor is None else add_seconds(anchor, offset / samplerate)
                )
                own = segment_sound.start_datetime
                moved = (placed is None) != (own is None) or (
                    placed is not None
                    and own is not None
                    and in_utc(placed) != in_utc(own)
                )
                if isinstance(segment_sound, AudioFile) and moved:
                    segment_sound.sources = {
                        **segment_sound.sources,
                        "start_datetime": "sidecar",
                    }
                segment_sound._start_datetime = placed
        sound._start_datetime = anchor
        sound._set_description(channels=sidecar.channels, metadata=metadata)
        # For one segment this is an AudioFile, which would otherwise name its
        # own file; but the description came from the sidecar.
        sound._source_path = None
        for path in opened:
            check_pending_save(path)
        return sound
    except Exception:
        for s in opened.values():
            with suppress(Exception):
                s.close()
        raise


def open_sound(path: str | Path, *, dtype: str = "auto") -> Sound:
    """Open a recording from a sidecar or from a single audio file.

    Pass a ``.yaml`` or ``.yml`` path to apply that description to its listed
    files. Any other path opens the audio file alone, ignoring neighboring
    sidecars. In either case :attr:`~sound.Sound.source_path` is the supplied
    path. Both paths check for unfinished paired saves.

    Parameters
    ----------
    path :
        Sidecar or audio file.
    dtype :
        Dtype of the arrays that reads return; see :class:`~sound.AudioFile`.

    Raises
    ------
    SaveInProgressError
        An active or interrupted paired save needs to finish or be recovered.
    """
    path = Path(path)
    check_pending_save(path)
    if path.suffix.lower() in (".yaml", ".yml"):
        sound = sound_from_sidecar(load_sidecar(path), path.parent, dtype=dtype)
        sound._source_path = path
        return sound
    sound = AudioFile(path, dtype=dtype)
    try:
        check_pending_save(path)
    except BaseException:
        sound.close()
        raise
    return sound
