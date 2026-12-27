"""The :class:`Sound` base class — the shared interface for audio sources.

A :class:`Sound` is a rectangular, lazily read array of
``nframes × nchannels`` samples with one sample rate and, optionally, a
wall-clock anchor for frame 0.

Frames are the canonical unit: every position inside the library is an integer
frame index, and seconds or datetimes are converted at the API edge.
``samplerate`` is a float, so a measured rate such as 47998.7 Hz can replace
the nominal one from a file header. ``start_datetime`` is a tz-aware
:class:`~datetime.datetime` or ``None``; its microsecond resolution limits only
how precisely the anchor is stated, because no internal arithmetic goes through
datetimes. Between a frame and a time, elapsed time is counted in UTC: the zone
of ``start_datetime`` only decides how a time is written, so a change of the
clocks for daylight saving time during a recording does not shift its frames.

A subclass passes its invariants to :meth:`Sound.__init__` and implements one
method, :meth:`Sound._read`. Everything else is written once here, so bounds
behaviour is the same for every kind of Sound: out-of-range reads raise and
nothing is silently clamped.
"""

from __future__ import annotations

import bisect
import math
import os
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from numbers import Real
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast

import numpy as np

from ._channels import ChannelSelector, normalize_channels
from ._datetimes import (
    DateTimeLike,
    add_seconds,
    as_datetime,
    as_seconds,
    seconds_between,
)
from ._indices import as_index
from ._metadata import copy_metadata, metadata_snapshot
from ._samples import SampleFormat, format_for_dtype

if TYPE_CHECKING:
    from ._array import ArraySound
    from ._info import Info
    from ._slice import SoundSlice

_ONE_SECOND = timedelta(seconds=1)


@dataclass(frozen=True)
class WriteResult:
    """Paths published by :meth:`~sound.Sound.write`.

    ``audio_path`` is the exported WAVE file. ``sidecar_path`` is the YAML
    description if one was written, otherwise ``None``.
    """

    audio_path: Path
    sidecar_path: Path | None

    @property
    def source_path(self) -> Path:
        """Path to pass to :func:`~sound.open_sound` for the saved description."""
        return self.sidecar_path if self.sidecar_path is not None else self.audio_path


@dataclass(frozen=True)
class Extent:
    """A half-open frame range, ``[start, stop)``, defined in every channel."""

    start: int
    stop: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", as_index(self.start, "Extent.start"))
        object.__setattr__(self, "stop", as_index(self.stop, "Extent.stop"))


@dataclass(frozen=True)
class Channel:
    """Description of one channel.

    ``scale`` converts a full-scale-normalized sample to a physical value:
    ``sample × scale`` is in ``unit``. Only calibrated reads apply it.
    """

    name: str
    scale: float | None = None
    unit: str | None = None

    @property
    def is_calibrated(self) -> bool:
        """Whether a finite, nonzero scale and a nonblank unit are declared.

        A negative scale reverses polarity. This describes the metadata
        independently of the recording's sample representation.
        """
        scale = self.scale
        if not isinstance(self.unit, str) or not self.unit.strip():
            return False
        if (
            scale is None
            or isinstance(scale, (bool, np.bool_))
            or not isinstance(cast(object, scale), Real)
        ):
            return False
        try:
            return math.isfinite(scale) and bool(scale != 0)
        except OverflowError:
            return False


def _as_channels(
    channels: Sequence[Channel | str] | None, nchannels: int
) -> tuple[Channel, ...]:
    if channels is None:
        return tuple(Channel(f"ch{i}") for i in range(nchannels))
    result = tuple(Channel(c) if isinstance(c, str) else c for c in channels)
    if len(result) != nchannels:
        raise ValueError(f"{len(result)} channel descriptions for {nchannels} channels")
    return result


