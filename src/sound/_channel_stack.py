"""Channel-stacked :class:`Sound` — split-channel files as one recording.

:class:`ChannelStackSound` presents several simultaneous Sounds as one whose
channels are the children's channels, in order. The common case is a recorder
that writes each microphone, or each channel group, to its own file.
"""

from __future__ import annotations

import bisect
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from ._datetimes import DateTimeLike
from ._samples import composite_format
from ._sound import Channel, Sound


class ChannelStackSound(Sound):
    """A :class:`Sound` built by stacking the channels of several children.

    Parameters
    ----------
    children :
        Sounds that cover the same time span. All must share ``samplerate``
        and ``nframes``, with identical recorded coverage. File boundaries may
        differ. Stacking asserts frame alignment; lengths do not prove it.
        Floating representations promote to a common dtype;
        integer children must have identical decoded-code conventions.
    fill :
        Value for any unrecorded frame, including gaps in children. ``None``
        raises on gap reads. Child fill settings are not inherited.
    start_datetime :
        Time of frame 0, with its zone or offset; as for :class:`Sound`. By
        default the first child's. The other children's
        timestamps are not compared with it: recorders that write one file per
        channel often stamp them a moment apart.
    channels :
        Channel descriptions for the stack. By default the children's own.
    metadata :
        Descriptive metadata. By default the first child's.

    Raises
    ------
    ValueError
        No children, or a property mismatch among them.
    """

    def __init__(
        self,
        children: Sequence[Sound],
        *,
        fill: float | None = None,
        start_datetime: DateTimeLike | None = None,
        channels: Sequence[Channel | str] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        children = tuple(children)
        if not children:
            raise ValueError("ChannelStackSound requires at least one child")
        first = children[0]
        sample_format, dtype = composite_format(
            [c.sample_format for c in children], [c.dtype for c in children]
        )
        for i, c in enumerate(children[1:], start=1):
            for name in ("samplerate", "nframes"):
                if getattr(c, name) != getattr(first, name):
                    raise ValueError(
                        f"{name} mismatch at child {i}: "
                        f"{getattr(c, name)} != {getattr(first, name)}"
                    )
            if c.coverage != first.coverage:
                raise ValueError(
                    f"coverage mismatch at child {i}: stacked channels must "
                    "share the same recorded frame ranges"
                )
        if start_datetime is None:
            start_datetime = first.start_datetime
        if channels is None:
            own = [ch for c in children for ch in c.channels]
            if len({ch.name for ch in own}) < len(own):
                # e.g. every mono file calls its channel "ch0"
                own = [Channel(f"ch{i}", ch.scale, ch.unit) for i, ch in enumerate(own)]
            channels = own
        self._children = children
        offsets = [0]
        for c in children[:-1]:
            offsets.append(offsets[-1] + c.nchannels)
        self._ch_offsets = tuple(offsets)
        super().__init__(
            samplerate=first.samplerate,
            nframes=first.nframes,
            nchannels=offsets[-1] + children[-1].nchannels,
            dtype=dtype,
            sample_format=sample_format,
            coverage=first.coverage,
            fill=fill,
            start_datetime=start_datetime,
            channels=channels,
            metadata=first.metadata if metadata is None else metadata,
        )

    @property
    def children(self) -> tuple[Sound, ...]:
        return self._children

    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        count = stop - start
        if channels is None:
            parts = [c._read(start, stop, None) for c in self._children]
            return (
                parts[0] if len(parts) == 1 else np.concatenate(parts, axis=1)
            ).astype(self.dtype, copy=False)
        # One read per child, columns placed in the requested order.
        by_child: dict[int, list[tuple[int, int]]] = {}
        for column, channel in enumerate(channels):
            child = bisect.bisect_right(self._ch_offsets, channel) - 1
            by_child.setdefault(child, []).append(
                (column, channel - self._ch_offsets[child])
            )
        out = np.empty((count, len(channels)), dtype=self.dtype)
        for child, items in by_child.items():
            block = self._children[child]._read(
                start, stop, [local for _, local in items]
            )
            out[:, [column for column, _ in items]] = block
        return out

    def close(self) -> None:
        for c in self._children:
            c.close()

    def __repr__(self) -> str:
        return (
            f"<ChannelStackSound: {len(self._children)} children, {self.nframes} "
            f"frames, {self.nchannels} ch, {self.samplerate:g} Hz>"
        )
