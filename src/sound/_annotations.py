"""Annotations — marked stretches of a recording, kept in a file beside it.

An annotation is a stretch of time, optionally between two frequencies and in
one channel, with a label and a note. The annotations of a recording are kept
in a CSV file next to it, named ``<stem>.annot.csv``: ``night.annot.csv`` for
``night.wav`` or ``night.sound.yaml``. The file is plain UTF-8 CSV with a
header row, to be read by anything that reads tables::

    start_frame,stop_frame,low,high,channel,label,note
    481200,502800,0.0417,0.125,,song,"male, perched"

``start_frame`` and ``stop_frame``
    The frames ``[start_frame, stop_frame)`` of the recording.
``low`` and ``high``
    The band of frequencies, as fractions of the sample rate (0 to 0.5).
    Both empty: all frequencies.
``channel``
    The index of the channel that is meant. Empty: all channels.
``label`` and ``note``
    A short name for what it is, and anything else to say about it.

Annotations that are parts of others (the syllables of a song, the songs of a
bout) have more columns. They are written only when an annotation in the
file uses them, so a file without structure looks as it always did:

``id``
    A name of the annotation in its file, unique there; see
    :func:`new_annotation_id`. Other annotations point to it by it.
``level``
    What kind of part it is, such as ``song`` or ``syllable``. Free text: the
    levels and their order are the annotator's, not the library's.
``parent``
    The ``id`` of the annotation that it is a part of; see
    :func:`find_parent`.
``flags``
    Words that say something of it, separated by spaces, such as
    ``overlapped shifted``.
``edges``
    How its start and stop were placed: ``snap`` (found in the sound, see
    :func:`sound.snap`), ``split`` (found in the sound as one of a run, see
    :func:`sound.split`) or ``hand``. Empty: not said.
``snap``
    The settings with which the edges were found, so that they can be found
    again; see :class:`sound.SnapSettings`.
``annotator``
    Who made it.

Several people can annotate one recording each in a file of their own,
``night.hanna.annot.csv`` beside ``night.wav``: see the ``variant`` of
:func:`annotations_path`.

Time is in frames and frequency in fractions of the sample rate, and not in
seconds and hertz, because a sidecar can replace the sample rate of a
recording: what was annotated stays where it is in the sound when that
happens. Multiply by the sample rate for hertz and divide by it for seconds,
or let :func:`annotation_table` do so.

For programs that want seconds and hertz, :func:`write_raven_selections`
writes the annotations as a selection table of Raven.

Frames are counted in the recording as it is arranged: if files are added
before an annotation, or a gap before it changes, it is no longer where it
was. Other columns in the file are kept when it is written again.
"""

from __future__ import annotations

import csv
import math
import os
import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

from ._sidecar import SIDECAR_SUFFIX
from ._sound import Sound

