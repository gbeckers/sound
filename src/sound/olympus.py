"""Read Olympus index marks and suggest LS-5 split takes without writing files."""

from __future__ import annotations

import datetime as dt
import os
import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ._annotations import Annotation
from ._channel_stack import ChannelStackSound
from ._segmented import SegmentedSound
from ._sidecar import expand_files
from ._sound import Sound
from .audiofile import AudioFile
from .audiofile._wavemetadatachunks import OlymChunk


def _olym(audio: AudioFile) -> OlymChunk | None:
    riff = audio.riff
    if riff is None or "olym" not in riff.metadatachunks:
        return None
    try:
        chunk = riff.get_metadatachunk("olym")
    except struct.error as exc:
        raise ValueError(f"Incomplete Olympus header in {audio.path.name}") from exc
    return chunk if isinstance(chunk, OlymChunk) else None


def index_annotations(sound: Sound) -> list[Annotation]:
    """Propose all-channel point annotations from file-local Olympus marks.

    Use the original file rate and round to the nearest frame (ties to even).
    Add each segment's frame offset, including gaps. A mark outside its file
    or on a channel stack raises ValueError rather than guessing its position
    or channel scope. No annotation document is read or written.
    """
    marks: list[Annotation] = []

    def collect(part: Sound, offset: int, stacked: bool = False) -> None:
        if isinstance(part, SegmentedSound):
            for start, child in zip(part.offsets, part.children, strict=True):
                collect(child, offset + start, stacked)
        elif isinstance(part, ChannelStackSound):
            for child in part.children:
                collect(child, offset, True)
        elif isinstance(part, AudioFile):
            chunk = _olym(part)
            if chunk is None:
                return
            for slot, ms in chunk.index_marks_ms.items():
                if stacked:
                    raise ValueError(
                        "Open the individual files to import marks from stacked channels."
                    )
                frame = round(ms * part.nominal_samplerate / 1000)
                if frame > part.nframes:
                    raise ValueError(
                        f"Index {slot} at {ms} ms is outside {part.path.name}."
                    )
                source = {
                    "file": part.path.name,
                    "model": chunk.model,
                    "file_number": chunk.filenumber,
                    "slot": slot,
                    "milliseconds": ms,
                    "offset_frames": offset,
                }
                marks.append(
                    Annotation(
                        offset + frame,
                        label=f"Index {slot}",
                        note=f"Olympus · {part.path.name} · {ms} ms",
                        extensions={"olympus": source},
                    )
                )

    collect(sound, 0)
    return sorted(marks, key=lambda mark: mark.start)


@dataclass(frozen=True)
class SplitRecording:
    """Candidate LS-5 take in embedded file-number order, with naive clock readings."""

    files: tuple[Path, ...]
    first_number: int
    start: dt.datetime
    end: dt.datetime
    samplerate: float
    bits: int
    nframes: int

    @property
    def clock_difference(self) -> float:
        """Elapsed recorder seconds minus nominal audio seconds, without correction."""
        return (self.end - self.start).total_seconds() - self.nframes / self.samplerate


@dataclass(frozen=True)
class _Part:
    path: Path
    number: int
    frames: int
    rate: float
    bits: int
    channels: int
    kind: str
    reported: tuple[int, int] | None


# LS-5 PCM splits observed just below 2 GiB. Allow one MiB for block alignment.
_SPLIT_BYTES = 2**31
_SPLIT_TOLERANCE = 2**20


def _consistent(parts: list[_Part]) -> bool:
    first = parts[0]
    if (
        len(parts) < 2
        or first.number < 1
        or first.kind != "pcm"
        or first.channels != 2
        or first.bits not in (16, 24)
    ):
        return False
    size = first.frames * first.channels * (first.bits // 8)
    if not _SPLIT_BYTES - _SPLIT_TOLERANCE <= size <= _SPLIT_BYTES:
        return False
    for i, part in enumerate(parts):
        if (
            part.number != first.number + i
            or part.channels != first.channels
            or part.rate != first.rate
            or part.bits != first.bits
            or part.kind != first.kind
            or (part.reported is not None and part.reported != (part.rate, part.bits))
        ):
            return False
        if i < len(parts) - 1 and part.frames != first.frames:
            return False
    return 0 < parts[-1].frames <= first.frames


def suggest_splits(
    paths: Sequence[str | Path], *, cancelled: Callable[[], bool] | None = None
) -> list[SplitRecording]:
    """Find likely multi-file LS-5 takes among selected files and folders.

    Group by directory and matching start and end stamps. Require consecutive
    embedded numbers, matching stereo PCM and full-sized intermediate files.
    Ordinary single files and ambiguous groups are omitted. A selection can
    still be incomplete. Review it before using the proposal. Cancellation
    between files discards all results.
    """
    groups: dict[tuple[str, dt.datetime, dt.datetime], list[_Part]] = {}
    for path in expand_files(paths):
        if cancelled is not None and cancelled():
            return []
        if path.suffix.lower() not in (".wav", ".wave"):
            continue
        with AudioFile(path) as audio:
            chunk = _olym(audio)
            if chunk is None or chunk.model not in ("LS_5", "LS-5"):
                continue
            start, end = chunk.datetimeoriginal, chunk.datetimeend
            if start is None or end is None or end <= start:
                continue
            key = (os.path.abspath(path.parent), start, end)
            groups.setdefault(key, []).append(
                _Part(
                    path,
                    chunk.filenumber,
                    audio.nframes,
                    audio.nominal_samplerate,
                    audio.source_format.bits,
                    audio.nchannels,
                    audio.source_format.kind,
                    chunk.ls5_format,
                )
            )
    results = []
    for (_, start, end), parts in groups.items():
        parts.sort(key=lambda part: part.number)
        if _consistent(parts):
            first = parts[0]
            results.append(
                SplitRecording(
                    tuple(p.path for p in parts),
                    first.number,
                    start,
                    end,
                    first.rate,
                    first.bits,
                    sum(p.frames for p in parts),
                )
            )
    return results
