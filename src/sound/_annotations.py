"""Annotations mark points and intervals in a sound.

See the Sound annotation file format specification (docs/annotation-format.md)
for the version 1 JSON fields, coordinate conventions and layout checks.
Use :func:`~sound.read_annotation_file` to preserve the entire document
when editing. The list from :func:`~sound.read_annotations` omits the
source association and other document properties.
"""

from __future__ import annotations

import csv
import json
import math
import re
import secrets
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import KW_ONLY, dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

from ._annotation_source import AnnotationSource, SourceComparison
from ._datetimes import add_seconds
from ._indices import as_index
from ._metadata import metadata_snapshot
from ._persistence import _write_text, file_lock
from ._sidecar import AUDIO_SUFFIXES, SIDECAR_SUFFIX
from ._slice import SoundSlice
from ._sound import Sound
from ._sources import collect_sources, is_source

ANNOTATIONS_SUFFIX: Final = ".annot.json"
RAVEN_SUFFIX: Final = ".Table.1.selections.txt"
FORMAT: Final = "sound-annotations"
VERSION: Final = 1
_STRINGS: Final = ("label", "note", "id", "level", "parent", "annotator")
_METADATA: Final = ("usermetadata", "extensions")
_KEYS: Final = frozenset(
    (
        "start_frame",
        "stop_frame",
        "low",
        "high",
        "channel",
        "flags",
        *_STRINGS,
        *_METADATA,
    )
)
_FILE_KEYS: Final = frozenset(
    ("format", "version", "annotations", "source", "layout", *_METADATA)
)
_VARIANT = re.compile(r"[A-Za-z0-9_-]+")


def _check_keys(data: dict[str, Any], allowed: frozenset[str]) -> None:
    for key in data:
        if key not in allowed:
            raise ValueError(
                f"unknown key {key!r}. Use usermetadata or extensions for custom fields"
            )


def _check_place(start: Any, stop: Any, low: Any, high: Any) -> None:
    """ValueError if these are not frames and a band of an annotation."""
    if start < 0 or (stop is not None and stop <= start):
        raise ValueError(
            f"an annotation needs frames with 0 <= start < stop; got {start} and {stop}"
        )
    if (low is None) != (high is None):
        raise ValueError("an annotation needs both `low` and `high`, or neither")
    if low is not None and high is not None and not 0 <= low < high <= 0.5:
        raise ValueError(
            f"`low` and `high` are fractions of the sample rate with "
            f"0 <= low < high <= 0.5; got {low} and {high}"
        )


def _json_value(value: Any, where: str) -> Any:
    """Copy JSON values without coercing keys or allowing nonfinite numbers."""
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise ValueError(f"{where} needs string keys")
        return {key: _json_value(v, f"{where}.{key}") for key, v in value.items()}
    if isinstance(value, list):
        return [_json_value(v, where) for v in value]
    if (
        value is None
        or isinstance(value, (str, int))
        or (isinstance(value, float) and math.isfinite(value))
    ):
        return value
    raise ValueError(f"{where} needs finite JSON values, got {value!r}")


class _AnnotationMetadata:
    """Give annotations and documents the same snapshot behaviour as sidecars."""

    def _own_metadata(self) -> None:
        for name in _METADATA:
            value = object.__getattribute__(self, name)
            if not isinstance(value, Mapping):
                raise ValueError(f"{name} must be a mapping")
            try:
                value = _json_value(value, name)
            except RecursionError:
                raise ValueError(
                    f"{name} contains cyclic or excessively deep data"
                ) from None
            if name == "extensions" and any(
                not key.strip() or not isinstance(data, dict)
                for key, data in value.items()
            ):
                raise ValueError("extensions must map nonempty names to objects")
            object.__setattr__(self, name, value)

    def __getattribute__(self, name: str) -> Any:
        value = object.__getattribute__(self, name)
        if name in _METADATA:
            return metadata_snapshot(value, name)
        return value

    def _metadata_json(self) -> dict[str, Any]:
        return {key: dict(data) for key in _METADATA if (data := getattr(self, key))}


