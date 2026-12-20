"""Audio backed by an independently owned NumPy array."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from ._datetimes import DateTimeLike
from ._samples import SampleFormat
from ._sound import Channel, Extent, Sound


class ArraySound(Sound):
    """A sound made from an independent copy of a NumPy array.

    Parameters
    ----------
    samples :
        Unmasked array of shape ``(frames,)`` for mono or ``(frames, channels)``.
        Zero frames are allowed. Reads follow :meth:`Sound.read_frames`,
        including the channel axis for mono unless a single channel is selected.
        Neither the input nor a returned read shares storage with the sound.
    samplerate :
        Frames per second.
    sample_format :
        By default, float32 and float64 hold amplitudes and int8, uint8,
        int16 and int32 hold full-width PCM codes. Use native byte order.
        For right-aligned PCM24 in int32, pass ``SampleFormat("pcm", 24)``.
        All codes must fit the declared format. No scaling or clipping occurs.
    channels, start_datetime, metadata, coverage, fill :
        As for :class:`Sound`. Coverage determines which samples are known.
        Values stored in gaps are never returned by reads.
    """

    def __init__(
        self,
        samples: np.ndarray,
        *,
        samplerate: float,
        sample_format: SampleFormat | None = None,
        channels: Sequence[Channel | str] | None = None,
        start_datetime: DateTimeLike | None = None,
        metadata: Mapping[str, Any] | None = None,
        coverage: Sequence[Extent] | None = None,
        fill: float | None = None,
    ) -> None:
        if not isinstance(samples, np.ndarray) or np.ma.isMaskedArray(samples):
            raise TypeError("samples must be an unmasked NumPy array")
        samples = np.asarray(samples)
        if samples.ndim == 1:
            samples = samples[:, None]
        elif samples.ndim != 2:
            raise ValueError("samples must have shape (frames,) or (frames, channels)")
        super().__init__(
            samplerate=samplerate,
            nframes=samples.shape[0],
            nchannels=samples.shape[1],
            dtype=samples.dtype,
            sample_format=sample_format,
            channels=channels,
            start_datetime=start_datetime,
            metadata=metadata,
            coverage=coverage,
            fill=fill,
        )
        self._store(samples.copy())

    @classmethod
    def _from_sound(cls, source: Sound) -> ArraySound:
        """Fill one private array in bounded blocks, even when gaps have no fill."""
        result = cls.__new__(cls)
        Sound.__init__(
            result,
            samplerate=source.samplerate,
            nframes=source.nframes,
            nchannels=source.nchannels,
            dtype=source.dtype,
            sample_format=source.sample_format,
            coverage=source.coverage,
            fill=source.fill,
            start_datetime=source.start_datetime,
            channels=source.channels,
            metadata=source.metadata,
        )
        samples = np.zeros((source.nframes, source.nchannels), dtype=source.dtype)
        # Keep each temporary read to roughly 1 MiB or one frame, whichever is larger.
        blocksize = max(1, (1 << 20) // (source.dtype.itemsize * source.nchannels))
        for extent in source.coverage:
            for start in range(extent.start, extent.stop, blocksize):
                stop = min(start + blocksize, extent.stop)
                samples[start:stop] = source._read(start, stop, None)
        result._store(samples)
        return result

    def _store(self, samples: np.ndarray) -> None:
        """Take ownership of an already private array."""
        self._samples = samples
        self._samples.flags.writeable = False
        # Only PCM24 has a container wider than its declared code range.
        if (
            self.sample_format.bits == 24
            and self._samples.size
            and (self._samples.min() < -(2**23) or self._samples.max() >= 2**23)
        ):
            raise ValueError("PCM24 codes must be in [-8388608, 8388607]")

    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        block = self._samples[start:stop]
        if channels is None:
            return block.copy()
        return np.take(block, channels, axis=1)
