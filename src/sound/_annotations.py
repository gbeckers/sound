"""Annotations — marked stretches of a recording, kept in a file beside it.

An annotation is a stretch of time, optionally between two frequencies and in
one channel, with a label and a note. The annotations of a recording are kept
in a JSON file next to it, named ``<stem>.annot.json``: ``night.annot.json``
for ``night.wav`` or ``night.sound.yaml``. It is plain UTF-8 text, written
with one annotation per line, so that a change to an annotation is a change to
one line where git or diff compares two versions::

    {
     "format": "sound-annotations",
     "version": 1,
     "snap": {"threshold_db": 12.0, "min_gap": 0.005, ...},
     "annotations": [
      {"start_frame": 481200, "stop_frame": 502800, "low": 0.0417, ...},
      {"start_frame": 503000, "stop_frame": 509100, "label": "call"}
     ]
    }

``format`` and ``version``
    Say what the file is. A file of a later version than this library knows
    is not read, rather than read wrongly.
``snap``
    The settings with which edges are found in this recording: what the
    annotator chose for its noise and background. An object of names and
    values that belongs to the program that finds the edges; this library
    keeps it as it is and does not say what is in it. Absent: the defaults
    of that program.
``annotations``
    The annotations, in order. Each has these keys, of which only
    ``start_frame`` and ``stop_frame`` are always there; the others are left
    out when they are empty:

    ``start_frame`` and ``stop_frame``
        The frames ``[start_frame, stop_frame)`` of the recording.
    ``low`` and ``high``
        The band of frequencies, as fractions of the sample rate (0 to 0.5).
        Neither: all frequencies.
    ``channel``
        The index of the channel that is meant. None: all channels.
    ``label`` and ``note``
        A short name for what it is, and anything else to say about it.
    ``id``
        A name of the annotation in its file, unique there; see
        :func:`~sound.new_annotation_id`. Other annotations point to it by it.
    ``level``
        What kind of part it is, such as ``song`` or ``syllable``. Free text:
        the levels and their order are the annotator's, not the library's.
    ``parent``
        The ``id`` of the annotation that it is a part of; see
        :func:`~sound.find_parent`.
    ``flags``
        A list of words that say something of it, such as
        ``["overlapped", "shifted"]``.
    ``edges``
        How its start and stop were placed: ``snap`` (found in the sound),
        ``split`` (found in the sound as one of a run) or ``hand``.
    ``snap``
        The settings with which its edges were found, all of them, so that
        they can be found again even when the defaults have changed since.
        An object of names and values, kept as it is, like that of the file.
    ``floor_db`` and ``floor_from``
        The level of the background, in dB, that its edges were found
        against, and where it was taken from: ``margins`` (of the box drawn)
        or the ``id`` of the noise annotation it was measured in.
    ``rough``
        The rough box its edges were found in, as drawn: an object with
        ``start_frame``, ``stop_frame`` and, if it had a band, ``low`` and
        ``high``. With ``snap`` and ``floor_db`` the same edges can be found
        again, even when the noise has been moved or taken away since.
    ``annotator``
        Who made it.

Other keys, of the file or of an annotation, are kept when it is written
again. Finding edges in a sound is not part of this library: the ``soundlab``
package does that, and the settings under ``snap`` are its
``soundlab.SnapSettings``, as its ``as_dict`` gives them. For a table, in seconds and hertz, see :func:`~sound.annotation_table`; for
Raven, :func:`~sound.write_raven_selections`.

Several people can annotate one recording each in a file of their own,
``night.hanna.annot.json`` beside ``night.wav``: see the ``variant`` of
:func:`~sound.annotations_path`.

Time is in frames and frequency in fractions of the sample rate, and not in
seconds and hertz, because a sidecar can replace the sample rate of a
recording: what was annotated stays where it is in the sound when that
happens. Multiply by the sample rate for hertz and divide by it for seconds,
or let :func:`~sound.annotation_table` do so.

Frames are counted in the recording as it is arranged: if files are added
before an annotation, or a gap before it changes, it is no longer where it
was.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final, NamedTuple

from ._datetimes import add_seconds
from ._indices import as_index
from ._sidecar import SIDECAR_SUFFIX
from ._sound import Sound

ANNOTATIONS_SUFFIX: Final = ".annot.json"
RAVEN_SUFFIX: Final = ".Table.1.selections.txt"
EDGES: Final = frozenset({"", "snap", "split", "hand"})
FORMAT: Final = "sound-annotations"
VERSION: Final = 1
# The keys of an annotation in a file, in the order they are written.
_STRINGS: Final = (
    "label",
    "note",
    "id",
    "level",
    "parent",
    "edges",
    "annotator",
    "floor_from",
)
_KEYS: Final = (
    "start_frame",
    "stop_frame",
    "low",
    "high",
    "channel",
    "label",
    "note",
    "id",
    "level",
    "parent",
    "flags",
    "edges",
    "snap",
    "floor_db",
    "floor_from",
    "rough",
    "annotator",
)
# The keys of a file that are not other keys.
_FILE_KEYS: Final = ("format", "version", "snap", "annotations")
_VARIANT = re.compile(r"[A-Za-z0-9_-]+")


class Box(NamedTuple):
    """Frame interval and frequency band for an annotation's rough box.

    This is a tuple record. Frame types and interval/band ranges are checked
    when the box is attached to an Annotation, including boxes made with
    named-tuple factories such as _make or _replace.
    """

    start: int
    stop: int
    low: float | None = None
    high: float | None = None


def _settings(where: str, value: Any) -> dict[str, Any] | None:
    """A copy of the settings ``value``; ValueError if they are not settings.

    Settings are names with values, and what they mean is not looked at.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError(
            f"{where} must be settings by name (a mapping) or None; got {value!r}"
        )
    if any(not isinstance(name, str) for name in value):
        raise ValueError(f"{where}: the names of settings must be text")
    return dict(value)