@dataclass(frozen=True)
class Annotation(_AnnotationMetadata):
    """A point or interval in a sound.

    Parameters
    ----------
    start, stop :
        Integer frames ``[start, stop)``. Omit ``stop`` for a point. Use
        :meth:`of` to convert real-valued positions.
    low, high :
        The band of frequencies, as fractions of the sample rate; ``None``
        for both is all frequencies.
    channel :
        Index of the channel that is meant; ``None`` is all channels.
    label :
        A short name for what it is.
    note :
        Anything else to say about it.
    usermetadata, extensions :
        User-defined JSON properties and named application objects. Both
        are copied on input and returned as independent snapshots.
    id, level, parent :
        Unique identity, optional level and optional parent ID. An empty
        ID requests a new one. IDs participate in equality comparisons.
    flags :
        Words that say something of it. A string is split at spaces.
    annotator :
        Who made it.
    """

    start: int
    stop: int | None = None
    low: float | None = None
    high: float | None = None
    channel: int | None = None
    label: str = ""
    note: str = ""
    _: KW_ONLY
    id: str = ""
    level: str = ""
    parent: str = ""
    flags: frozenset[str] = frozenset()
    annotator: str = ""
    usermetadata: Mapping[str, Any] = field(default_factory=dict, hash=False)
    extensions: Mapping[str, Any] = field(default_factory=dict, hash=False)

    @property
    def is_point(self) -> bool:
        """Whether the annotation marks a position without a duration."""
        return self.stop is None

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", as_index(self.start, "start"))
        if self.stop is not None:
            object.__setattr__(self, "stop", as_index(self.stop, "stop"))
        self._own_metadata()
        if self.id == "":
            object.__setattr__(self, "id", new_annotation_id())
        if self.channel is not None:
            object.__setattr__(self, "channel", as_index(self.channel, "channel"))
        flags: Iterable[str] = self.flags
        if isinstance(flags, str):  # a string is taken too
            flags = flags.split()
        object.__setattr__(self, "flags", frozenset(flags))
        if any(
            not isinstance(f, str) or not f or f != f.strip() or len(f.split()) != 1
            for f in self.flags
        ):
            raise ValueError(f"a flag is one word; got {sorted(map(str, self.flags))}")
        for name in _STRINGS:
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"`{name}` must be text; got {getattr(self, name)!r}")
        for name in ("id", "level", "parent", "annotator"):
            value = getattr(self, name)
            if value != value.strip() or len(value.splitlines()) > 1:
                raise ValueError(
                    f"`{name}` has no spaces at its ends and no line breaks; "
                    f"got {value!r}"
                )
        if self.id == self.parent:
            raise ValueError(f"an annotation is not a part of itself: {self.id!r}")
        _check_place(self.start, self.stop, self.low, self.high)
        if self.channel is not None and self.channel < 0:
            raise ValueError(f"`channel` must not be negative; got {self.channel}")

    @classmethod
    def of(
        cls,
        sound: Sound,
        start: float,
        stop: float | None = None,
        low: float | None = None,
        high: float | None = None,
        *,
        seconds: bool = False,
        channel: int | None = None,
        label: str = "",
        note: str = "",
        id: str = "",
        level: str = "",
        parent: str = "",
        flags: Iterable[str] = (),
        annotator: str = "",
        usermetadata: Mapping[str, Any] | None = None,
        extensions: Mapping[str, Any] | None = None,
    ) -> Annotation:
        """An annotation of ``sound`` from frames, or seconds, and hertz.

        ``start`` and ``stop`` are frames, or seconds from the start of the
        recording with ``seconds=True``; ``low`` and ``high`` are in hertz.
        Intervals are widened to whole frames. A point (no ``stop``) is
        rounded to the nearest frame, ties to even. A band from 0 to half the
        sample rate, or beyond, is all frequencies. The other arguments are
        the fields of the same names.
        """
        rate = sound.samplerate
        if seconds:
            start *= rate
            if stop is not None:
                stop *= rate
        if stop is None and start < 0:
            raise ValueError("a point must have a nonnegative position")
        band: tuple[float | None, float | None] = (None, None)
        if low is not None or high is not None:
            low = max(low or 0.0, 0.0)
            high = min(rate / 2 if high is None else high, rate / 2)
            if low > 0 or high < rate / 2:
                band = (low / rate, high / rate)
        return cls(
            round(start) if stop is None else math.floor(start),
            None if stop is None else math.ceil(stop),
            *band,
            channel,
            label.strip(),
            note,
            id=id,
            level=level,
            parent=parent,
            flags=frozenset(flags.split() if isinstance(flags, str) else flags),
            annotator=annotator,
            usermetadata={} if usermetadata is None else usermetadata,
            extensions={} if extensions is None else extensions,
        )


