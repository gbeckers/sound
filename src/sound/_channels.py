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

from collections.abc import Sequence

import numpy as np

type ChannelSelector = int | Sequence[int] | None


def normalize_channels(
    channels: ChannelSelector, nchannels: int
) -> int | list[int] | None:
    """Validate ``channels`` against ``nchannels``; return canonical form.

    - ``None`` → ``None`` (all channels).
    - ``int`` / numpy integer → ``int``.
    - ``Sequence[int]`` → ``list[int]``.

    Raises:
        ValueError: an entry is outside ``[0, nchannels)``.
        TypeError: ``channels`` is not one of the supported forms.
    """
    if channels is None:
        return None
    if isinstance(channels, bool):
        raise TypeError("channels must be int, Sequence[int], or None; got bool")
    if isinstance(channels, (int, np.integer)):
        ch = int(channels)
        if not 0 <= ch < nchannels:
            raise ValueError(f"channel {ch} out of range [0, {nchannels})")
        return ch
    try:
        ch_list = [int(c) for c in channels]
    except (TypeError, ValueError) as e:
        raise TypeError(
            "channels must be int, Sequence[int], or None; "
            f"got {type(channels).__name__}"
        ) from e
    for ch in ch_list:
        if not 0 <= ch < nchannels:
            raise ValueError(f"channel {ch} out of range [0, {nchannels})")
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
