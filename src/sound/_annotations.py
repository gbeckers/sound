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
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

from ._sidecar import SIDECAR_SUFFIX
from ._sound import Sound

ANNOTATIONS_SUFFIX: Final = ".annot.csv"
RAVEN_SUFFIX: Final = ".Table.1.selections.txt"
_COLUMNS: Final = (
    "start_frame",
    "stop_frame",
    "low",
    "high",
    "channel",
    "label",
    "note",
)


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
    """

    start: int
    stop: int
    low: float | None = None
    high: float | None = None
    channel: int | None = None
    label: str = ""
    note: str = ""
    extra: Mapping[str, str] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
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
    ) -> Annotation:
        """An annotation of ``sound`` from frames, or seconds, and hertz.

        ``start`` and ``stop`` are frames, or seconds from the start of the
        recording with ``seconds=True``; ``low`` and ``high`` are in hertz.
        The stretch is widened to whole frames. A band from 0 to half the
        sample rate, or beyond, is all frequencies.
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
            math.floor(start), math.ceil(stop), *band, channel, label.strip(), note
        )


def annotations_path(recording: str | Path) -> Path:
    """Where the annotations of the recording at ``recording`` are kept.

    Next to it: ``night.annot.csv`` for ``night.wav`` and for
    ``night.sound.yaml``, so that an audio file and the sidecar paired with it
    have the same.
    """
    recording = Path(recording)
    name = recording.name
    if name.lower().endswith(ANNOTATIONS_SUFFIX):
        return recording  # it is one already
    if name.lower().endswith(SIDECAR_SUFFIX):
        stem = name[: -len(SIDECAR_SUFFIX)]
    else:
        stem = recording.stem
    return recording.with_name(stem + ANNOTATIONS_SUFFIX)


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
    annotations = []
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
                        {n: v for n, v in cell.items() if n not in _COLUMNS},
                    )
                )
            except ValueError as e:
                raise ValueError(f"{where}: {e}") from None
    return annotations


def write_annotations(path: str | Path, annotations: Iterable[Annotation]) -> Path:
    """Write ``annotations`` to the file at ``path``, replacing what is there.

    They are written in the order given, the fractions with all their digits so
    that they are read back as they were. The file is replaced only when all
    of it is written, so that what was there is not lost halfway.

    Returns
    -------
    Path
        The path of the file that was written.
    """
    path = Path(path)
    annotations = list(annotations)
    extra: dict[str, None] = {}
    for annotation in annotations:
        extra.update(dict.fromkeys(annotation.extra))
    partial = path.with_name(path.name + ".part")
    with open(partial, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([*_COLUMNS, *extra])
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
                    *(a.extra.get(name, "") for name in extra),
                ]
            )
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
        ``None`` for all), ``label`` and ``note``. It is what
        ``pandas.DataFrame`` takes as it is.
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