@dataclass(frozen=True)
class AnnotationFile(_AnnotationMetadata):
    """All that an annotations file holds; see :func:`read_annotation_file`.

    Parameters
    ----------
    annotations :
        The annotations, in the order of the file.
    usermetadata, extensions :
        Document-wide user properties and named application objects.
    source :
        Layout captured when binding, or ``None`` for an unbound document.
    """

    annotations: tuple[Annotation, ...] = ()
    _: KW_ONLY
    usermetadata: Mapping[str, Any] = field(default_factory=dict, hash=False)
    extensions: Mapping[str, Any] = field(default_factory=dict, hash=False)
    source: AnnotationSource | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "annotations", tuple(self.annotations))
        self._own_metadata()
        _validate_links(self.annotations)
        if self.source is not None:
            self._check_bounds(self.source.nframes, self.source.nchannels)

    @classmethod
    def from_sound(
        cls, sound: Sound, annotations: Iterable[Annotation] = (), **kwargs: Any
    ) -> AnnotationFile:
        """Create a document bound to an audio file or sidecar."""
        return cls(
            tuple(annotations), source=AnnotationSource.from_sound(sound), **kwargs
        )

    def bind(self, sound: Sound) -> AnnotationFile:
        """Return a copy associated with this sound, checking bounds only.

        Review the layout before replacing a previous association. No frame
        or channel coordinates are remapped.
        """
        return replace(self, source=AnnotationSource.from_sound(sound))

    def compare_source(self, sound: Sound) -> SourceComparison:
        """Compare source paths and resolved layouts without reading samples."""
        if self.source is None:
            return SourceComparison("unbound", "document has no source or layout")
        return self.source._compare(sound)

    def _check_bounds(self, nframes: int, nchannels: int) -> None:
        for item in self.annotations:
            end = item.start if item.stop is None else item.stop
            if end > nframes:
                raise ValueError(
                    f"annotation {item.id!r}: frame {end} exceeds {nframes} frames"
                )
            if item.channel is not None and item.channel >= nchannels:
                raise ValueError(
                    f"annotation {item.id!r}: channel {item.channel} outside {nchannels} channels"
                )

    def validate(self, sound: Sound) -> None:
        """Check layout compatibility and bounds, without changing association.

        For an unbound document only bounds can be checked. Points may mark
        the final boundary at ``sound.nframes``. Annotations may span gaps.
        """
        comparison = self.compare_source(sound)
        if comparison.status in ("changed", "different"):
            raise ValueError(
                f"annotation layout {comparison.status}: {comparison.detail}"
            )
        self._check_bounds(sound.nframes, sound.nchannels)

    def __iter__(self) -> Iterator[Annotation]:
        return iter(self.annotations)

    def replace(self, annotation_id: str, **changes: Any) -> AnnotationFile:
        """Return a document with one annotation edited, retaining its ID."""
        if "id" in changes:
            raise ValueError("an edit must preserve the annotation id")
        items = list(self.annotations)
        for index, item in enumerate(items):
            if item.id == annotation_id:
                items[index] = replace(item, **changes)
                return replace(self, annotations=tuple(items))
        raise KeyError(annotation_id)

    def write(self, path: str | Path) -> Path:
        """Write the whole document, including its metadata and extensions."""
        return write_annotations(path, self)


def _validate_links(annotations: Iterable[Annotation]) -> None:
    """Validate the parent forest in linear time, including deep hierarchies."""
    parents: dict[str, str] = {}
    for number, item in enumerate(annotations, 1):
        if not item.id:
            raise ValueError(f"annotation {number}: missing id")
        if item.id in parents:
            raise ValueError(
                f"annotation {number}: id {item.id!r} is taken more than once"
            )
        parents[item.id] = item.parent
    checked: set[str] = set()
    for child in parents:
        path: set[str] = set()
        current = child
        while current and current not in checked:
            if current in path:
                raise ValueError(f"parent cycle involving {current!r}")
            if current not in parents:
                raise ValueError(f"annotation {child!r}: unknown parent {current!r}")
            path.add(current)
            current = parents[current]
        checked.update(path)


def annotations_path(recording: str | Path, variant: str | None = None) -> Path:
    """Where the annotations of the recording at ``recording`` are kept.

    Append ``.annot.json`` to the complete filename, giving distinct names
    for audio files and sidecars.

    Parameters
    ----------
    recording :
        The recording: an audio file or a sidecar. An annotations file is
        returned as it is.
    variant :
        For annotations kept apart from the others, for instance those of one
        of several annotators: ``night.wav.joan.annot.json`` for ``"joan"``.
        Letters, digits, ``_`` and ``-`` only.
    """
    recording = Path(recording)
    name = recording.name
    if name.lower().endswith(ANNOTATIONS_SUFFIX):
        return recording  # it is one already
    if variant is not None and not _VARIANT.fullmatch(variant):
        raise ValueError(
            f"a variant has letters, digits, `_` and `-` only; got {variant!r}"
        )
    if variant is not None:
        name = f"{name}.{variant}"
    return recording.with_name(name + ANNOTATIONS_SUFFIX)


