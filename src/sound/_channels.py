"""
Channel-selection helpers.

Used by :class:`~sound.Sound` to support the `channels`
parameter on `read_frames` / `read_strided_frames`.

A `ChannelSelector` is one of:

- `None` — all channels (current default behavior).
- `int` — a single channel; the channel dimension is **dropped** from the
  output (mimics numpy's basic indexing).
- `Sequence[int]` — multiple channels; the channel dimension is **kept**,
  sized to len(channels) (mimics numpy's fancy indexing).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence, Set
from typing import cast

import numpy as np

from ._indices import as_index

type ChannelSelector = int | Sequence[int] | None


def normalize_channels(
    channels: ChannelSelector, nchannels: int
) -> int | list[int] | None:
    """Validate ``channels`` against ``nchannels``; return canonical form.

    - ``None`` → ``None`` (all channels).
    - ``int`` / numpy integer → ``int``.
    - ``Sequence[int]`` → ``list[int]``.
    Entries use the integer-index protocol, not int() coercion. Booleans,
    floats and numeric text are rejected; order and duplicates are retained.

    Raises:
        ValueError: an entry is outside ``[0, nchannels)``.
        TypeError: ``channels`` is not one of the supported forms.
    """
    if channels is None:
        return None
    if isinstance(channels, (bool, np.bool_)):
        raise TypeError("channels must be an integer or sequence, not a boolean")
    if isinstance(channels, (str, bytes, bytearray, Mapping, Set)):
        raise TypeError(
            "channels must be an integer or an ordered sequence of integers"
        )
    try:
        ch = as_index(channels, "channels")
    except TypeError:
        try:
            entries = iter(cast(Iterable[object], channels))
        except TypeError as error:
            raise TypeError(
                "channels must be an integer, an ordered sequence of integers, or None"
            ) from error
    else:
        if not 0 <= ch < nchannels:
            raise ValueError(f"channel {ch} out of range [0, {nchannels})")
        return ch
    ch_list = [as_index(c, f"channels[{i}]") for i, c in enumerate(entries)]
    for i, ch in enumerate(ch_list):
        if not 0 <= ch < nchannels:
            raise ValueError(
                f"channels[{i}]: channel {ch} out of range [0, {nchannels})"
            )
    return ch_list


def select_channels_and_copy(
    arr: np.ndarray, channels: int | list[int] | None
) -> np.ndarray:
    """Select channels from the last axis and return an owned array.

    ``int`` drops the channel dimension; ``list[int]`` keeps it; ``None``
    keeps all channels. The result always owns its data, so it remains
    valid after an mmap context manager exits.
    """
    if channels is None:
        return arr.copy()
    if isinstance(channels, int):
        return arr[..., channels].copy()
    return arr[..., channels]  # fancy index → fresh owned array


def channel_slice_contiguous(
    arr: np.ndarray, channels: int | list[int] | None
) -> np.ndarray:
    """Channel-select and return a C-contiguous, owned array.

    Used by the strided-window path: subsequent ``as_strided`` needs a
    C-contiguous buffer to stride over. Numpy fancy indexing along a
    single axis can produce F-order output (strides depend on axis being
    indexed), so we force C-order explicitly.
    """
    if channels is None:
        return np.ascontiguousarray(arr)
    if isinstance(channels, int):
        # arr[..., int] is a 1D view (likely strided); copy() gives contiguous.
        return arr[..., channels].copy()
    return np.ascontiguousarray(arr[..., channels])


def strided_out_shape(
    n_windows: int,
    window_size: int,
    nchannels: int,
    channels: int | list[int] | None,
) -> tuple[int, ...]:
    """Output shape for :meth:`read_strided_frames` given a channel selector."""
    if isinstance(channels, int):
        return (n_windows, window_size)
    if channels is None:
        return (n_windows, window_size, nchannels)
    return (n_windows, window_size, len(channels))


def empty_strided_shape(
    window_size: int, nchannels: int, channels: int | list[int] | None
) -> tuple[int, ...]:
    """Empty-result shape when fewer than ``window_size`` frames are available."""
    if isinstance(channels, int):
        return (0, window_size)
    if channels is None:
        return (0, window_size, nchannels)
    return (0, window_size, len(channels))