def _settings_text(settings: Mapping[str, Any]) -> str:
    """Settings as ``key=value`` words, for a cell of a table."""
    words = []
    for name, value in settings.items():
        if value is None:
            said = "none"
        elif _real(value):
            said = repr(value)
        else:
            said = json.dumps(value, ensure_ascii=False)
        words.append(f"{name}={said}")
    return " ".join(words)


def _check_place(start: Any, stop: Any, low: Any, high: Any) -> None:
    """ValueError if these are not frames and a band of an annotation."""
    if start < 0 or stop <= start:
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


@dataclass(frozen=True)
class Annotation:
    """A marked stretch of a recording.

    Parameters
    ----------
    start, stop :
        Integer frames ``[start, stop)``. Floats, numeric text and booleans
        are rejected; use :meth:`of` for explicit endpoint widening.
    low, high :
        The band of frequencies, as fractions of the sample rate; ``None``
        for both is all frequencies.
    channel :
        Index of the channel that is meant; ``None`` is all channels.
    label :
        A short name for what it is.
    note :
        Anything else to say about it.
    extra :
        Other keys it had in the file it was read from, or other columns of
        the table it was read from. They are written back as they were.
    id, level, parent :
        Its name in the file, what kind of part it is, and the ``id`` of what
        it is a part of; see the module.
    flags :
        Words that say something of it. A string is split at spaces.
    edges :
        How its start and stop were placed: ``""``, ``"snap"``,
        ``"split"`` or ``"hand"``.
    snap :
        The settings with which its edges were found, by name; ``None`` when
        they were not found in the sound. They belong to the program that
        found the edges and are kept as they are: a copy of the mapping
        given, whose values must be ones that JSON holds to be written.
    annotator :
        Who made it.
    floor_db :
        The level of the background, in dB, that its edges were found
        against; ``None`` when they were not found in the sound.
    floor_from :
        Where that level was taken from: ``"margins"``, or the ``id`` of the
        noise annotation it was measured in.
    rough :
        The rough box its edges were found in, as drawn; ``None`` when they
        were not found in the sound. A tuple is taken too.
    """

    start: int
    stop: int
    low: float | None = None
    high: float | None = None
    channel: int | None = None
    label: str = ""
    note: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)
    id: str = ""
    level: str = ""
    parent: str = ""
    flags: frozenset[str] = frozenset()
    edges: str = ""
    # Not hashed: a mapping is not hashable. Equal annotations still hash alike.
    snap: Mapping[str, Any] | None = field(default=None, hash=False)
    annotator: str = ""
    floor_db: float | None = None
    floor_from: str = ""
    rough: Box | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", as_index(self.start, "start"))
        object.__setattr__(self, "stop", as_index(self.stop, "stop"))
        if self.channel is not None:
            object.__setattr__(self, "channel", as_index(self.channel, "channel"))
        if self.rough is not None:
            rough = Box(*self.rough)
            rough = Box(
                as_index(rough.start, "rough.start"),
                as_index(rough.stop, "rough.stop"),
                rough.low,
                rough.high,
            )
            _check_place(*rough)
            object.__setattr__(self, "rough", rough)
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
        if self.floor_db is not None and (
            isinstance(self.floor_db, bool)
            or not isinstance(self.floor_db, (int, float))
            or not math.isfinite(self.floor_db)
        ):
            raise ValueError(f"`floor_db` must be a number; got {self.floor_db!r}")
        for name in ("id", "level", "parent", "annotator", "floor_from"):
            value = getattr(self, name)
            if value != value.strip() or "\n" in value:
                raise ValueError(
                    f"`{name}` has no spaces at its ends and no line breaks; "
                    f"got {value!r}"
                )
        if self.edges not in EDGES:
            raise ValueError(f"`edges` is one of {sorted(EDGES)}; got {self.edges!r}")
        object.__setattr__(self, "snap", _settings("`snap`", self.snap))
        if self.id and self.id == self.parent:
            raise ValueError(f"an annotation is not a part of itself: {self.id!r}")
        _check_place(self.start, self.stop, self.low, self.high)
        if self.channel is not None and self.channel < 0:
            raise ValueError(f"`channel` must not be negative; got {self.channel}")

    @classmethod
    def of(
        cls,
        sound: Sound,
        start: float,
        stop: float,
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
        edges: str = "",
        snap: Mapping[str, Any] | None = None,
        annotator: str = "",
    ) -> Annotation:
        """An annotation of ``sound`` from frames, or seconds, and hertz.

        ``start`` and ``stop`` are frames, or seconds from the start of the
        recording with ``seconds=True``; ``low`` and ``high`` are in hertz.
        The stretch is widened to whole frames. A band from 0 to half the
        sample rate, or beyond, is all frequencies. The other arguments are
        the fields of the same names.
        """
        rate = sound.samplerate
        if seconds:
            start, stop = start * rate, stop * rate
        band: tuple[float | None, float | None] = (None, None)
        if low is not None or high is not None:
            low = max(low or 0.0, 0.0)
            high = min(rate / 2 if high is None else high, rate / 2)
            if low > 0 or high < rate / 2:
                band = (low / rate, high / rate)
        return cls(
            math.floor(start),
            math.ceil(stop),
            *band,
            channel,
            label.strip(),
            note,
            id=id,
            level=level,
            parent=parent,
            flags=frozenset(flags.split() if isinstance(flags, str) else flags),
            edges=edges,
            snap=snap,
            annotator=annotator,
        )