def _as_coverage(coverage: Sequence[Extent] | None, nframes: int) -> tuple[Extent, ...]:
    """Validate frame ranges and merge adjacent extents into a canonical union."""
    if coverage is None:
        return (Extent(0, nframes),) if nframes else ()
    result: list[Extent] = []
    for i, extent in enumerate(coverage):
        try:
            start = as_index(extent.start, f"coverage[{i}].start")
            stop = as_index(extent.stop, f"coverage[{i}].stop")
        except AttributeError as error:
            raise TypeError(
                "coverage needs Extent objects with integer frame indices"
            ) from error
        if not 0 <= start < stop <= nframes:
            raise ValueError(
                f"coverage [{start}, {stop}) outside [0, {nframes}) or empty"
            )
        if result and start < result[-1].stop:
            raise ValueError("coverage must be ordered and non-overlapping")
        if result and start == result[-1].stop:
            result[-1] = Extent(result[-1].start, stop)
        else:
            result.append(Extent(start, stop))
    return tuple(result)


def _check_fill(fill: Any, dtype: np.dtype) -> None:
    if fill is None:
        return
    if isinstance(fill, (bool, np.bool_)) or not isinstance(cast(object, fill), Real):
        raise ValueError(f"fill must be a real numeric scalar, not {fill!r}")
    try:
        finite = (
            bool(np.isfinite(fill))
            if isinstance(fill, np.floating)
            else math.isfinite(fill)
        )
    except (TypeError, OverflowError) as error:
        raise ValueError(f"fill={fill!r} cannot be stored in dtype {dtype}") from error
    if dtype.kind in "iu":
        limits = np.iinfo(dtype)
        if not finite or fill != int(fill) or not limits.min <= int(fill) <= limits.max:
            raise ValueError(f"fill={fill!r} cannot be stored in dtype {dtype}")
    elif finite:
        if isinstance(fill, np.floating):
            comparison = np.promote_types(fill.dtype, dtype)
            overflow = abs(comparison.type(fill)) > comparison.type(np.finfo(dtype).max)
        else:
            overflow = abs(float(fill)) > float(np.finfo(dtype).max)
        if overflow:
            raise ValueError(f"fill={fill!r} cannot be stored in dtype {dtype}")


