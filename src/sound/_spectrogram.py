"""Fixed-grid short-time Fourier transforms of a borrowed Sound."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping, Set
from dataclasses import dataclass
from numbers import Real

import numpy as np

from ._channels import ChannelSelector, normalize_channels
from ._indices import as_index
from ._samples import convert_samples
from ._sound import Extent, Sound


@dataclass(frozen=True)
class SpectrogramGrid:
    """Resolved sampling rate in Hz and window, hop and FFT lengths in frames."""

    samplerate: float
    window_frames: int
    hop_frames: int
    fft_frames: int
    window: str
    remove_mean: bool

    def _index(self, frame: int) -> int:
        """First centre at or after an integer audio frame.

        The centres are m * hop + (window_frames % 2) / 2. At integer
        boundaries both parities give the same ceiling division.
        """
        return -(-frame // self.hop_frames)


@dataclass(frozen=True, eq=False)
class SpectrogramBlock:
    """Spectra in time, frequency and channel order.

    An integer channel selector drops the last axis. Channel indices and
    units are always tuples, with None for dimensionless amplitudes.
    Starts and centres are in recording frames, frequencies in Hz.
    Invalid rows have centres in gaps and contain NaNs. Partial rows use
    zero extension at the boundary of the centre's contiguous extent.

    Coefficients are unscaled complex128 DFT values, with phase relative
    to the nominal window start. All arrays outlive the source Sound.
    """

    grid: SpectrogramGrid
    channels: tuple[int, ...]
    calibrated: bool
    units: tuple[str | None, ...]
    starts: np.ndarray
    centres: np.ndarray
    frequencies: np.ndarray
    valid: np.ndarray
    partial: np.ndarray
    coefficients: np.ndarray
    #: Optional float64 amplitudes before mean removal and tapering.
    #: Missing positions (including boundary extension) are NaN.
    samples: np.ndarray | None = None

    @property
    def timeaxis(self) -> int:
        """Index of the time axis in coefficients and power."""
        return 0

    @property
    def frequencyaxis(self) -> int:
        """Index of the frequency axis in coefficients and power."""
        return 1

    @property
    def channelaxis(self) -> int | None:
        """Channel axis in coefficients and power, or None for an integer selector."""
        return 2 if self.coefficients.ndim == 3 else None

    @property
    def power(self) -> np.ndarray:
        """Squared one-sided peak amplitudes, computed in float64 on demand.

        The periodic Hann sums to half the window length. Only bins with
        distinct negative-frequency partners have their amplitudes doubled.
        """
        amplitude = np.abs(self.coefficients)
        amplitude *= 4.0 / self.grid.window_frames
        amplitude[:, 0] *= 0.5
        if self.grid.fft_frames % 2 == 0:
            amplitude[:, -1] *= 0.5
        return np.square(amplitude, out=amplitude)


def _positive(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a real number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return number


class Spectrogram:
    """Read fixed-grid spectra from an open Sound without taking ownership.

    Specify either window_ms (default 10) or window_frames, and either
    hop_fraction (default 0.25) or hop_frames. Durations use the effective
    sample rate and round to whole frames, ties to even. The hop fraction
    applies to the rounded window length. The window must contain at least
    four frames, and the hop must be between one frame and one window.

    The taper is periodic Hann. Padding is an integer FFT length multiplier.
    With remove_mean=True, subtract the mean of the available samples in
    each window before boundary extension and tapering. The resolved
    :class:`SpectrogramGrid` is available as ``grid``.
    """

    def __init__(
        self,
        sound: Sound,
        *,
        window_ms: float | None = None,
        window_frames: int | None = None,
        hop_fraction: float | None = None,
        hop_frames: int | None = None,
        window: str = "hann",
        padding: int = 1,
        remove_mean: bool = False,
    ) -> None:
        if window_frames is None:
            duration = _positive(10.0 if window_ms is None else window_ms, "window_ms")
            window_frames = round(duration * sound.samplerate / 1000)
        elif window_ms is not None:
            raise ValueError("specify either window_ms or window_frames")
        length = as_index(window_frames, "window_frames")
        if length < 4:
            raise ValueError("window must contain at least four frames")
        if hop_frames is None:
            fraction = _positive(
                0.25 if hop_fraction is None else hop_fraction, "hop_fraction"
            )
            if fraction > 1:
                raise ValueError("hop_fraction must be at most 1")
            hop_frames = round(fraction * length)
        elif hop_fraction is not None:
            raise ValueError("specify either hop_fraction or hop_frames")
        hop = as_index(hop_frames, "hop_frames")
        if not 1 <= hop <= length:
            raise ValueError("hop must be between one frame and one window")
        padding = as_index(padding, "padding")
        if padding < 1:
            raise ValueError("padding must be positive")
        if window != "hann":
            raise ValueError("only the periodic 'hann' window is supported")
        if not isinstance(remove_mean, (bool, np.bool_)):
            raise TypeError("remove_mean must be a boolean")
        self._sound = sound
        self._grid = SpectrogramGrid(
            sound.samplerate, length, hop, length * padding, window, bool(remove_mean)
        )
        self._taper = np.hanning(length + 1)[:-1]

    @property
    def grid(self) -> SpectrogramGrid:
        """Resolved settings, shared by every block."""
        return self._grid

    def read_frames(
        self,
        start: int = 0,
        count: int | None = None,
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
    ) -> SpectrogramBlock:
        """Return spectra centred in the requested range of audio frames.

        Start is inclusive. Count defaults to the remainder of the Sound.
        Windows can use samples beyond the request. Channel selection and
        calibration follow :meth:`Sound.read_frames`. Native PCM is converted
        to floating amplitude before transformation. Nonfinite samples in
        the requested windows raise ValueError.
        """
        start = as_index(start, "start")
        stop = (
            self._sound.nframes if count is None else start + as_index(count, "count")
        )
        rows = self._rows(start, stop)
        selected = normalize_channels(channels, self._sound.nchannels)
        scales = self._sound._calibration_scales(selected, calibrated)
        return self._block(rows, selected, scales)

    def read_rows(
        self,
        rows: Iterable[int],
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
        return_samples: bool = False,
    ) -> SpectrogramBlock:
        """Read selected zero-based grid rows in the supplied order.

        Row m has centre ``m * hop_frames`` plus half a frame for odd windows.
        Each centre must be within the Sound. Repeated rows are retained.
        Channel selection, calibration and gap handling follow :meth:`read_frames`.

        With ``return_samples=True``, ``block.samples`` holds float64 amplitudes
        in (row, window frame, channel) order. An integer channel selector
        drops the last axis. Samples precede mean removal and tapering.
        Positions outside the centre's extent and rows in gaps contain NaN.

        Memory scales with the requested rows, independent of their spacing.
        For consecutive rows prefer :meth:`read_frames` or :meth:`iter_blocks`.
        """
        if not isinstance(return_samples, (bool, np.bool_)):
            raise TypeError("return_samples must be a boolean")
        if isinstance(rows, (str, bytes, bytearray, Mapping, Set)):
            raise TypeError("rows must be an ordered iterable of integers")
        if isinstance(rows, np.ndarray) and rows.ndim != 1:
            raise TypeError("rows must be one-dimensional")
        limit = self.grid._index(self._sound.nframes)
        positions = []
        for value in rows:
            row = as_index(value, "row")
            if not 0 <= row < limit:
                raise ValueError(f"row {row} out of range [0, {limit})")
            positions.append(row)
        selected = normalize_channels(channels, self._sound.nchannels)
        scales = self._sound._calibration_scales(selected, calibrated)
        return self._block(
            np.asarray(positions, dtype=np.int64),
            selected,
            scales,
            return_samples=bool(return_samples),
        )

    def iter_blocks(
        self,
        blocksize: int,
        start: int = 0,
        stop: int | None = None,
        channels: ChannelSelector = None,
        *,
        calibrated: bool = False,
    ) -> Iterator[SpectrogramBlock]:
        """Yield blocks of at most blocksize spectra in recording order.

        Start and stop are audio frame boundaries, with stop exclusive.
        Selection and calibration follow :meth:`read_frames`. Validation
        occurs when iteration begins, even for an empty interval.
        """
        blocksize = as_index(blocksize, "blocksize")
        if blocksize < 1:
            raise ValueError("blocksize must be positive")
        rows = self._rows(
            as_index(start, "start"),
            self._sound.nframes if stop is None else as_index(stop, "stop"),
        )
        selected = normalize_channels(channels, self._sound.nchannels)
        scales = self._sound._calibration_scales(selected, calibrated)
        for pos in range(0, len(rows), blocksize):
            yield self._block(rows[pos : pos + blocksize], selected, scales)

    def _rows(self, start: int, stop: int) -> range:
        if not 0 <= start <= stop <= self._sound.nframes:
            raise ValueError(
                f"invalid audio frame range [{start}, {stop}) for {self._sound.nframes} frames"
            )
        return range(self.grid._index(start), self.grid._index(stop))

    def _block(
        self,
        rows: range | np.ndarray,
        selected: int | list[int] | None,
        scales: np.ndarray | None,
        *,
        return_samples: bool = False,
    ) -> SpectrogramBlock:
        sound, grid = self._sound, self.grid
        length, hop = grid.window_frames, grid.hop_frames
        channels = [selected] if isinstance(selected, int) else selected
        indices = tuple(range(sound.nchannels) if channels is None else channels)
        units = tuple(
            sound.channels[i].unit if scales is not None else None for i in indices
        )
        anchors = (
            np.arange(rows.start, rows.stop, dtype=np.int64)
            if isinstance(rows, range)
            else rows
        ) * hop
        starts = anchors - length // 2
        centres = anchors.astype(np.float64) + (length % 2) * 0.5
        frequencies = np.fft.rfftfreq(grid.fft_frames, 1 / grid.samplerate)
        shape = (len(rows), len(frequencies), len(indices))
        if isinstance(rows, range):
            valid, partial, coefficients = self._contiguous(
                rows, starts, channels, scales, shape
            )
            samples = None
        else:
            valid, partial, coefficients, samples = self._sparse(
                starts, channels, scales, shape, return_samples
            )
        if isinstance(selected, int):
            coefficients = coefficients[..., 0]
            if samples is not None:
                samples = samples[..., 0]
        return SpectrogramBlock(
            grid,
            indices,
            scales is not None,
            units,
            starts,
            centres,
            frequencies,
            valid,
            partial,
            coefficients,
            samples,
        )

    def _contiguous(
        self,
        rows: range,
        starts: np.ndarray,
        channels: list[int] | None,
        scales: np.ndarray | None,
        shape: tuple[int, int, int],
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        valid = np.zeros(len(rows), dtype=bool)
        partial = np.zeros_like(valid)
        coefficients = np.full(shape, complex(np.nan, np.nan))
        grid = self.grid
        length, hop = grid.window_frames, grid.hop_frames
        # Group windows by the extent containing their centres. Traversing
        # only these extents also skips long gaps without reading any fill.
        coverage = self._sound.coverage
        i = bisect_right(coverage, rows.start * hop, key=lambda e: e.stop)
        while i < len(coverage):
            extent = coverage[i]
            first = max(rows.start, grid._index(extent.start))
            if first >= rows.stop:
                break
            end = min(rows.stop, grid._index(extent.stop))
            if first < end:
                section = slice(first - rows.start, end - rows.start)
                positions = starts[section]
                valid[section] = True
                partial[section] = (positions < extent.start) | (
                    positions > extent.stop - length
                )
                if coefficients.shape[2]:
                    coefficients[section] = self._transform(
                        positions, extent, channels, scales
                    )
            i += 1
        return valid, partial, coefficients

    def _sparse(
        self,
        starts: np.ndarray,
        channels: list[int] | None,
        scales: np.ndarray | None,
        shape: tuple[int, int, int],
        return_samples: bool,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]:
        """Gather isolated windows once and transform the batch along its last axis."""
        length = self.grid.window_frames
        coverage = self._sound.coverage
        windows = np.zeros((len(starts), shape[2], length))
        left = np.zeros(len(starts), dtype=np.int64)
        right = np.zeros_like(left)
        seen: dict[int, int] = {}
        for i, position in enumerate(starts):
            start = int(position)
            if start in seen:
                j = seen[start]
                windows[i] = windows[j]
                left[i], right[i] = left[j], right[j]
                continue
            seen[start] = i
            anchor = start + length // 2
            k = bisect_right(coverage, anchor, key=lambda e: e.stop)
            if k == len(coverage) or anchor < coverage[k].start:
                continue
            lo, hi = (
                max(start, coverage[k].start),
                min(start + length, coverage[k].stop),
            )
            left[i], right[i] = lo - start, hi - start
            if windows.shape[1]:
                windows[i, :, lo - start : hi - start] = self._read_samples(
                    lo, hi, channels, scales, start
                ).T

        valid = right > left
        partial = valid & (right - left < length)
        if valid.size and valid.all() and shape[2]:
            coefficients = self._fft(windows, left, right)
        else:
            coefficients = np.full(shape, complex(np.nan, np.nan))
            if valid.any() and shape[2]:
                coefficients[valid] = self._fft(
                    windows[valid], left[valid], right[valid]
                )
        samples = None
        if return_samples:
            # The FFT uses zero extension. Keep it distinguishable from silence
            # when returning actual amplitudes for extrema or other statistics.
            for index in np.flatnonzero(~valid | partial):
                windows[index, :, : left[index]] = np.nan
                windows[index, :, right[index] :] = np.nan
            samples = windows.swapaxes(1, 2)
        return valid, partial, coefficients, samples

    def _transform(
        self,
        starts: np.ndarray,
        extent: Extent,
        channels: list[int] | None,
        scales: np.ndarray | None,
    ) -> np.ndarray:
        """One contiguous read covers every window in this extent and block."""
        grid = self.grid
        length, hop = grid.window_frames, grid.hop_frames
        first, end = int(starts[0]), int(starts[-1]) + length
        lo, hi = max(first, extent.start), min(end, extent.stop)
        samples = self._read_samples(lo, hi, channels, scales, first)
        if lo != first or hi != end:
            samples = np.pad(samples, ((lo - first, end - hi), (0, 0)))
        windows = np.lib.stride_tricks.sliding_window_view(samples, length, axis=0)[
            ::hop
        ]
        return self._fft(windows, lo - starts, hi - starts)

    def _read_samples(
        self,
        lo: int,
        hi: int,
        channels: list[int] | None,
        scales: np.ndarray | None,
        first: int,
    ) -> np.ndarray:
        """Read defined audio in transform units, preserving error coordinates."""
        length, hop = self.grid.window_frames, self.grid.hop_frames
        data = self._sound._read_selected(lo, hi - lo, channels, scales)
        samples = convert_samples(data, self._sound.sample_format, np.dtype("float64"))
        finite = np.isfinite(samples)
        if not finite.all():
            row, col = divmod(int(finite.argmin()), samples.shape[1])
            frame = lo + row
            channel = col if channels is None else channels[col]
            affected = first + max(0, (frame - first - length) // hop + 1) * hop
            raise ValueError(
                f"nonfinite sample at frame {frame}, channel {channel}, window starting at {affected}"
            )

        return samples

    def _fft(
        self, windows: np.ndarray, left: np.ndarray, right: np.ndarray
    ) -> np.ndarray:
        """Transform zero-extended windows with defined offsets [left, right)."""
        grid = self.grid
        if grid.remove_mean:
            # Zeros contribute nothing to sums. Exclude them from the divisor
            # and from subtraction only where they represent boundary padding.
            offsets = np.arange(grid.window_frames)
            inside = (offsets >= left[:, None]) & (offsets < right[:, None])
            means = windows.sum(axis=-1) / inside.sum(axis=1)[:, None]
            windows = np.where(inside[:, None, :], windows - means[..., None], 0)
        transformed = np.fft.rfft(windows * self._taper, n=grid.fft_frames, axis=-1)
        return np.swapaxes(transformed, 1, 2)