@dataclass(frozen=True)
class AnnotationFile:
    """All that an annotations file holds; see :func:`read_annotation_file`.

    Parameters
    ----------
    annotations :
        The annotations, in the order of the file.
    snap :
        The settings with which edges are found in the recording, by name,
        kept as they are (see :class:`Annotation`); ``None``: the defaults of
        the program that finds them.
    extra :
        Other keys of the file, kept as they were.
    """

    annotations: tuple[Annotation, ...] = ()
    snap: Mapping[str, Any] | None = field(default=None, hash=False)
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "snap", _settings("`snap`", self.snap))


def annotations_path(recording: str | Path, variant: str | None = None) -> Path:
    """Where the annotations of the recording at ``recording`` are kept.

    Next to it: ``night.annot.json`` for ``night.wav`` and for
    ``night.sound.yaml``, so that an audio file and the sidecar paired with it
    have the same.

    Parameters
    ----------
    recording :
        The recording: an audio file or a sidecar. An annotations file is
        returned as it is.
    variant :
        For annotations kept apart from the others, for instance those of one
        of several annotators: ``night.hanna.annot.json`` for ``"hanna"``.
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
    if name.lower().endswith(SIDECAR_SUFFIX):
        stem = name[: -len(SIDECAR_SUFFIX)]
    else:
        stem = recording.stem
    if variant is not None:
        stem = f"{stem}.{variant}"
    return recording.with_name(stem + ANNOTATIONS_SUFFIX)


def new_annotation_id(taken: Iterable[str] = ()) -> str:
    """A new ``id`` for an annotation: eight hex digits, none of ``taken``."""
    taken = set(taken)
    while True:
        candidate = secrets.token_hex(4)
        if candidate not in taken:
            return candidate


def find_parent(
    annotation: Annotation, annotations: Iterable[Annotation], level: str
) -> Annotation | None:
    """The annotation of ``level`` that ``annotation`` is a part of, if any.

    It is the one whose time contains the middle of ``annotation`` and that is
    of the same channel, or of all channels. If several do, the shortest; if
    none does, ``None``. Only annotations with an ``id`` are candidates, since
    a part names its whole by it. ``annotation`` itself is never its own
    parent.
    """
    middle = (annotation.start + annotation.stop) / 2
    found = [
        a
        for a in annotations
        if a.level == level
        and a.id
        and a is not annotation
        and a.id != annotation.id
        and a.start <= middle < a.stop
        and (a.channel is None or a.channel == annotation.channel)
    ]
    return min(found, key=lambda a: a.stop - a.start, default=None)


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
    for name in ("start_frame", "stop_frame"):
        if not _whole(item.get(name)):
            raise ValueError(f"`{name}` must be a whole number of frames")
    for name in ("low", "high"):
        if item.get(name) is not None and not _real(item[name]):
            raise ValueError(f"`{name}` must be a number; got {item[name]!r}")
    if item.get("floor_db") is not None and not _real(item["floor_db"]):
        raise ValueError(f"`floor_db` must be a number; got {item['floor_db']!r}")
    if item.get("channel") is not None and not _whole(item["channel"]):
        raise ValueError(f"`channel` must be a whole number; got {item['channel']!r}")
    rough = item.get("rough")
    if rough is not None:
        if not isinstance(rough, dict):
            raise ValueError(f"`rough` must be an object; got {rough!r}")
        for name in ("start_frame", "stop_frame"):
            if not _whole(rough.get(name)):
                raise ValueError(f"`rough`: `{name}` must be a whole number")
        for name in ("low", "high"):
            if rough.get(name) is not None and not _real(rough[name]):
                raise ValueError(f"`rough`: `{name}` must be a number")
        rough = Box(
            rough["start_frame"],
            rough["stop_frame"],
            None if rough.get("low") is None else float(rough["low"]),
            None if rough.get("high") is None else float(rough["high"]),
        )
    flags = item.get("flags") or []
    if not isinstance(flags, list):
        raise ValueError(f"`flags` must be a list of words; got {flags!r}")
    return Annotation(
        item["start_frame"],
        item["stop_frame"],
        None if item.get("low") is None else float(item["low"]),
        None if item.get("high") is None else float(item["high"]),
        item.get("channel"),
        extra={k: v for k, v in item.items() if k not in _KEYS},
        flags=frozenset(flags),
        snap=item.get("snap"),
        floor_db=None if item.get("floor_db") is None else float(item["floor_db"]),
        rough=rough,
        **{name: item.get(name) or "" for name in _STRINGS},
    )


def _to_json(a: Annotation) -> dict[str, Any]:
    """The object of an annotation in a file, without what is empty."""
    item: dict[str, Any] = {
        "start_frame": as_index(a.start, "start"),
        "stop_frame": as_index(a.stop, "stop"),
    }
    if a.low is not None and a.high is not None:
        item["low"], item["high"] = float(a.low), float(a.high)
    if a.channel is not None:
        item["channel"] = as_index(a.channel, "channel")
    for name in ("label", "note", "id", "level", "parent"):
        if getattr(a, name):
            item[name] = getattr(a, name)
    if a.flags:
        item["flags"] = sorted(a.flags)
    if a.edges:
        item["edges"] = a.edges
    if a.snap is not None:
        item["snap"] = dict(a.snap)
    if a.floor_db is not None:
        item["floor_db"] = float(a.floor_db)
    if a.floor_from:
        item["floor_from"] = a.floor_from
    if a.rough is not None:
        rough: dict[str, Any] = {
            "start_frame": as_index(a.rough.start, "rough.start"),
            "stop_frame": as_index(a.rough.stop, "rough.stop"),
        }
        if a.rough.low is not None and a.rough.high is not None:
            rough["low"], rough["high"] = float(a.rough.low), float(a.rough.high)
        item["rough"] = rough
    if a.annotator:
        item["annotator"] = a.annotator
    for name, value in a.extra.items():
        if name not in item and name not in _KEYS:
            item[name] = value
    return item


def read_annotation_file(path: str | Path) -> AnnotationFile:
    """Read an annotations file: its annotations and the settings it keeps.

    Parameters
    ----------
    path :
        An annotations file (``.annot.json``).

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
            data = json.load(f)
    except json.JSONDecodeError as e:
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
    items = data.get("annotations", [])
    if not isinstance(items, list):
        raise ValueError(f"{path}: `annotations` must be a list")
    try:
        snap = _settings("`snap`", data.get("snap"))
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None
    annotations: list[Annotation] = []
    ids: set[str] = set()
    for number, item in enumerate(items, 1):
        where = f"{path}, annotation {number}"
        try:
            annotation = _from_json(item)
        except (TypeError, ValueError) as e:
            raise ValueError(f"{where}: {e}") from None
        if annotation.id and annotation.id in ids:
            raise ValueError(f"{where}: the id {annotation.id!r} is taken")
        ids.add(annotation.id)
        annotations.append(annotation)
    return AnnotationFile(
        tuple(annotations),
        snap,
        {k: v for k, v in data.items() if k not in _FILE_KEYS},
    )


