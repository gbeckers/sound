"""Spectrogram of a stretch of a Sound, built up from samples of it.

A :class:`Scan` describes one picture: a range of frames shown as ``width``
columns, of one channel or of several that are read together. It never reads
more than it has to. Each column is divided into
strata, and one FFT window is read per stratum, the strata being visited in an
order that keeps the windows evenly spread at every moment. The first round
gives one window per column, which is enough for a coarse picture; later
rounds add windows in between and are folded into the running mean and
maximum of each column.

Zoomed in far enough, the strata are as small as the hop of an ordinary
spectrogram and the result is exact (:attr:`Scan.exact`). Zoomed out, the
number of windows per column is capped and the picture is a sample of the
sound: the mean is an estimate, and short events can be missed.

Nothing here depends on Qt. A scan is run in one thread while another takes
:meth:`Scan.snapshot` s of it.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from sound import Sound

# Columns handled between two looks at whether to stop.
_CHUNK = 64
# Windows closer together than this many window lengths are read as one block.
_BLOCK_FACTOR = 8
# The first round visits every 8th column first, so that a slow disk shows the
# whole width early.
_INTERLEAVE = (0, 4, 2, 6, 1, 5, 3, 7)


@dataclass(frozen=True)
class Snapshot:
    """What a scan knows at one moment; arrays are indexed by column.

    ``mean`` and ``peak`` are power per frequency bin, scaled so that a
    full-scale sine gives 1. ``low`` and ``high`` bound the samples seen.
    Columns with ``count == 0`` hold no data: they are not reached yet, or lie
    in a gap of the recording if ``visited``.
    """

    mean: np.ndarray  # (width, nbins)
    peak: np.ndarray  # (width, nbins)
    low: np.ndarray  # (width,)
    high: np.ndarray  # (width,)
    count: np.ndarray  # (width,)
    visited: np.ndarray  # (width,)
    progress: float
    done: bool


def _spread(n: int) -> list[int]:
    """``range(n)`` in an order of which every beginning is evenly spread."""
    bits = max(1, (n - 1).bit_length())
    order = sorted(range(n), key=lambda i: int(format(i, f"0{bits}b")[::-1], 2))
    # Start in the middle rather than at the left edge.
    return [(i + n // 2) % n for i in order]


class Scan:
    """A progressive spectrogram of frames ``[start, stop)`` in ``width`` columns.

    Parameters
    ----------
    sound :
        What to read. Only :meth:`run` reads it.
    start, stop :
        The frames shown; may be fractional, must lie within the sound.
    width :
        Number of columns.
    channel :
        The channel shown.
    channels :
        The channels shown, if they are more than one or not ``channel``.
        They are read together, from the same windows, and each has its own
        :meth:`snapshot`.
    nfft :
        Window length in frames.
    padding :
        How many times its own length a window is made with zeros before it
        is transformed. More gives more bins, which draws the spectrum more
        smoothly along frequency without resolving more.
    max_windows :
        Windows read per column where the scan samples, which it does where
        covering everything would take more than twice as many.
    seed :
        Seeds the jitter of sampled windows, so a scan can be repeated.
    """

    def __init__(
        self,
        sound: Sound,
        start: float,
        stop: float,
        width: int,
        *,
        channel: int = 0,
        channels: Sequence[int] | None = None,
        nfft: int = 1024,
        padding: int = 1,
        max_windows: int = 32,
        seed: int = 0,
    ) -> None:
        if not (0 <= start < stop <= sound.nframes) or width < 1:
            raise ValueError(f"cannot show frames [{start}, {stop}) in {width} columns")
        self.sound = sound
        self.start = float(start)
        self.stop = float(stop)
        self.width = int(width)
        #: The channels read, in the order of the snapshots.
        self.channels = (channel,) if channels is None else tuple(channels)
        if not self.channels:
            raise ValueError("no channels to show")
        self.nfft = nfft
        self.padding = padding
        self.nbins = nfft * padding // 2 + 1
        #: Frames per column.
        self.span = (self.stop - self.start) / self.width
        needed = max(1, math.ceil(self.span / (nfft // 2)))
        #: Whether the finished scan covers all of the sound that is shown. It
        #: does where sampling would come to reading nearly everything anyway.
        self.exact = needed <= 2 * max_windows
        #: Windows read per column once the scan is done.
        self.nwindows = needed if self.exact else max_windows

        stratum = self.span / self.nwindows
        # Sampled windows are moved about within their stratum, so that their
        # regular spacing cannot beat with something periodic in the sound.
        self._jitter = 0.0 if self.exact else max(0.0, 1.0 - nfft / stratum)
        self._rng = np.random.default_rng(seed)
        # The part of a window that belongs to its stratum alone.
        self._core = int(min(nfft, max(1, math.ceil(stratum))))
        window = np.hanning(nfft + 1)[:-1].astype(np.float32)
        self._window = window
        self._scale = np.float32((2.0 / window.sum()) ** 2)
        if sound.dtype.kind in "iu":
            self._scale *= np.float32(1.0 / (np.iinfo(sound.dtype).max + 1.0) ** 2)
            self._unit = 1.0 / (np.iinfo(sound.dtype).max + 1.0)
        else:
            self._unit = 1.0
        self._extent_starts = np.array([e.start for e in sound.coverage], dtype="i8")
        self._extent_stops = np.array([e.stop for e in sound.coverage], dtype="i8")

        self._lock = threading.Lock()
        # Per channel; what follows them is the same for all channels.
        shape = (len(self.channels), self.width)
        self._total = np.zeros((*shape, self.nbins), dtype=np.float32)
        self._peak = np.zeros((*shape, self.nbins), dtype=np.float32)
        self._low = np.full(shape, np.inf, dtype=np.float32)
        self._high = np.full(shape, -np.inf, dtype=np.float32)
        self._count = np.zeros(self.width, dtype=np.int32)
        self._visited = np.zeros(self.width, dtype=bool)
        self._windows_done = 0
        #: Goes up whenever there is more to show.
        self.version = 0
        self.first_round_done = False
        self.done = False

    # --- running ---------------------------------------------------------

    def run(self, stop: Callable[[], bool] = lambda: False) -> bool:
        """Read and transform until done; returns whether it got that far.

        ``stop`` is called between chunks of work, and ends the scan when it
        returns true.
        """
        first, *rest = _spread(self.nwindows)
        columns = np.arange(self.width)
        if self.span > _BLOCK_FACTOR * self.nfft:
            columns = np.concatenate([columns[i::8] for i in _INTERLEAVE])
        for i in range(0, self.width, _CHUNK):
            if stop():
                return False
            self._add(np.sort(columns[i : i + _CHUNK]), [first])
        self.first_round_done = True
        if self.exact and rest:
            # Everything shown is going to be read: do so once, left to right.
            per_step = max(1, _CHUNK // len(rest))
            for i in range(0, self.width, per_step):
                if stop():
                    return False
                self._add(np.arange(i, min(i + per_step, self.width)), rest)
        else:
            for stratum in rest:
                for i in range(0, self.width, _CHUNK):
                    if stop():
                        return False
                    self._add(np.arange(i, min(i + _CHUNK, self.width)), [stratum])
        self.done = True
        self.version += 1
        return True

    def _add(self, columns: np.ndarray, strata: list[int]) -> None:
        """Read one window per column and stratum, and fold them in."""
        position = (np.asarray(strata)[None, :] + 0.5) / self.nwindows
        if self._jitter:
            offsets = self._rng.uniform(-0.5, 0.5, (len(columns), len(strata)))
            position = position + offsets * self._jitter / self.nwindows
        centres = self.start + (columns[:, None] + position) * self.span
        starts = np.rint(centres - self.nfft / 2).astype(np.int64)
        frames, valid = self._read_windows(starts.ravel())

        # The first axis of all of these is the channel.
        shape = (len(self.channels), *starts.shape)
        core = frames[..., (self.nfft - self._core) // 2 :][..., : self._core]
        low = core.min(axis=-1).reshape(shape)
        high = core.max(axis=-1).reshape(shape)
        frames -= frames.mean(axis=-1, keepdims=True)
        frames *= self._window
        spectrum = np.fft.rfft(frames, n=self.nfft * self.padding, axis=-1)
        power = (spectrum.real**2 + spectrum.imag**2).astype(np.float32)
        power *= self._scale
        power = power.reshape(*shape, self.nbins)
        valid = valid.reshape(starts.shape)
        counts = valid.sum(axis=1)
        low = np.where(valid, low, np.inf).min(axis=2) * self._unit
        high = np.where(valid, high, -np.inf).max(axis=2) * self._unit

        with self._lock:
            self._low[:, columns] = np.minimum(self._low[:, columns], low)
            self._high[:, columns] = np.maximum(self._high[:, columns], high)
            self._total[:, columns] += power.sum(axis=2)
            self._peak[:, columns] = np.maximum(
                self._peak[:, columns], power.max(axis=2)
            )
            self._count[columns] += counts
            self._visited[columns] = True
            self._windows_done += starts.size
            self.version += 1

    def _read_windows(self, starts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Windows beginning at ``starts``, and which of them hold data.

        The windows are float32, one row per window for each channel:
        ``(channels, windows, nfft)``. A window that reaches past the recorded stretch it is centred in is
        padded with zeros; one centred in a gap holds no data.
        """
        nfft = self.nfft
        channels = list(self.channels)
        frames = np.zeros((len(channels), len(starts), nfft), dtype=np.float32)
        centres = starts + nfft // 2
        extent = np.searchsorted(self._extent_starts, centres, side="right") - 1
        valid = (extent >= 0) & (centres < self._extent_stops[np.maximum(extent, 0)])
        if not valid.any():
            return frames, valid
        first, last = int(starts.min()), int(starts.max()) + nfft
        together = (
            last - first <= _BLOCK_FACTOR * nfft * len(starts)
            and valid.all()
            and extent.min() == extent.max()
            and first >= self._extent_starts[extent[0]]
            and last <= self._extent_stops[extent[0]]
        )
        if together:
            block = self.sound.read_frames(first, last - first, channels)
            index = (starts - first)[:, None] + np.arange(nfft)[None, :]
            frames[:] = np.moveaxis(block[index], -1, 0)
            return frames, valid
        for i in np.flatnonzero(valid):
            lo = max(int(starts[i]), int(self._extent_starts[extent[i]]))
            hi = min(int(starts[i]) + nfft, int(self._extent_stops[extent[i]]))
            if hi > lo:
                offset = lo - int(starts[i])
                frames[:, i, offset : offset + hi - lo] = self.sound.read_frames(
                    lo, hi - lo, channels
                ).T
        return frames, valid

    # --- looking ---------------------------------------------------------

    def snapshot(self) -> Snapshot:
        """A copy of what is known now of the first channel, or the only one.

        Safe to call while the scan runs, as is :meth:`snapshots`.
        """
        return self._snapshots(range(1))[0]

    def snapshots(self) -> list[Snapshot]:
        """Copies of what is known now, of each of :attr:`channels`."""
        return self._snapshots(range(len(self.channels)))

    def _snapshots(self, which: range) -> list[Snapshot]:
        with self._lock:
            count = self._count.copy()
            visited = self._visited.copy()
            progress = self._windows_done / (self.width * self.nwindows)
            return [
                Snapshot(
                    mean=self._total[i] / np.maximum(count, 1)[:, None],
                    peak=self._peak[i].copy(),
                    low=np.where(count > 0, self._low[i], 0.0),
                    high=np.where(count > 0, self._high[i], 0.0),
                    count=count,
                    visited=visited,
                    progress=progress,
                    done=self.done,
                )
                for i in which
            ]
