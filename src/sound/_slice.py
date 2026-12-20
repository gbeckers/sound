"""Frame intervals that borrow their original sound."""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime

import numpy as np

from ._datetimes import DateTimeLike
from ._indices import as_index
from ._sound import Extent, Sound


class SoundSlice(Sound):
    """A borrowed view of frames ``[start, stop)`` of a sound.

    Usually created by :meth:`Sound.slice_frames`. Keep the original sound open
    while using the view. Closing the view does nothing. Local frame zero is
    :attr:`start_frame` in :attr:`source`, even for a slice of a slice.
    """

    def __init__(self, source: Sound, start: int = 0, stop: int | None = None) -> None:
        start = as_index(start, "start")
        stop = source.nframes if stop is None else as_index(stop, "stop")
        if not 0 <= start <= stop <= source.nframes:
            raise ValueError(
                f"frames [{start}, {stop}) outside [0, {source.nframes}) or reversed"
            )

        # Validate against the immediate parent before translating to the root.
        if isinstance(source, SoundSlice):
            start += source.start_frame
            stop += source.start_frame
            source = source.source
        self._source = source
        self._start_frame = start
        coverage = []
        first = bisect_right(source._coverage_stops, start)
        for i in range(first, len(source.coverage)):
            extent = source.coverage[i]
            if extent.start >= stop:
                break
            lo, hi = max(start, extent.start), min(stop, extent.stop)
            if lo < hi:
                coverage.append(Extent(lo - start, hi - start))
        super().__init__(
            samplerate=source.samplerate,
            nframes=stop - start,
            nchannels=source.nchannels,
            dtype=source.dtype,
            sample_format=source.sample_format,
            coverage=coverage,
            fill=source.fill,
            start_datetime=source.datetime_at(start)
            if source.start_datetime is not None
            else None,
            channels=source.channels,
            metadata=source.metadata,
        )

    @property
    def source(self) -> Sound:
        """The original sound, which may itself be a composite recording."""
        return self._source

    @property
    def start_frame(self) -> int:
        """Offset of this view's frame zero in the original sound."""
        return self._start_frame

    def datetime_at(self, frame: int) -> datetime:
        """Use the original clock to avoid rounding the view's time anchor twice."""
        return self.source.datetime_at(self.start_frame + as_index(frame, "frame"))

    def frame_at(self, when: DateTimeLike) -> int:
        """Round on the original clock, then translate to local frames."""
        return self.source.frame_at(when) - self.start_frame

    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        offset = self.start_frame
        return self.source._read(offset + start, offset + stop, channels)