def new_annotation_id(taken: Iterable[str] = ()) -> str:
    """A new ``id`` for an annotation: 32 hex digits, none of ``taken``."""
    taken = set(taken)
    while True:
        candidate = secrets.token_hex(16)
        if candidate not in taken:
            return candidate


def _number(
    where: str, text: str, kind: type, *, integer_limit: int | None = None
) -> Any:
    """A number from a cell of a table; ``None`` for an empty cell."""
    text = text.strip()
    if not text:
        return None
    try:
        if kind is float:
            value = float(text)
            if not math.isfinite(value):
                raise ValueError
            return value
        # Decimal cells are parsed exactly; never round through binary float.
        exact = Decimal(text)
        if not exact.is_finite() or exact != exact.to_integral_value():
            raise ValueError
    except (ValueError, InvalidOperation, OverflowError):
        raise ValueError(f"{where}: {text!r} is not a number") from None
    if integer_limit is not None and exact.copy_abs() > integer_limit:
        # Reject huge channel exponents before allocating a huge Python integer.
        raise ValueError(
            f"{where}: channel {text}, but the recording has {integer_limit}"
        )
    return int(exact)


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _real(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _from_json(item: Any) -> Annotation:
    """An annotation from its object in a file; ValueError says what is wrong."""
    if not isinstance(item, dict):
        raise ValueError(f"an annotation is an object; got {item!r}")
    _check_keys(item, _KEYS)
    if not item.get("id"):
        raise ValueError("id must be nonempty text")
    for name in ("start_frame", "stop_frame"):
        if name == "stop_frame" and name in item and item[name] is None:
            continue
        if not _whole(item.get(name)):
            raise ValueError(f"`{name}` must be a whole number of frames")
    for name in ("low", "high"):
        if item.get(name) is not None and not _real(item[name]):
            raise ValueError(f"`{name}` must be a number; got {item[name]!r}")
    if item.get("channel") is not None and not _whole(item["channel"]):
        raise ValueError(f"`channel` must be a whole number; got {item['channel']!r}")
    flags = item.get("flags", [])
    if not isinstance(flags, list):
        raise ValueError(f"`flags` must be a list of words; got {flags!r}")
    return Annotation(
        item["start_frame"],
        item["stop_frame"],
        None if item.get("low") is None else float(item["low"]),
        None if item.get("high") is None else float(item["high"]),
        item.get("channel"),
        flags=frozenset(flags),
        **{name: item.get(name, "") for name in _STRINGS},
        **{name: item.get(name, {}) for name in _METADATA},
    )


def _to_json(a: Annotation) -> dict[str, Any]:
    """The object of an annotation in a file, without what is empty."""
    item: dict[str, Any] = {
        "start_frame": as_index(a.start, "start"),
        "stop_frame": None if a.stop is None else as_index(a.stop, "stop"),
    }
    if a.low is not None and a.high is not None:
        item["low"], item["high"] = float(a.low), float(a.high)
    if a.channel is not None:
        item["channel"] = as_index(a.channel, "channel")
    for name in _STRINGS:
        if getattr(a, name):
            item[name] = getattr(a, name)
    if a.flags:
        item["flags"] = sorted(a.flags)
    item.update(a._metadata_json())
    return item


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous JSON before the decoder discards repeated keys."""
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def _finite_number(text: str) -> float:
    """Check both nonstandard constants and overflowing exponents."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"expected a finite number, got {text}")
    return value


def read_annotation_file(
    path: str | Path, *, sound: Sound | None = None
) -> AnnotationFile:
    """Read an annotation document, including its source and metadata.

    Parameters
    ----------
    path :
        An annotations file (``.annot.json``).
    sound :
        If given, call :meth:`AnnotationFile.validate` against this sound.
        Reading without it never opens or checks the named audio files.

    Raises
    ------
    ValueError
        The file is not an annotations file, is of a later version, or an
        annotation in it does not hold what an annotation needs. The message
        says which annotation, counted from 1.
    """
    path = Path(path)
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(
                f,
                object_pairs_hook=_unique_object,
                parse_constant=_finite_number,
                parse_float=_finite_number,
            )
    except ValueError as e:
        raise ValueError(f"{path}: not JSON: {e}") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"{path}: not a file of annotations (no format {FORMAT!r})")
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError(f"{path}: the version must be a whole number; got {version!r}")
    if version > VERSION:
        raise ValueError(
            f"{path}: written as version {version}, by a later version of "
            f"sound than this one, which reads up to version {VERSION}"
        )
    try:
        _check_keys(data, _FILE_KEYS)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None
    items = data.get("annotations", [])
    if not isinstance(items, list):
        raise ValueError(f"{path}: `annotations` must be a list")
    annotations: list[Annotation] = []
    for number, item in enumerate(items, 1):
        try:
            annotations.append(_from_json(item))
        except (TypeError, ValueError, OverflowError) as e:
            raise ValueError(f"{path}, annotation {number}: {e}") from None
    try:
        document = AnnotationFile(
            tuple(annotations),
            source=AnnotationSource._from_json(path.parent, data),
            **{name: data.get(name, {}) for name in _METADATA},
        )
        if sound is not None:
            document.validate(sound)
        return document
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None