class Sound(ABC):
    """Abstract base class for random-access audio with one sample rate and an optional time anchor.

    Do not use directly, but use subclasses instead.

    Parameters
    ----------
    samplerate :
        Frames per second. Any positive, finite number.
    nframes :
        Total number of frames, gaps included.
    nchannels :
        Number of channels.
    dtype :
        Dtype of the arrays that reads return.
    sample_format :
        Meaning of returned samples. Defaults to floating amplitude for float
        arrays, or full-width integer PCM codes for integer arrays. Give
        ``SampleFormat("pcm", 24)`` for right-aligned PCM24 in int32.
    coverage :
        Ordered, non-overlapping frame ranges with known samples in every channel.
        Adjacent ranges merge. ``None`` means all frames; an empty sequence
        means none. Filled gaps never become recorded coverage.
    fill :
        Value returned for any gap, including gaps in nested children.
        ``None`` raises on gap reads. A child's fill is not inherited.
    start_datetime :
        Wall-clock time of frame 0, as a ``datetime``, ISO 8601 text or
        ``numpy.datetime64`` (see :data:`DateTimeLike`). It must say its time
        zone or offset, e.g. ``"2025-05-03T04:12:10+02:00"``.
    channels :
        One :class:`Channel` (or just a name) per channel. Defaults to
        ``ch0``, ``ch1``, ….
    metadata :
        Descriptive metadata; see :attr:`metadata`.
    source_path :
        The file this recording's description comes from, if any; see
        :attr:`source_path`.
    """

    def __init__(
        self,
        *,
        samplerate: float,
        nframes: int,
        nchannels: int,
        dtype: np.dtype | str,
        sample_format: SampleFormat | None = None,
        coverage: Sequence[Extent] | None = None,
        fill: float | None = None,
        start_datetime: DateTimeLike | None = None,
        channels: Sequence[Channel | str] | None = None,
        metadata: Mapping[str, Any] | None = None,
        source_path: str | Path | None = None,
    ) -> None:
        samplerate = float(samplerate)
        if not math.isfinite(samplerate) or samplerate <= 0:
            raise ValueError(
                f"samplerate must be positive and finite; got {samplerate}"
            )
        nframes = as_index(nframes, "nframes")
        nchannels = as_index(nchannels, "nchannels")
        if nframes < 0 or nchannels < 1:
            raise ValueError(f"invalid shape: {nframes} frames, {nchannels} channels")
        self._samplerate = samplerate
        self._nframes = nframes
        self._nchannels = nchannels
        self._dtype = np.dtype(dtype)
        self._coverage = _as_coverage(coverage, self._nframes)
        self._coverage_stops = tuple(extent.stop for extent in self._coverage)
        self._set_fill(fill)
        self._sample_format = sample_format or format_for_dtype(self._dtype)
        if self._sample_format.dtype != self._dtype:
            raise ValueError("sample_format does not match the output dtype")
        self._start_datetime: datetime | None = None
        self._channels: tuple[Channel, ...] = ()
        self._metadata: Mapping[str, Any] = {}
        self._set_source_path(source_path)
        self._set_description(
            start_datetime=start_datetime,
            channels=_as_channels(channels, self._nchannels),
            metadata=metadata or {},
        )

    def _set_description(
        self,
        *,
        start_datetime: DateTimeLike | None = None,
        channels: Sequence[Channel | str] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        """Replace the time anchor, channel descriptions or metadata.

        Arguments left as ``None`` keep their current value. Used by the
        constructor and by the sidecar loader, which learns the final values
        only after the files have been opened.
        """
        if start_datetime is not None:
            start = as_datetime(start_datetime, "start_datetime")
            if start.tzinfo is None:
                raise ValueError(
                    "start_datetime must be tz-aware: give its offset or zone, "
                    f"e.g. '{start.isoformat()}+00:00'; got {start_datetime!r}"
                )
            self._start_datetime = start
        if channels is not None:
            self._channels = _as_channels(channels, self._nchannels)
        if metadata is not None:
            self._metadata = copy_metadata(metadata)

    def _set_fill(self, fill: float | None) -> None:
        """Set the root read policy during construction or sidecar loading."""
        _check_fill(fill, self._dtype)
        self._fill = fill

    # --- the one method a subclass must write ---------------------------

    @abstractmethod
    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        """Return frames ``[start, stop)`` as an owned ``(stop - start, n)`` array.

        Arguments are already validated: ``0 <= start < stop <= nframes`` and
        ``channels`` is ``None`` (all, in order) or a non-empty list of valid
        indices. The entire range is inside recorded coverage. Composite
        implementations call their children's _read for recorded ranges only,
        bypassing child fill policies. The result has dtype ``self.dtype``.
        """

    # --- shape and format -----------------------------------------------

    @property
    def samplerate(self) -> float:
        """Frames per second."""
        return self._samplerate

    @property
    def nframes(self) -> int:
        """Total number of frames, gaps included."""
        return self._nframes

    @property
    def nchannels(self) -> int:
        return self._nchannels

    @property
    def dtype(self) -> np.dtype:
        """Dtype of the arrays that reads return."""
        return self._dtype

    @property
    def sample_format(self) -> SampleFormat:
        """Meaning of returned samples; PCM codes carry their meaningful bit depth.

        Ordinary floating reads contain full-scale-relative amplitude (or the values
        of a floating source). Integer arrays contain decoded PCM codes.
        Custom integer Sounds default to the full width of their dtype; pass
        sample_format explicitly for, e.g., PCM24 codes stored in int32.
        """
        return self._sample_format

    @property
    def channels(self) -> tuple[Channel, ...]:
        """One :class:`Channel` description per channel."""
        return self._channels

    @property
    def is_calibrated(self) -> bool:
        """Whether all channels declare calibration, independent of read dtype."""
        return all(channel.is_calibrated for channel in self._channels)

    @property
    def channel_names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self._channels)

    @property
    def duration(self) -> float:
        """Length in seconds, gaps included."""
        return self._nframes / self._samplerate

    @property
    def coverage(self) -> tuple[Extent, ...]:
        """Ranges with known samples in every channel, including silence but excluding fills."""
        return self._coverage

    @property
    def fill(self) -> float | None:
        """This object's gap-read policy; child fill settings are not inherited."""
        return self._fill

    @property
    def metadata(self) -> Mapping[str, Any]:
        """Independent snapshot of descriptive metadata (location, notes, …).

        The outer mapping is read-only. Nested containers are editable copies;
        changing them does not change this recording. Custom values must
        support independent deep copying, both on input and on access.
        """
        return metadata_snapshot(self._metadata)

    def _set_source_path(self, path: str | Path | None) -> None:
        # Keep the supplied spelling for callers and anchor relative paths
        # at open time for annotation documents written after a chdir.
        self._source_path = None if path is None else Path(path)
        self._absolute_source_path = (
            None if path is None else Path(os.path.abspath(path))
        )

    @property
    def source_path(self) -> Path | None:
        """The file this recording's description comes from, or ``None``.

        For a recording opened with :func:`~sound.open_sound` this is the
        supplied audio or sidecar path.
        ``open_sound(sound.source_path)`` opens the same recording again. An
        :class:`~sound.AudioFile` opened directly has its own path.

        It belongs to this object only. The parts of a recording keep their
        own (an audio file's path, or ``None``), and a recording combined in
        code, such as a :class:`~sound.SegmentedSound` of files, has
        ``None``: no file describes it. Values given in code, such as a
        ``samplerate`` override, come from no file and are not covered.

        The path is kept as it was given, so a relative path stays relative.
        """
        return self._source_path

    # --- time -----------------------------------------------------------

    @property
    def start_datetime(self) -> datetime | None:
        """Wall-clock time of frame 0; tz-aware, or ``None`` if unknown."""
        return self._start_datetime

    @property
    def end_datetime(self) -> datetime | None:
        """Wall-clock time just after the last frame, or ``None`` if unknown."""
        if self._start_datetime is None:
            return None
        return self.datetime_at(self._nframes)

    def frame_at(self, when: DateTimeLike) -> int:
        """Index of the frame nearest to ``when``; may lie outside the Sound.

        ``when`` is a ``datetime`` (``pandas.Timestamp`` included), ISO 8601
        text such as ``"2025-05-03T04:12:10"``, or a ``numpy.datetime64``.
        Finer than a microsecond is rounded to the nearest microsecond.

        Elapsed time is counted in UTC, so a change of the clocks between
        :attr:`start_datetime` and ``when`` does not shift the result. A time
        without an offset or zone is taken to be on the clock of
        :attr:`start_datetime`, i.e. in its ``tzinfo``. Where that is a zone
        with daylight saving time, a time in the hour that occurs twice when
        the clocks go back is the first of the two (``fold=0``), and a time in
        the hour that is skipped when they go forward is placed with the
        offset from before the change. Beware: pandas turns a column of times
        with a zone into ``datetime64`` values in UTC without a zone
        (``.values``, ``.to_numpy()``); give those with their zone, e.g. as
        ``Timestamp`` objects, or the result is off by the UTC offset.

        Raises
        ------
        ValueError
            The Sound has no :attr:`start_datetime`, or ``when`` is not a
            valid time.
        TypeError
            ``when`` is none of the accepted forms.
        """
        anchor = self._anchor()
        moment = as_datetime(when, "when")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=anchor.tzinfo)
        return round(seconds_between(anchor, moment) * self._samplerate)

    def datetime_at(self, frame: int) -> datetime:
        """Wall-clock time of ``frame``, to microsecond resolution.

        It is in the zone of :attr:`start_datetime`: across a change of the
        clocks for daylight saving time it is written with the new offset.
        """
        frame = as_index(frame, "frame")
        return add_seconds(self._anchor(), frame / self._samplerate)

    def _anchor(self) -> datetime:
        if self._start_datetime is None:
            raise ValueError("this Sound has no start_datetime")
        return self._start_datetime

    # --- reading --------------------------------------------------------

    def _calibration_scales(
        self, channels: int | list[int] | None, calibrated: bool
    ) -> np.ndarray | None:
        """Validate selected channels before I/O, retaining order and duplicates."""
        if not isinstance(calibrated, (bool, np.bool_)):
            raise TypeError("calibrated must be a boolean")
        if not calibrated:
            return None
        if self._dtype.kind != "f":
            raise ValueError(
                'calibrated reads require floating amplitudes; open with dtype="auto"'
            )
        indices = (
            range(self._nchannels)
            if channels is None
            else ([channels] if isinstance(channels, int) else channels)
        )
        scales = np.empty(len(indices), dtype=self._dtype)
        for column, index in enumerate(indices):
            channel = self._channels[index]
            if not channel.is_calibrated:
                raise ValueError(
                    f"channel {index} ({channel.name!r}) needs a finite nonzero "
                    "scale and a nonblank unit for calibrated reads"
                )
            with np.errstate(over="ignore", under="ignore"):
                scales[column] = channel.scale
            if not np.isfinite(scales[column]) or scales[column] == 0:
                raise ValueError(
                    f"channel {index} ({channel.name!r}) scale {channel.scale!r} "
                    f"must remain finite and nonzero in {self._dtype}"
                )
        return scales

    def read_frames(
        self,
        start: int = 0,
        count: int | None = None,
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
    ) -> np.ndarray:
        """Read ``count`` frames from ``start`` (default: to the end).

        Gaps at any nesting depth follow this object's :attr:`fill`; child
        fill settings are not inherited. Filling never changes :attr:`coverage`.
        Empty channel selections and zero-frame reads do not require fill.

        Shape is ``(count, nchannels)``; a list of channels gives
        ``(count, len(channels))`` and a single ``int`` drops the channel axis.

        With ``calibrated=True``, multiply floating amplitudes (including
        gap fills) by the selected channels' scales in this Sound's dtype.
        Each output column is in its channel's unit. Integer codes and missing
        or unusable calibrations raise ValueError before reading samples.

        Raises
        ------
        ValueError
            The range is not inside ``[0, nframes]``, a channel is out of
            range, or the read touches a gap and this object's fill is None.
        TypeError
            A frame or channel index is not an integer (booleans are excluded).
        """
        start = as_index(start, "start")
        count = self._nframes - start if count is None else as_index(count, "count")
        if start < 0 or count < 0 or start + count > self._nframes:
            raise ValueError(
                f"frames [{start}, {start + count}) outside [0, {self._nframes})"
            )
        ch = normalize_channels(channels, self._nchannels)
        scales = self._calibration_scales(ch, calibrated)
        return self._read_selected(start, count, ch, scales)

    def _read_selected(
        self,
        start: int,
        count: int,
        ch: int | list[int] | None,
        scales: np.ndarray | None,
    ) -> np.ndarray:
        """Read a validated range and apply only the outer Sound's calibration."""
        selected = [ch] if isinstance(ch, int) else ch
        if count == 0 or selected == []:
            width = self._nchannels if selected is None else len(selected)
            out = np.empty((count, width), dtype=self._dtype)
        else:
            out = self._read_with_gaps(start, start + count, selected)
            if scales is not None:
                # _read returns an owned array. Scale before creating window views.
                out *= scales
        return out[:, 0] if isinstance(ch, int) else out

    def _read_with_gaps(
        self, start: int, stop: int, channels: list[int] | None
    ) -> np.ndarray:
        """Apply this object's policy once; dispatch only recorded ranges."""
        i = bisect.bisect_right(self._coverage_stops, start)
        if i < len(self._coverage):
            extent = self._coverage[i]
            if extent.start <= start and stop <= extent.stop:
                return self._read(start, stop, channels)
        if self._fill is None:
            gap_start = start
            if i < len(self._coverage) and self._coverage[i].start <= start:
                gap_start = self._coverage[i].stop
                i += 1
            gap_stop = (
                min(stop, self._coverage[i].start) if i < len(self._coverage) else stop
            )
            raise ValueError(
                f"frames [{start}, {stop}) include unrecorded frames "
                f"[{gap_start}, {gap_stop}); set fill= on the outermost Sound "
                "to read across gaps"
            )
        width = self.nchannels if channels is None else len(channels)
        out = np.full((stop - start, width), self._fill, dtype=self.dtype)
        while i < len(self._coverage) and self._coverage[i].start < stop:
            extent = self._coverage[i]
            lo, hi = max(start, extent.start), min(stop, extent.stop)
            out[lo - start : hi - start] = self._read(lo, hi, channels)
            i += 1
        return out

    def read_at(
        self,
        when: DateTimeLike,
        duration: float | timedelta | np.timedelta64,
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
    ) -> np.ndarray:
        """Read ``duration`` starting at ``when``.

        ``when`` is taken as by :meth:`frame_at`: a time without an offset or
        zone is on the clock of :attr:`start_datetime`. ``duration`` is in
        seconds, or a ``timedelta`` (``pandas.Timedelta`` included) or
        ``numpy.timedelta64``. Both are rounded to the nearest frame.
        Calibration follows :meth:`read_frames`.

        Raises
        ------
        ValueError
            The Sound has no ``start_datetime``, ``when`` or ``duration`` is
            not valid, or the window is not inside the Sound.
        TypeError
            ``when`` or ``duration`` is none of the accepted forms.
        """
        duration = as_seconds(duration, "duration")
        if duration < 0:
            raise ValueError(f"duration must be non-negative; got {duration}")
        return self.read_frames(
            self.frame_at(when),
            round(duration * self._samplerate),
            channels,
            calibrated=calibrated,
        )

    def read_strided_frames(
        self,
        start: int,
        window_size: int,
        hop_size: int,
        n_windows: int | None = None,
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
    ) -> np.ndarray:
        """Read windows of ``window_size`` frames, ``hop_size`` apart.

        Shape is ``(n_windows, window_size[, n])``. ``n_windows=None`` means as
        many as fit. Overlapping windows come back as a read-only view on one
        contiguous read; copy it before writing. Windows that do not overlap
        are read one at a time, so memory stays proportional to the output.
        Positions and counts require integers, including for zero windows.
        A valid start with insufficient remaining frames returns zero windows
        when n_windows is omitted; an out-of-range start raises.
        Calibration follows :meth:`read_frames` and precedes windowing.
        """
        start = as_index(start, "start")
        window_size = as_index(window_size, "window_size")
        hop_size = as_index(hop_size, "hop_size")
        if not 0 <= start <= self._nframes:
            raise ValueError(f"start {start} outside [0, {self._nframes}]")
        if window_size < 1 or hop_size < 1:
            raise ValueError("window_size and hop_size must be >= 1")
        if n_windows is None:
            n_windows = max(0, (self._nframes - start - window_size) // hop_size + 1)
        else:
            n_windows = as_index(n_windows, "n_windows")
        if n_windows < 0:
            raise ValueError(f"n_windows must be non-negative; got {n_windows}")
        channels = normalize_channels(channels, self._nchannels)
        if (
            n_windows
            and start + (n_windows - 1) * hop_size + window_size > self._nframes
        ):
            raise ValueError("requested windows extend outside the Sound")
        scales = self._calibration_scales(channels, calibrated)
        if n_windows == 0:
            empty = self._read_selected(start, 0, channels, scales)
            return np.empty((0, window_size, *empty.shape[1:]), dtype=self._dtype)
        if hop_size < window_size:
            span = (n_windows - 1) * hop_size + window_size
            block = self._read_selected(start, span, channels, scales)
            windows = np.lib.stride_tricks.sliding_window_view(
                block, window_size, axis=0
            )[::hop_size]
            return np.moveaxis(windows, -1, 1)
        first = self._read_selected(start, window_size, channels, scales)
        out = np.empty((n_windows, *first.shape), dtype=self._dtype)
        out[0] = first
        for i in range(1, n_windows):
            out[i] = self._read_selected(
                start + i * hop_size, window_size, channels, scales
            )
        return out

    def iter_blocks(
        self,
        blocksize: int,
        start: int = 0,
        stop: int | None = None,
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
    ) -> Iterator[np.ndarray]:
        """Yield consecutive blocks of up to ``blocksize`` frames.

        Integer parameters and bounds are validated when iteration begins,
        even for an empty interval. Require 0 <= start <= stop <= nframes.
        Calibration follows :meth:`read_frames` and is checked at iteration start.
        """
        blocksize = as_index(blocksize, "blocksize")
        start = as_index(start, "start")
        stop = self._nframes if stop is None else as_index(stop, "stop")
        if not 0 <= start <= stop <= self._nframes:
            raise ValueError(
                f"frames [{start}, {stop}) outside [0, {self._nframes}) or reversed"
            )
        channels = normalize_channels(channels, self._nchannels)
        if blocksize < 1:
            raise ValueError(f"blocksize must be >= 1; got {blocksize}")
        scales = self._calibration_scales(channels, calibrated)
        for pos in range(start, stop, blocksize):
            yield self._read_selected(pos, min(blocksize, stop - pos), channels, scales)

    def slice_frames(self, start: int = 0, stop: int | None = None) -> SoundSlice:
        """Borrow frames ``[start, stop)`` without reading samples.

        Bounds are local integer frames with ``0 <= start <= stop <= nframes``.
        The default stop is the end. Coverage and timestamps follow the selected
        interval. Keep this sound open, or call :meth:`materialize` on the view
        before closing the source.
        """
        from ._slice import SoundSlice

        return SoundSlice(self, start, stop)

    def materialize(self) -> ArraySound:
        """Copy the entire sound into an independent :class:`~sound.ArraySound`.

        Allocate space for every frame, including gaps. Copy only covered audio,
        preserving sample format, coverage, fill, calibration and metadata.
        The copy keeps the start time but has no source path or frame offset.
        For a short excerpt of a long recording, call :meth:`slice_frames` first.
        """
        from ._array import ArraySound

        return ArraySound._from_sound(self)

    # --- writing --------------------------------------------------------

    def write(
        self,
        path: str | Path,
        start: int = 0,
        stop: int | None = None,
        channels: ChannelSelector = None,
        *,
        fill: float | None = None,
        encoding: str | None = None,
        clip: bool = False,
        overwrite: bool = False,
        sidecar: bool | None = None,
        progress: Callable[[int, int], object] | None = None,
    ) -> WriteResult:
        """Write frames ``[start, stop)`` to a new WAVE file.

        The whole Sound by default, so this also makes one file of a
        recording that consists of many. Nothing is changed in the files that
        the Sound reads.

        By default samples are copied exactly in a shared source encoding
        that the Sound can represent, or as floating values otherwise. Give
        ``encoding`` explicitly to convert: PCM uses full-scale scaling and
        rounding to nearest, ties to even, without dither. Non-finite values
        cannot be written as integer PCM. Out-of-range rounded codes raise
        unless ``clip=True`` explicitly enables saturation. A file larger
        than 4 GB is written as RF64.

        The file says what a WAVE file can say: when the stretch started (in
        its ``bext`` chunk, to the sample), the names of the channels, and
        the description, recordist, notes, copyright and location of
        :attr:`metadata` (in its ``bext``, ``LIST-INFO`` and ``iXML``
        chunks). A line in the coding history of the ``bext`` chunk says
        which frames of which files it was made from. What it cannot say is
        written to a sidecar next to it, ``<stem>.sound.yaml``: a time zone
        other than UTC, a sample rate that is not a whole number, the scale
        and unit of a channel, and the rest of the metadata.
        Use ``open_sound(result.source_path)`` to reopen the saved description.
        Without anything of the kind no sidecar is written.

        Parameters
        ----------
        path :
            The file to write, with the extension ``.wav``.
        start, stop :
            The frames to write; ``stop`` defaults to the end.
        channels :
            The channels to write, as for :meth:`read_frames`; all by default.
        fill :
            Value to write where nothing was recorded, e.g. ``0``. By default
            this Sound's fill; child settings are ignored. It applies to all
            nested gaps. Without a fill, a stretch with a gap is not written.
            Gap values become stored samples in the exported WAVE; its coverage
            is full when reopened, while source coverage remains unchanged.
        encoding :
            Explicit output encoding: ``"PCM_U8"``, ``"PCM_16"``,
            ``"PCM_24"``, ``"PCM_32"``, ``"FLOAT"`` or ``"DOUBLE"``.
            Authorizes quantization to PCM or precision changes to float.
        clip :
            Saturate out-of-range PCM codes. Requires an explicit integer
            encoding; never replaces NaN or infinity.
        overwrite :
            Replace an existing file, and the sidecar that is named after it.
            A file that this Sound reads is never replaced.
        sidecar :
            ``True`` writes a sidecar also if the file says everything,
            ``False`` writes none and lets go of what the file cannot say.
        progress :
            Called with the number of frames written and the number to write,
            after every block. An exception that it raises stops the writing.

        Returns
        -------
        WriteResult
            The audio path, optional sidecar path and path to reopen the export.

        Raises
        ------
        FileExistsError
            The file or its sidecar exists and ``overwrite`` is false.
        ValueError
            The frames are not a stretch of the Sound or include a gap and
            there is no ``fill``, the path is not a WAVE file or is one of
            the files that are read, or the samples cannot be written.
        SaveInProgressError
            Another writer or recovery owns the destination, or an unfinished
            transaction requires recovery.
        SaveRecoveryError
            Recovery or cleanup failed; see the error for retained files and
            the original and recovery exceptions.
        ImportError
            A sidecar is needed and PyYAML is not installed.

        Notes
        -----
        Audio and its associated sidecar are prepared before publication.
        Before commit, handled failures restore the previous pair; a failed
        rollback retains recovery files and raises SaveRecoveryError. After
        commit, cleanup errors retain the new consistent pair. Interrupted
        transactions block open_sound until recover_save is called after the
        writer stops. A small hidden writer lock file is retained. This is
        not an atomic two-file view for other applications or existing readers;
        callers must coordinate concurrent reading and writing. Power-loss
        durability depends on the filesystem and platform.
        """
        from ._wavewriter import write_wave

        return write_wave(
            self,
            path,
            start,
            stop,
            channels,
            fill=fill,
            encoding=encoding,
            clip=clip,
            overwrite=overwrite,
            sidecar=sidecar,
            progress=progress,
        )

    # --- looking --------------------------------------------------------

    def describe(self, *, chunks: bool = False) -> Info:
        """Describe this sound in detail, as a tree of labelled values.

        This is :func:`sound.describe` for this sound. At the prompt the
        result shows as indented text; use :meth:`Info.find` to pick out one
        value. Values are formatted text for reading; for numbers to compute
        with, use this sound's properties.

        This includes the source path when known. Only
        :func:`sound.describe_path` captures warnings raised while opening it.

        Parameters
        ----------
        chunks :
            Include the chunk-by-chunk contents of RIFF/WAVE files. Off by
            default, as the listing can be long.
        """
        from ._info import describe

        return describe(self, chunks=chunks)

    def browse(self, *, title: str | None = None, block: bool | None = None) -> Any:
        """Open a window that shows this sound as oscillogram and spectrogram.

        This needs the ``soundexplorer`` package, the graphical programs
        built on this library, which is installed separately; without it
        this raises :class:`ImportError`. It is ``soundexplorer.browse`` for
        this sound; see there for ``title`` and ``block``, and for what it
        returns.

        In IPython and Jupyter the window stays open while you go on working.
        Anywhere else this waits until you close it. The window reads from
        this sound as long as it is open, so close the window first.
        """
        try:
            from soundexplorer import browse
        except ModuleNotFoundError as e:
            if e.name != "soundexplorer":
                raise
            raise ImportError(
                "browse() needs the soundexplorer package (the graphical "
                "programs built on sound), which is not installed"
            ) from e
        return browse(self, title=title, block=block)

    # --- lifecycle ------------------------------------------------------

    def close(self) -> None:  # noqa: B027 - optional hook, not abstract
        """Release file handles. The default does nothing."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__}: {self._nframes} frames, "
            f"{self._nchannels} ch, {self._samplerate:g} Hz>"
        )
