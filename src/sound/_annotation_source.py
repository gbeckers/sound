"""The resolved layout of a file-backed sound, independent of sample values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from ._channel_stack import ChannelStackSound
from ._segmented import SegmentedSound
from ._sound import Sound
from .audiofile import AudioFile


@dataclass(frozen=True)
class SourceComparison:
    """Outcome of comparing an annotation document to an open sound.

    ``status`` is ``match`` or ``compatible`` for identical layouts with the
    same or different source path, respectively. For different layouts the
    corresponding statuses are ``changed`` and ``different``. An ``unbound``
    document has no saved layout. ``detail`` explains the first discrepancy.
    """

    status: Literal["match", "compatible", "changed", "different", "unbound"]
    detail: str = ""


@dataclass(frozen=True)
class _File:
    path: Path
    nframes: int
    nchannels: int


@dataclass(frozen=True)
class _Placement:
    offset: int
    files: tuple[_File, ...]


def _integer(value: Any, name: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _path(directory: Path, value: Any) -> Path:
    if (
        not isinstance(value, str)
        or not value
        or "\x00" in value
        or "\\" in value
        or PureWindowsPath(value).anchor
        or value.split("/")[-1] in ("", ".", "..")
    ):
        raise ValueError(
            f"expected a relative file path with forward slashes, got {value!r}"
        )
    return Path(os.path.abspath(directory / value))


def _relative(directory: Path, path: Path) -> str:
    name = Path(os.path.relpath(path, directory)).as_posix()
    if _path(directory, name) != path:
        raise ValueError(f"cannot represent {path} relative to {directory}")
    return name


def _records(value: Any, name: str, keys: set[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"layout.{name} must be a nonempty list")
    for i, item in enumerate(value):
        if not isinstance(item, dict) or set(item) != keys:
            raise ValueError(f"layout.{name}[{i}] must have keys {sorted(keys)}")
    return value


@dataclass(frozen=True)
class AnnotationSource:
    """Source path and resolved frame and channel arrangement of a sound.

    Construct with :meth:`from_sound`. Paths are absolute in memory and
    relative to the annotation file on disk. Each segment has an offset
    and an ordered tuple of simultaneous files. No audio samples are read.
    """

    path: Path
    kind: str
    nframes: int
    segments: tuple[_Placement, ...]

    def __post_init__(self) -> None:
        if not self.path.is_absolute() or self.kind not in ("recording", "sequence"):
            raise ValueError("invalid source path or layout kind")
        _integer(self.nframes, "layout.nframes")
        if not self.segments or not self.segments[0].files:
            raise ValueError("layout needs at least one segment with files")
        end = 0
        for i, segment in enumerate(self.segments):
            where = f"layout segment {i + 1}"
            if _integer(segment.offset, "offset") < end:
                raise ValueError(f"{where} overlaps the preceding segment")
            if (
                not segment.files
                or sum(f.nchannels for f in segment.files) != self.nchannels
            ):
                raise ValueError(f"{where} has inconsistent channel count")
            length = segment.files[0].nframes
            for file in segment.files:
                _integer(file.nframes, "file.nframes")
                _integer(file.nchannels, "file.nchannels", 1)
                if file.nframes != length:
                    raise ValueError(f"{where} stacks files of different lengths")
            end = segment.offset + length
        if end > self.nframes:
            raise ValueError("last segment extends beyond layout.nframes")

    @property
    def nchannels(self) -> int:
        """Number of channels in the arranged sound."""
        return sum(f.nchannels for f in self.segments[0].files)

    @classmethod
    def from_sound(cls, sound: Sound) -> AnnotationSource:
        """Capture a sound opened from an audio file or sidecar."""
        path = sound._absolute_source_path
        if path is None:
            raise ValueError(
                "binding requires a persistent source path; open an audio file or sidecar"
            )
        if isinstance(sound, SegmentedSound):
            kind, offsets, children = sound.kind, sound.offsets, sound.children
        else:
            kind, offsets, children = "recording", (0,), (sound,)
        placements = []
        for offset, child in zip(offsets, children, strict=True):
            tracks = (
                child.children if isinstance(child, ChannelStackSound) else (child,)
            )
            files = []
            for track in tracks:
                if not isinstance(track, AudioFile) or track._datachunkindex != 0:
                    raise ValueError(
                        "annotation sources require audio files using the default data chunk"
                    )
                files.append(
                    _File(track._absolute_audio_path, track.nframes, track.nchannels)
                )
            placements.append(_Placement(offset, tuple(files)))
        return cls(path, kind, sound.nframes, tuple(placements))

    def _difference(self, other: AnnotationSource) -> str:
        if self.kind != other.kind:
            return f"kind changed from {self.kind} to {other.kind}"
        for i, (old, new) in enumerate(
            zip(self.segments, other.segments, strict=False), 1
        ):
            if old.offset != new.offset:
                return f"segment {i} offset changed from {old.offset} to {new.offset}"
            if len(old.files) != len(new.files):
                return f"segment {i} file count changed from {len(old.files)} to {len(new.files)}"
            for j, (a, b) in enumerate(zip(old.files, new.files, strict=True), 1):
                where = f"segment {i}, file {j}"
                if a.path != b.path:
                    return f"{where} changed from {a.path} to {b.path}"
                if a.nframes != b.nframes or a.nchannels != b.nchannels:
                    return (
                        f"{where} changed from {a.nframes} frames and {a.nchannels} channels "
                        f"to {b.nframes} frames and {b.nchannels} channels"
                    )
        if len(self.segments) != len(other.segments):
            return f"segment count changed from {len(self.segments)} to {len(other.segments)}"
        if self.nframes != other.nframes:
            return f"total frames changed from {self.nframes} to {other.nframes}"
        return ""

    def _compare(self, sound: Sound) -> SourceComparison:
        other = self.from_sound(sound)
        same = self.path == other.path
        detail = self._difference(other)
        if detail:
            return SourceComparison("changed" if same else "different", detail)
        return SourceComparison("match" if same else "compatible")

    def _to_json(self, directory: Path) -> dict[str, Any]:
        indices: dict[_File, int] = {}
        segments = []
        for segment in self.segments:
            ids = [indices.setdefault(file, len(indices)) for file in segment.files]
            segments.append({"offset": segment.offset, "files": ids})
        files = [
            {
                "path": _relative(directory, file.path),
                "nframes": file.nframes,
                "nchannels": file.nchannels,
            }
            for file in indices
        ]
        return {
            "source": _relative(directory, self.path),
            "layout": {
                "kind": self.kind,
                "nframes": self.nframes,
                "files": files,
                "segments": segments,
            },
        }

    @classmethod
    def _from_json(
        cls, directory: Path, data: dict[str, Any]
    ) -> AnnotationSource | None:
        if "source" not in data and "layout" not in data:
            return None
        if "source" not in data or "layout" not in data:
            raise ValueError("source and layout must be supplied together")
        path = _path(directory, data["source"])
        layout = data["layout"]
        if not isinstance(layout, dict) or set(layout) != {
            "kind",
            "nframes",
            "files",
            "segments",
        }:
            raise ValueError("layout must contain kind, nframes, files and segments")
        files = []
        for item in _records(
            layout["files"], "files", {"path", "nframes", "nchannels"}
        ):
            files.append(
                _File(
                    _path(directory, item["path"]),
                    _integer(item["nframes"], "file.nframes"),
                    _integer(item["nchannels"], "file.nchannels", 1),
                )
            )
        if len({file.path for file in files}) != len(files):
            raise ValueError("layout.files contains duplicate paths")
        segments = []
        used: set[int] = set()
        for item in _records(layout["segments"], "segments", {"offset", "files"}):
            ids = item["files"]
            if not isinstance(ids, list) or not ids:
                raise ValueError(
                    "each layout segment needs a nonempty list of file indices"
                )
            for index in ids:
                if _integer(index, "file index") >= len(files):
                    raise ValueError(f"invalid layout file index {index}")
                used.add(index)
            segments.append(
                _Placement(item["offset"], tuple(files[index] for index in ids))
            )
        if len(used) != len(files):
            raise ValueError("layout.files contains unused files")
        return cls(path, layout["kind"], layout["nframes"], tuple(segments))
