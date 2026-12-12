"""Segmented :class:`Sound` — several Sounds placed on one timeline.

:class:`SegmentedSound` presents a sequence of Sounds as one, each child
sitting at an integer frame offset. It covers two situations:

- A continuous recording that a recorder split over several files (a file
  size limit, file rotation). Each child starts where the previous one ends.
- An intermittent recording, such as a triggered recorder that saves separate
  sound events. Children are separated by gaps of unrecorded time.

The timeline includes the gaps, so frame ``N`` is always at
``start_datetime + N / samplerate``. :attr:`SegmentedSound.coverage` lists the
frame ranges that hold recorded samples. A read that touches a gap raises
unless a ``fill`` value was given.
"""

from __future__ import annotations

import bisect
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from ._datetimes import DateTimeLike, in_utc
from ._samples import composite_format
from ._sound import Channel, Extent, Sound


class SegmentedSound(Sound):
    """A :class:`Sound` built from children placed at frame offsets.

    Parameters
    ----------
    children :
        Sounds in time order. All must share ``samplerate`` and ``nchannels``.
        Floating representations promote to a common dtype; integer children
        must have identical decoded-code conventions.
    offsets :
        Frame at which each child starts. The first must be 0 and children
        may not overlap. ``None`` (default) places each child directly after
        the previous one.
    fill :
        Value for frames that fall in a gap, e.g. ``0`` or ``float("nan")``.
        ``None`` (default) makes any read that touches a gap raise.
    start_datetime :
        Time of frame 0, with its zone or offset; as for :class:`Sound`. By
        default the first child's.
    channels :
        Channel descriptions. By default the first child's.
    metadata :
        Descriptive metadata. By default the first child's.

    Raises
    ------
    ValueError
        No children, a property mismatch among them, offsets that overlap or
        do not start at 0, or a ``fill`` that ``dtype`` cannot represent.
    """

    def __init__(
        self,
        children: Sequence[Sound],
        offsets: Sequence[int] | None = None,
        *,
        fill: float | None = None,
        start_datetime: DateTimeLike | None = None,
        channels: Sequence[Channel | str] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        children = tuple(children)
        if not children:
            raise ValueError("SegmentedSound requires at least one child")
        first = children[0]
        sample_format, dtype = composite_format(
            [c.sample_format for c in children], [c.dtype for c in children]
        )
        for i, c in enumerate(children[1:], start=1):
            for name in ("samplerate", "nchannels"):
                if getattr(c, name) != getattr(first, name):
                    raise ValueError(
                        f"{name} mismatch at child {i}: "
                        f"{getattr(c, name)} != {getattr(first, name)}"
                    )
        if offsets is None:
            offsets = [0]
            for c in children[:-1]:
                offsets.append(offsets[-1] + c.nframes)
        offsets = tuple(int(o) for o in offsets)
        if len(offsets) != len(children):
            raise ValueError(f"{len(offsets)} offsets for {len(children)} children")
        if offsets[0] != 0:
            raise ValueError(f"the first offset must be 0; got {offsets[0]}")
        for i in range(1, len(children)):
            previous_end = offsets[i - 1] + children[i - 1].nframes
            if offsets[i] < previous_end:
                raise ValueError(
                    f"child {i} starts at frame {offsets[i]}, before child "
                    f"{i - 1} ends at frame {previous_end}"
                )
        if fill is not None and first.dtype.kind in "iu" and fill != int(fill):
            raise ValueError(f"fill={fill!r} cannot be stored in dtype {first.dtype}")
        self._children = children
        self._offsets = offsets
        self._fill = fill
        super().__init__(
            samplerate=first.samplerate,
            nframes=offsets[-1] + children[-1].nframes,
            nchannels=first.nchannels,
            dtype=dtype,
            sample_format=sample_format,
            start_datetime=(
                first.start_datetime if start_datetime is None else start_datetime
            ),
            channels=first.channels if channels is None else channels,
            metadata=first.metadata if metadata is None else metadata,
        )

    @classmethod
    def from_datetimes(
        cls, children: Sequence[Sound], *, fill: float | None = None, **kwargs: Any
    ) -> SegmentedSound:
        """Place children by their own ``start_datetime``.

        Children are sorted by start time, so input order does not matter.
        Each offset is the child's distance from the earliest start, rounded
        to the nearest frame.

        Raises
        ------
        ValueError
            A child has no ``start_datetime``, or children overlap.
        """
        if any(c.start_datetime is None for c in children):
            raise ValueError("every child needs a start_datetime")
        if not children:
            raise ValueError("SegmentedSound requires at least one child")
        ordered = sorted(children, key=lambda c: in_utc(c.start_datetime))  # type: ignore[arg-type]
        first = ordered[0]
        offsets = [first.frame_at(c.start_datetime) for c in ordered]  # type: ignore[arg-type]
        return cls(ordered, offsets, fill=fill, **kwargs)

    @property
    def children(self) -> tuple[Sound, ...]:
        return self._children

    @property
    def offsets(self) -> tuple[int, ...]:
        """Frame at which each child starts."""
        return self._offsets

    @property
    def fill(self) -> float | None:
        return self._fill

    @property
    def coverage(self) -> tuple[Extent, ...]:
        extents: list[Extent] = []
        for offset, child in zip(self._offsets, self._children, strict=True):
            for e in child.coverage:
                start, stop = offset + e.start, offset + e.stop
                if extents and extents[-1].stop == start:
                    extents[-1] = Extent(extents[-1].start, stop)
                else:
                    extents.append(Extent(start, stop))
        return tuple(extents)

    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        # Children that intersect [start, stop), as (child, local start, local stop).
        pieces: list[tuple[int, int, int]] = []
        covered = start
        gap: tuple[int, int] | None = None
        i = max(bisect.bisect_right(self._offsets, start) - 1, 0)
        while i < len(self._children) and self._offsets[i] < stop:
            offset = self._offsets[i]
            lo = max(start, offset)
            hi = min(stop, offset + self._children[i].nframes)
            if lo < hi:
                if gap is None and lo > covered:
                    gap = (covered, lo)
                pieces.append((i, lo - offset, hi - offset))
                covered = hi
            i += 1
        if gap is None and covered < stop:
            gap = (covered, stop)
        if gap is not None and self._fill is None:
            raise ValueError(
                f"frames [{start}, {stop}) include unrecorded frames "
                f"[{gap[0]}, {gap[1]}); pass fill= to read across gaps"
            )
        if gap is None and len(pieces) == 1:
            i, lo, hi = pieces[0]
            return (
                self._children[i]
                .read_frames(lo, hi - lo, channels)
                .astype(self.dtype, copy=False)
            )
        width = self.nchannels if channels is None else len(channels)
        if gap is None:
            out = np.empty((stop - start, width), dtype=self.dtype)
        else:
            out = np.full((stop - start, width), self._fill, dtype=self.dtype)
        for i, lo, hi in pieces:
            at = self._offsets[i] + lo - start
            out[at : at + hi - lo] = self._children[i].read_frames(
                lo, hi - lo, channels
            )
        return out

    def close(self) -> None:
        for c in self._children:
            c.close()

    def __repr__(self) -> str:
        return (
            f"<SegmentedSound: {len(self._children)} segments, {self.nframes} "
            f"frames, {self.nchannels} ch, {self.samplerate:g} Hz>"
        )