ANNOTATIONS_SUFFIX: Final = ".annot.csv"
RAVEN_SUFFIX: Final = ".Table.1.selections.txt"
EDGES: Final = frozenset({"", "snap", "split", "hand"})
_COLUMNS: Final = (
    "start_frame",
    "stop_frame",
    "low",
    "high",
    "channel",
    "label",
    "note",
)
# Written after those, and only when an annotation in the file has them.
_STRUCTURE: Final = (
    "id",
    "level",
    "parent",
    "flags",
    "edges",
    "snap",
    "annotator",
)
_VARIANT = re.compile(r"[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class Annotation:
    """A marked stretch of a recording.

    Parameters
    ----------
    start, stop :
        The frames ``[start, stop)``.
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
        Other columns of the file it was read from, by their names. They are
        written back as they were.
    id, level, parent :
        Its name in the file, what kind of part it is, and the ``id`` of what
        it is a part of; see the module.
    flags :
        Words that say something of it. A string is split at spaces.
    edges :
        How its start and stop were placed: ``""``, ``"snap"``,
        ``"split"`` or ``"hand"``.
    snap :
        The settings with which its edges were found, as
        :meth:`SnapSettings.as_text <sound.SnapSettings.as_text>` writes them.
    annotator :
        Who made it.
    """

    start: int
    stop: int
    low: float | None = None
    high: float | None = None
    channel: int | None = None
    label: str = ""
    note: str = ""
    extra: Mapping[str, str] = field(default_factory=dict, compare=False)
    id: str = ""
    level: str = ""
    parent: str = ""
    flags: frozenset[str] = frozenset()
    edges: str = ""
    snap: str = ""
    annotator: str = ""

    def __post_init__(self) -> None:
        flags: Iterable[str] = self.flags
        if isinstance(flags, str):  # a string is taken too
            flags = flags.split()
        object.__setattr__(self, "flags", frozenset(flags))
        if any(not f or f != f.strip() or len(f.split()) != 1 for f in self.flags):
            raise ValueError(f"a flag is one word; got {sorted(self.flags)}")
        for name in ("id", "level", "parent", "annotator"):
            value = getattr(self, name)
            if value != value.strip() or "\n" in value:
                raise ValueError(
                    f"`{name}` has no spaces at its ends and no line breaks; "
                    f"got {value!r}"
                )
        if self.edges not in EDGES:
            raise ValueError(f"`edges` is one of {sorted(EDGES)}; got {self.edges!r}")
        if self.id and self.id == self.parent:
            raise ValueError(f"an annotation is not a part of itself: {self.id!r}")
        if self.start < 0 or self.stop <= self.start:
            raise ValueError(
                f"an annotation needs frames with 0 <= start < stop; "
                f"got {self.start} and {self.stop}"
            )
        if (self.low is None) != (self.high is None):
            raise ValueError("an annotation needs both `low` and `high`, or neither")
        if (
            self.low is not None
            and self.high is not None
            and not 0 <= self.low < self.high <= 0.5
        ):
            raise ValueError(
                f"`low` and `high` are fractions of the sample rate with "
                f"0 <= low < high <= 0.5; got {self.low} and {self.high}"
            )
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
        snap: str = "",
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


def annotations_path(recording: str | Path, variant: str | None = None) -> Path:
    """Where the annotations of the recording at ``recording`` are kept.

    Next to it: ``night.annot.csv`` for ``night.wav`` and for
    ``night.sound.yaml``, so that an audio file and the sidecar paired with it
    have the same.

    Parameters
    ----------
    recording :
        The recording: an audio file or a sidecar. An annotations file is
        returned as it is.
    variant :
        For annotations kept apart from the others, for instance those of one
        of several annotators: ``night.hanna.annot.csv`` for ``"hanna"``.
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


def _number(where: str, text: str, kind: type) -> Any:
    text = text.strip()
    if not text:
        return None
    try:
        value = kind(text) if kind is float else int(float(text))
        if kind is int and value != float(text):
            raise ValueError
    except ValueError:
        raise ValueError(f"{where}: {text!r} is not a number") from None
    return value


def read_annotations(path: str | Path) -> list[Annotation]:
    """Read the annotations in the file at ``path``, in the order of the file.

    Parameters
    ----------
    path :
        An annotations file (``.annot.csv``).

    Raises
    ------
    ValueError
        The file has no ``start_frame`` and ``stop_frame`` columns, or a row
        does not hold what an annotation needs. The message says which row.
    """
    path = Path(path)
    annotations: list[Annotation] = []
    ids: set[str] = set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        names = [n.strip() for n in reader.fieldnames or []]
        if "start_frame" not in names or "stop_frame" not in names:
            raise ValueError(
                f"{path}: an annotations file needs the columns `start_frame` "
                "and `stop_frame`"
            )
        reader.fieldnames = names
        for row in reader:
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue  # an empty line
            where = f"{path}, line {reader.line_num}"
            cell = {n: (row.get(n) or "") for n in names}
            start = _number(f"{where}, start_frame", cell["start_frame"], int)
            stop = _number(f"{where}, stop_frame", cell["stop_frame"], int)
            if start is None or stop is None:
                raise ValueError(f"{where}: `start_frame` and `stop_frame` are needed")
            try:
                annotations.append(
                    Annotation(
                        start,
                        stop,
                        _number(f"{where}, low", cell.get("low", ""), float),
                        _number(f"{where}, high", cell.get("high", ""), float),
                        _number(f"{where}, channel", cell.get("channel", ""), int),
                        cell.get("label", "").strip(),
                        cell.get("note", ""),
                        {
                            n: v
                            for n, v in cell.items()
                            if n not in _COLUMNS and n not in _STRUCTURE
                        },
                        **{
                            n: cell.get(n, "").strip()
                            for n in _STRUCTURE
                            if n not in ("flags", "snap")
                        },
                        flags=frozenset(cell.get("flags", "").split()),
                        snap=cell.get("snap", "").strip(),
                    )
                )
            except ValueError as e:
                raise ValueError(f"{where}: {e}") from None
            if annotations[-1].id and annotations[-1].id in ids:
                raise ValueError(f"{where}: the id {annotations[-1].id!r} is taken")
            ids.add(annotations[-1].id)
    return annotations


def write_annotations(path: str | Path, annotations: Iterable[Annotation]) -> Path:
    """Write ``annotations`` to the file at ``path``, replacing what is there.

    They are written in the order given, the fractions with all their digits so
    that they are read back as they were. The file is replaced only when all
    of it is written, so that what was there is not lost halfway.

    The columns of structure (``id``, ``level``, ``parent``, ``flags``,
    ``edges``, ``snap``, ``annotator``) are written only when an annotation
    has one of them, and then all of them.

    Returns
    -------
    Path
        The path of the file that was written.

    Raises
    ------
    ValueError
        Two annotations have the same ``id``. Nothing is written.
    """
    path = Path(path)
    annotations = list(annotations)
    ids = [a.id for a in annotations if a.id]
    if len(ids) != len(set(ids)):
        double = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"ids are taken more than once: {double}")
    structured = any(_structure(a) != [""] * len(_STRUCTURE) for a in annotations)
    structure = _STRUCTURE if structured else ()
    extra: dict[str, None] = {}
    for annotation in annotations:
        extra.update(dict.fromkeys(n for n in annotation.extra if n not in structure))
    partial = path.with_name(path.name + ".part")
    with open(partial, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([*_COLUMNS, *structure, *extra])
        for a in annotations:
            writer.writerow(
                [
                    a.start,
                    a.stop,
                    "" if a.low is None else repr(float(a.low)),
                    "" if a.high is None else repr(float(a.high)),
                    "" if a.channel is None else a.channel,
                    a.label,
                    a.note,
                    *(_structure(a) if structured else ()),
                    *(a.extra.get(name, "") for name in extra),
                ]
            )
    os.replace(partial, path)
    return path


def _structure(a: Annotation) -> list[str]:
    """The cells of the structure columns of ``a``, in their order."""
    return [
        a.id,
        a.level,
        a.parent,
        " ".join(sorted(a.flags)),
        a.edges,
        a.snap,
        a.annotator,
    ]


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
        ``flags`` (a sorted tuple), ``edges``, ``snap`` and ``annotator``.
        It is what ``pandas.DataFrame`` takes as it is.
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
                "start_datetime": when and when + timedelta(seconds=start),
                "stop_datetime": when and when + timedelta(seconds=stop),
                "channel": channel,
                "label": a.label,
                "note": a.note,
                "id": a.id,
                "level": a.level,
                "parent": a.parent,
                "flags": tuple(sorted(a.flags)),
                "edges": a.edges,
                "snap": a.snap,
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
    note in ``Note``; other columns of the annotations file follow.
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
            *(a.extra.get(name, "") for name in extra),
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
        channel = _number(f"{where}, Channel", cell.get("Channel", ""), int)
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