def read_annotations(path: str | Path) -> list[Annotation]:
    """Read the annotations in the file at ``path``, in the order of the file.

    The annotations of :func:`read_annotation_file`, which raises what this
    raises. For editing, read the full document to retain file metadata.
    """
    return list(read_annotation_file(path).annotations)


def _dumps(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except TypeError as e:
        raise ValueError(f"cannot be written in JSON: {e}") from None


def _document_sources(document: AnnotationFile) -> set[Path]:
    """Protect the recorded layout even when the audio is offline."""
    source = document.source
    if source is None:
        return set()
    paths = {source.path}
    paths.update(track.path for segment in source.segments for track in segment.files)
    return paths


def write_annotations(
    path: str | Path,
    annotations: Iterable[Annotation] | AnnotationFile,
) -> Path:
    """Write ``annotations`` to the file at ``path``, replacing what is there.

    They are written in the order given, one per line, the fractions with all
    their digits so that they are read back as they were. Replacement is
    atomic. A hidden lock file remains beside the document.

    Parameters
    ----------
    path :
        The file to write. Use :func:`annotations_path` for the conventional
        name. Extensions in :data:`sound.AUDIO_SUFFIXES`, as well as
        ``.wave``, ``.yaml`` and ``.yml``, are reserved.
    annotations :
        Pass an :class:`AnnotationFile` to retain the source and document
        metadata. An iterable of annotations produces an unbound document.

    Returns
    -------
    Path
        The path of the file that was written.

    Raises
    ------
    ValueError
        The destination is reserved or is part of the bound source, IDs or
        parent links are invalid, or values cannot be represented in JSON.
    """
    path = Path(path)
    if path.suffix.lower() in AUDIO_SUFFIXES or path.suffix.lower() in (
        ".wave",
        ".yaml",
        ".yml",
    ):
        raise ValueError(
            f"cannot write annotations to an audio or sidecar path: {path}"
        )
    metadata = {}
    if isinstance(annotations, AnnotationFile):
        if is_source(path, _document_sources(annotations)):
            raise ValueError(f"cannot replace a source file with annotations: {path}")
        if annotations.source is not None:
            metadata.update(annotations.source._to_json(path.parent))
        metadata.update(annotations._metadata_json())
        annotations = annotations.annotations
    annotations = list(annotations)
    _validate_links(annotations)
    lines = [
        "{",
        f' "format": {_dumps(FORMAT)},',
        f' "version": {VERSION},',
    ]
    for name, value in metadata.items():
        lines.append(f" {_dumps(name)}: {_dumps(value)},")
    items = [f"  {_dumps(_to_json(a))}" for a in annotations]
    if items:
        lines += [' "annotations": [', ",\n".join(items), " ]"]
    else:
        lines.append(' "annotations": []')
    lines.append("}")
    with file_lock(path):
        _write_text(path, "\n".join(lines) + "\n")
    return path


def annotation_table(
    annotations: Iterable[Annotation] | str | Path, sound: Sound
) -> list[dict[str, Any]]:
    """Annotations in seconds, hertz and clock time, as ``sound`` says now.

    Parameters
    ----------
    annotations :
        Annotations, or the path of a file of them.
    sound :
        The recording they are of. Its sample rate and start time, as its
        files or its sidecar give them now, are what the frames and fractions
        are converted with.

    Returns
    -------
    list of dict
        One per annotation, with the keys ``start_s``, ``stop_s``,
        ``duration_s`` (seconds from the start of the recording), ``low_hz``,
        ``high_hz`` (the band, which is all frequencies when the annotation
        names none), ``start_datetime``, ``stop_datetime`` (``None`` if the
        recording does not say when it starts), ``channel`` (the name, or
        ``None`` for all), ``label`` and ``note``, and the structure of
        the annotation as it is in the file: ``id``, ``level``, ``parent``,
        ``flags`` (a sorted tuple) and
        ``annotator``. The ``usermetadata`` and ``extensions`` columns contain
        dictionaries. Points have ``None`` for the stop time, stop datetime
        and duration.
    """
    if isinstance(annotations, (str, Path)):
        annotations = read_annotation_file(annotations, sound=sound)
    elif isinstance(annotations, AnnotationFile):
        annotations.validate(sound)
    rate, when = sound.samplerate, sound.start_datetime
    table = []
    for a in annotations:
        start = a.start / rate
        stop = None if a.stop is None else a.stop / rate
        channel: int | str | None = a.channel
        if a.channel is not None and a.channel < sound.nchannels:
            channel = sound.channel_names[a.channel]
        table.append(
            {
                "start_s": start,
                "stop_s": stop,
                "duration_s": None if stop is None else stop - start,
                "low_hz": 0.0 if a.low is None else a.low * rate,
                "high_hz": rate / 2 if a.high is None else a.high * rate,
                "start_datetime": when and add_seconds(when, start),
                "stop_datetime": None
                if stop is None
                else when and add_seconds(when, stop),
                "channel": channel,
                "label": a.label,
                "note": a.note,
                "id": a.id,
                "usermetadata": dict(a.usermetadata),
                "extensions": dict(a.extensions),
                "level": a.level,
                "parent": a.parent,
                "flags": tuple(sorted(a.flags)),
                "annotator": a.annotator,
            }
        )
    return table


# ---------------------------------------------------------------------------
# For Raven
# ---------------------------------------------------------------------------


def raven_selections_path(recording: str | Path) -> Path:
    """Where a selection table of Raven for a recording is written by default.

    Next to it, under the name that Raven gives such tables:
    ``night.Table.1.selections.txt`` for ``night.wav``.
    """
    path = Path(recording)
    for suffix in (ANNOTATIONS_SUFFIX, SIDECAR_SUFFIX):
        if path.name.lower().endswith(suffix):
            return path.with_name(path.name[: -len(suffix)] + RAVEN_SUFFIX)
    return path.with_name(path.stem + RAVEN_SUFFIX)


def file_samplerate(sound: Sound) -> float:
    """The sample rate that the files of ``sound`` state themselves.

    It is the rate of ``sound`` unless a sidecar replaces it, and it is what
    a program that knows nothing of sidecars takes the files to have. Use it
    to turn times written by such programs (Praat TextGrids, Raven tables)
    into frames, as ``round(seconds * file_samplerate(sound))``, and as the
    rate to play the files at. :attr:`Sound.samplerate` is the true rate, for
    turning frames into seconds of real time.

    For a recording of several files it is the rate of the first.
    A slice uses its original sound's file rate. A materialized copy
    has no backing file and uses its effective sample rate.
    """
    seen: Any = sound
    while seen is not None:
        if isinstance(seen, SoundSlice):
            seen = seen.source
            continue
        nominal = getattr(seen, "nominal_samplerate", None)
        if nominal:
            return float(nominal)
        children = getattr(seen, "children", ())
        seen = children[0] if children else None
    return sound.samplerate


def _recorded_before(sound: Sound, frame: int) -> int:
    """How many frames were recorded before ``frame``: gaps are left out."""
    return sum(
        max(0, min(extent.stop, frame) - extent.start) for extent in sound.coverage
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _raven_columns(annotation: Annotation) -> dict[str, str]:
    """Interpret the Raven extension only when exporting a selection table."""
    columns = annotation.extensions.get("raven", {}).get("columns", {})
    if not isinstance(columns, dict):
        raise ValueError("extensions.raven.columns must be an object")
    for name, value in columns.items():
        if (
            not name
            or name != name.strip()
            or "\t" in name
            or len(name.splitlines()) != 1
            or name in (*_RAVEN_PLACE, "Label", "Note")
        ):
            raise ValueError(f"invalid or reserved Raven column {name!r}")
        if (
            not isinstance(value, str)
            or "\t" in value
            or (value and value.splitlines() != [value])
        ):
            raise ValueError(f"Raven column {name!r} must contain a single text cell")
    return columns


def write_raven_selections(
    path: str | Path,
    annotations: Iterable[Annotation] | str | Path,
    sound: Sound,
    *,
    samplerate: float | None = None,
    overwrite: bool = False,
) -> Path:
    """Write annotations as a selection table that Raven opens.

    The table is a snapshot in seconds and hertz, for use in Raven (Raven Pro
    and Raven Lite, of the Cornell Lab of Ornithology) and in what reads its
    tables. The annotations file stays what is kept.

    Parameters
    ----------
    path :
        The table to write, by convention ``<name>.Table.1.selections.txt``;
        see :func:`raven_selections_path`. The suffix must be ``.txt`` (any case).
    annotations :
        Annotations, or the path of a file of them.
    sound :
        The recording they are of.
    samplerate :
        The sample rate to convert frames and fractions with. By default the
        rate that the files state themselves, and not one that a sidecar
        replaces it with: Raven reads the files and knows nothing of the
        sidecar, so only then are the selections where they belong when the
        table is opened on the recording in Raven. Pass
        ``sound.samplerate`` for seconds and hertz as the sidecar has them.
    overwrite :
        Replace an existing table only if True. Source audio, sidecars and
        the input annotation path are protected even when True. A hidden
        lock file remains beside the table.

    Returns
    -------
    Path
        The path of the table that was written.

    Raises
    ------
    FileExistsError
        The table exists and replacement was not requested.
    ValueError
        The filename is invalid, the destination is a source file, or
        the annotations cannot be exported.

    Notes
    -----
    Point annotations raise ``ValueError``. Filter them out explicitly to
    export intervals alone. This interchange omits IDs, parent links,
    user metadata and extensions other than ``raven.columns``.

    Times are counted as Raven counts them when it opens the files of a
    recording one after the other: without the gaps between them. A selection
    is of one channel in Raven; an annotation of all channels is written as
    one of the first. The label is in the column ``Label``, which is where
    notelab and other programs that read these tables look for it, and the
    note in ``Note``. Additional Raven columns follow.
    """
    path = Path(path)
    if path.suffix.lower() != ".txt":
        raise ValueError("a Raven selection table requires a .txt filename")
    _, sources = collect_sources(sound)
    if isinstance(annotations, (str, Path)):
        sources.add(Path(annotations))
        annotations = read_annotation_file(annotations)
    if isinstance(annotations, AnnotationFile):
        annotations.validate(sound)
        sources.update(_document_sources(annotations))
    if is_source(path, sources):
        raise ValueError(f"cannot replace a source file with a Raven table: {path}")
    annotations = list(annotations)
    rate = file_samplerate(sound) if samplerate is None else float(samplerate)
    columns = [_raven_columns(a) for a in annotations]
    extra = dict.fromkeys(name for row in columns for name in row)
    header = [*_RAVEN_PLACE, "Label", "Note", *extra]
    lines = ["\t".join(header)]
    for number, (a, row) in enumerate(zip(annotations, columns, strict=True), 1):
        if a.stop is None:
            raise ValueError(
                f"cannot export point annotation {a.id!r} as a Raven interval"
            )
        low = 0.0 if a.low is None else a.low * rate
        high = rate / 2 if a.high is None else a.high * rate
        cells = [
            str(number),
            "Spectrogram 1",
            str(1 if a.channel is None else a.channel + 1),
            f"{_recorded_before(sound, a.start) / rate:.9f}",
            f"{_recorded_before(sound, a.stop) / rate:.9f}",
            f"{low:.3f}",
            f"{high:.3f}",
            _one_line(a.label),
            _one_line(a.note),
            *(row.get(name, "") for name in extra),
        ]
        lines.append("\t".join(cells))
    with file_lock(path):
        _write_text(path, "\n".join(lines) + "\n", overwrite=overwrite)
    return path


# Standard columns and the accepted names for labels and notes, in priority order.
_RAVEN_PLACE: Final = (
    "Selection",
    "View",
    "Channel",
    "Begin Time (s)",
    "End Time (s)",
    "Low Freq (Hz)",
    "High Freq (Hz)",
)
_RAVEN_LABEL: Final = ("Label", "Annotation")
_RAVEN_NOTE: Final = ("Note", "Notes")


def _frame_recorded(sound: Sound, recorded: int, *, stop: bool) -> int:
    """The frame of ``sound`` before which ``recorded`` frames were recorded.

    The inverse of :func:`_recorded_before`. A count that falls on the end of
    one extent is that end for a ``stop`` and the start of the next extent for
    a start, so that neither reaches into a gap.
    """
    left = recorded
    extents = sound.coverage
    for i, extent in enumerate(extents):
        length = extent.stop - extent.start
        if left < length or (left == length and (stop or i == len(extents) - 1)):
            return extent.start + left
        left -= length
    return sound.nframes + left  # beyond the end: the caller says so


def read_raven_selections(
    path: str | Path, sound: Sound, *, samplerate: float | None = None
) -> list[Annotation]:
    """Read a selection table of Raven as annotations of ``sound``.

    The inverse of :func:`write_raven_selections`, and a way in for tables
    made by Raven itself or by tools that write its format (Spectrolipi, for
    instance).

    Parameters
    ----------
    path :
        A selection table: text, tab-separated, a header row with at least
        ``Begin Time (s)`` and ``End Time (s)``.
    sound :
        The recording the table is of.
    samplerate :
        The rate to convert seconds and hertz with. By default the rate that
        the files state themselves, as Raven has it; see
        :func:`write_raven_selections`.

    Returns
    -------
    list of Annotation
        In the order of the table. Times are rounded to the nearest frame.
        Times count recorded frames only, as Raven does, and are placed in
        the recording with its gaps. ``Channel`` (counted from 1) becomes
        ``channel`` (counted from 0), or ``None`` for a recording of one
        channel. A band from 0 to half the rate or more is all
        frequencies. The label is taken from ``Label`` or else
        ``Annotation``, the note from ``Note`` or else ``Notes``, and all other
        columns are kept in ``extensions["raven"]["columns"]``. Raven writes a
        selection once for each view. Only its spectrogram row or else its
        first row, is read.

    Raises
    ------
    ValueError
        The table lacks the time columns, or a row does not hold a selection
        of this recording. The message says which row.
    """
    path = Path(path)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")  # what Raven on Windows writes
    rows = list(csv.reader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE))
    if not rows:
        return []
    names = [n.strip() for n in rows[0]]
    if not all(names) or len(set(names)) != len(names):
        raise ValueError(f"{path}: Raven column names must be nonempty and unique")
    for needed in ("Begin Time (s)", "End Time (s)"):
        if needed not in names:
            raise ValueError(f"{path}: a selection table needs the column {needed!r}")
    label_column = next((n for n in _RAVEN_LABEL if n in names), None)
    note_column = next((n for n in _RAVEN_NOTE if n in names), None)
    taken = {*_RAVEN_PLACE, label_column, note_column}
    rate = file_samplerate(sound) if samplerate is None else float(samplerate)
    nyquist = rate / 2

    chosen: dict[str, tuple[int, dict[str, str]]] = {}
    order: list[str] = []
    for number, values in enumerate(rows[1:], 2):
        if not any(v.strip() for v in values):
            continue
        cell = dict(zip(names, values, strict=False))
        selection = cell.get("Selection", "").strip() or f"line {number}"
        if selection not in chosen:
            order.append(selection)
            chosen[selection] = (number, cell)
        elif "spectrogram" in cell.get("View", "").lower() and (
            "spectrogram" not in chosen[selection][1].get("View", "").lower()
        ):
            chosen[selection] = (number, cell)

    annotations = []
    for selection in order:
        number, cell = chosen[selection]
        where = f"{path}, line {number}"
        begin = _number(
            f"{where}, Begin Time (s)", cell.get("Begin Time (s)", ""), float
        )
        end = _number(f"{where}, End Time (s)", cell.get("End Time (s)", ""), float)
        if begin is None or end is None:
            raise ValueError(f"{where}: the begin and end time are needed")
        low = _number(f"{where}, Low Freq (Hz)", cell.get("Low Freq (Hz)", ""), float)
        high = _number(
            f"{where}, High Freq (Hz)", cell.get("High Freq (Hz)", ""), float
        )
        channel = _number(
            f"{where}, Channel",
            cell.get("Channel", ""),
            int,
            integer_limit=sound.nchannels,
        )
        if channel is not None:
            if not 1 <= channel <= sound.nchannels:
                raise ValueError(
                    f"{where}: channel {channel}, but the recording has "
                    f"{sound.nchannels}"
                )
            channel = None if sound.nchannels == 1 else channel - 1
        start = _frame_recorded(sound, round(begin * rate), stop=False)
        stop = _frame_recorded(sound, round(end * rate), stop=True)
        if not 0 <= start < stop <= sound.nframes:
            raise ValueError(
                f"{where}: {begin} to {end} s is not a stretch of the recording"
            )
        band: tuple[float | None, float | None] = (None, None)
        low, high = (
            max(low or 0.0, 0.0),
            min(nyquist if high is None else high, nyquist),
        )
        if low > 0 or high < nyquist:
            band = (low / rate, high / rate)
        columns = {n: v for n, v in cell.items() if n not in taken}
        try:
            annotations.append(
                Annotation(
                    start,
                    stop,
                    *band,
                    channel,
                    cell.get(label_column, "").strip() if label_column else "",
                    cell.get(note_column, "") if note_column else "",
                    extensions={"raven": {"columns": columns}} if columns else {},
                )
            )
        except ValueError as e:
            raise ValueError(f"{where}: {e}") from None
    return annotations
