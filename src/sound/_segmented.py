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
from ._indices import as_index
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
        ``None`` (default) makes any read that touches a gap raise, including
        gaps inside children. This object's policy overrides child policies;
        filling does not change recorded coverage.
    start_datetime :
        Time of frame 0, with its zone or offset; as for :class:`Sound`. By
        default the first child's.
    channels :
        Channel descriptions. By default the first child's, requiring exact
        agreement of scale and unit at each channel position across children.
        Names may differ; the first child's names are retained. Explicit
        descriptions replace this check and assert that they apply throughout
        the result. Names alone explicitly remove calibration. No samples are
        rescaled and no missing calibration or unit conversion is inferred.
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
            if channels is None:
                for channel, (reference, candidate) in enumerate(
                    zip(first.channels, c.channels, strict=True)
                ):
                    if (
                        candidate.scale != reference.scale
                        or candidate.unit != reference.unit
                    ):
                        raise ValueError(
                            f"calibration mismatch at child {i}, channel {channel}: "
                            f"scale={candidate.scale!r}, unit={candidate.unit!r}; "
                            f"child 0 has scale={reference.scale!r}, "
                            f"unit={reference.unit!r}. Supply channels explicitly "
                            "only if one description applies to the whole result; "
                            "this does not rescale samples."
                        )
        if offsets is None:
            offsets = [0]
            for c in children[:-1]:
                offsets.append(offsets[-1] + c.nframes)
        offsets = tuple(as_index(o, f"offsets[{i}]") for i, o in enumerate(offsets))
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
        self._children = children
        self._offsets = offsets
        super().__init__(
            samplerate=first.samplerate,
            nframes=offsets[-1] + children[-1].nframes,
            nchannels=first.nchannels,
            dtype=dtype,
            sample_format=sample_format,
            coverage=[
                Extent(offset + extent.start, offset + extent.stop)
                for offset, child in zip(offsets, children, strict=True)
                for extent in child.coverage
            ],
            fill=fill,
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
            A child has no ``start_datetime``, children overlap, or their
            properties (including inherited calibration) do not agree.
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

    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        # Children that intersect [start, stop), as (child, local start, local stop).
        pieces: list[tuple[int, int, int]] = []
        i = max(bisect.bisect_right(self._offsets, start) - 1, 0)
        while i < len(self._children) and self._offsets[i] < stop:
            offset = self._offsets[i]
            lo = max(start, offset)
            hi = min(stop, offset + self._children[i].nframes)
            if lo < hi:
                pieces.append((i, lo - offset, hi - offset))
            i += 1
        if len(pieces) == 1:
            i, lo, hi = pieces[0]
            return (
                self._children[i]._read(lo, hi, channels).astype(self.dtype, copy=False)
            )
        width = self.nchannels if channels is None else len(channels)
        out = np.empty((stop - start, width), dtype=self.dtype)
        for i, lo, hi in pieces:
            at = self._offsets[i] + lo - start
            out[at : at + hi - lo] = self._children[i]._read(lo, hi, channels)
        return out

    def close(self) -> None:
        for c in self._children:
            c.close()

    def __repr__(self) -> str:
        return (
            f"<SegmentedSound: {len(self._children)} segments, {self.nframes} "
            f"frames, {self.nchannels} ch, {self.samplerate:g} Hz>"
        )