def read_annotations(path: str | Path) -> list[Annotation]:
    """Read the annotations in the file at ``path``, in the order of the file.

    The annotations of :func:`read_annotation_file`, which raises what this
    raises.
    """
    return list(read_annotation_file(path).annotations)


def _dumps(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except TypeError as e:
        raise ValueError(f"cannot be written in JSON: {e}") from None


def write_annotations(
    path: str | Path,
    annotations: Iterable[Annotation] | AnnotationFile,
    *,
    snap: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> Path:
    """Write ``annotations`` to the file at ``path``, replacing what is there.

    They are written in the order given, one per line, the fractions with all
    their digits so that they are read back as they were. The file is
    replaced only when all of it is written, so that what was there is not
    lost halfway.

    Parameters
    ----------
    path :
        The file to write.
    annotations :
        The annotations, or an :class:`AnnotationFile`, whose ``snap`` and
        ``extra`` are then written unless they are given here too.
    snap :
        The settings with which edges are found in the recording, by name.
    extra :
        Other keys of the file.

    Returns
    -------
    Path
        The path of the file that was written.

    Raises
    ------
    ValueError
        Two annotations have the same ``id``, or a value of ``extra`` or of
        settings is not one that JSON holds. Nothing is written.
    """
    path = Path(path)
    if isinstance(annotations, AnnotationFile):
        snap = annotations.snap if snap is None else snap
        extra = annotations.extra if extra is None else extra
        annotations = annotations.annotations
    annotations = list(annotations)
    snap = _settings("`snap`", snap)
    ids = [a.id for a in annotations if a.id]
    if len(ids) != len(set(ids)):
        double = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"ids are taken more than once: {double}")
    lines = [
        "{",
        f' "format": {_dumps(FORMAT)},',
        f' "version": {VERSION},',
    ]
    if snap is not None:
        lines.append(f' "snap": {_dumps(snap)},')
    for name, value in (extra or {}).items():
        if name not in _FILE_KEYS:
            lines.append(f" {_dumps(name)}: {_dumps(value)},")
    items = [f"  {_dumps(_to_json(a))}" for a in annotations]
    if items:
        lines += [' "annotations": [', ",\n".join(items), " ]"]
    else:
        lines.append(' "annotations": []')
    lines.append("}")
    partial = path.with_name(path.name + ".part")
    partial.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(partial, path)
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
        ``flags`` (a sorted tuple), ``edges``, ``snap`` (the settings as
        ``name=value`` words, ``none`` for a setting that is not used, or
        ``""`` without settings), ``floor_db``, ``floor_from``, ``rough_start_s`` and
        ``rough_stop_s`` (the rough box in seconds, or ``None``) and
        ``annotator``. It is what ``pandas.DataFrame`` takes
        as it is.
    """
    if isinstance(annotations, (str, Path)):
        annotations = read_annotations(annotations)
    rate, when = sound.samplerate, sound.start_datetime
    table = []
    for a in annotations:
        start, stop = a.start / rate, a.stop / rate
        channel: int | str | None = a.channel
        if a.channel is not None and a.channel < sound.nchannels:
            channel = sound.channel_names[a.channel]
        table.append(
            {
                "start_s": start,
                "stop_s": stop,
                "duration_s": stop - start,
                "low_hz": 0.0 if a.low is None else a.low * rate,
                "high_hz": rate / 2 if a.high is None else a.high * rate,
                "start_datetime": when and add_seconds(when, start),
                "stop_datetime": when and add_seconds(when, stop),
                "channel": channel,
                "label": a.label,
                "note": a.note,
                "id": a.id,
                "level": a.level,
                "parent": a.parent,
                "flags": tuple(sorted(a.flags)),
                "edges": a.edges,
                "snap": "" if a.snap is None else _settings_text(a.snap),
                "floor_db": a.floor_db,
                "floor_from": a.floor_from,
                "rough_start_s": None if a.rough is None else a.rough.start / rate,
                "rough_stop_s": None if a.rough is None else a.rough.stop / rate,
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
    path = annotations_path(recording)
    return path.with_name(path.name[: -len(ANNOTATIONS_SUFFIX)] + RAVEN_SUFFIX)


def file_samplerate(sound: Sound) -> float:
    """The sample rate that the files of ``sound`` state themselves.

    It is the rate of ``sound`` unless a sidecar replaces it, and it is what
    a program that knows nothing of sidecars takes the files to have. Use it
    to turn times written by such programs (Praat TextGrids, Raven tables)
    into frames, as ``round(seconds * file_samplerate(sound))``, and as the
    rate to play the files at. :attr:`Sound.samplerate` is the true rate, for
    turning frames into seconds of real time.

    For a recording of several files it is the rate of the first.
    """
    seen: Any = sound
    while seen is not None:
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


def _text(value: Any) -> str:
    """A value kept from a file, as the text of a cell of a table."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def write_raven_selections(
    path: str | Path,
    annotations: Iterable[Annotation] | str | Path,
    sound: Sound,
    *,
    samplerate: float | None = None,
) -> Path:
    """Write annotations as a selection table that Raven opens.

    The table is a snapshot in seconds and hertz, for use in Raven (Raven Pro
    and Raven Lite, of the Cornell Lab of Ornithology) and in what reads its
    tables. The annotations file stays what is kept.

    Parameters
    ----------
    path :
        The table to write, by convention ``<name>.Table.1.selections.txt``;
        see :func:`raven_selections_path`. An existing file is replaced.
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

    Returns
    -------
    Path
        The path of the table that was written.

    Notes
    -----
    Times are counted as Raven counts them when it opens the files of a
    recording one after the other: without the gaps between them. A selection
    is of one channel in Raven; an annotation of all channels is written as
    one of the first. The label is in the column ``Label``, which is where
    notelab and other programs that read these tables look for it, and the
    note in ``Note``; other keys of the annotations follow.
    """
    path = Path(path)
    if isinstance(annotations, (str, Path)):
        annotations = read_annotations(annotations)
    annotations = list(annotations)
    rate = file_samplerate(sound) if samplerate is None else float(samplerate)
    extra: dict[str, None] = {}
    for annotation in annotations:
        extra.update(dict.fromkeys(annotation.extra))
    header = [
        "Selection",
        "View",
        "Channel",
        "Begin Time (s)",
        "End Time (s)",
        "Low Freq (Hz)",
        "High Freq (Hz)",
        "Label",
        "Note",
        *extra,
    ]
    lines = ["\t".join(header)]
    for number, a in enumerate(annotations, 1):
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
            a.label,
            a.note,
            *(_text(a.extra.get(name, "")) for name in extra),
        ]
        lines.append("\t".join(_one_line(cell) for cell in cells))
    partial = path.with_name(path.name + ".part")
    partial.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(partial, path)
    return path


# Columns of a selection table that become fields of an annotation, and not
# ``extra``. The label and note are looked for under these names, in order.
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
        columns are kept in ``extra``. Raven writes a selection once for each
        view it is in; only the row of its spectrogram view, or else its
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
        try:
            annotations.append(
                Annotation(
                    start,
                    stop,
                    *band,
                    channel,
                    cell.get(label_column, "").strip() if label_column else "",
                    cell.get(note_column, "") if note_column else "",
                    {n: v for n, v in cell.items() if n not in taken},
                )
            )
        except ValueError as e:
            raise ValueError(f"{where}: {e}") from None
    return annotations
