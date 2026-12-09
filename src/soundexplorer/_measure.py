"""What can be said of a selected part of a sound: its measurements.

A selection is measured with a :class:`~soundexplorer._scan.Scan` of its own, in
the same way as a picture is made: all of it is read if it is short, and a
sample of it if it is long. Nothing here depends on Qt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from sound import Sound

from ._scan import Scan, Snapshot

# Columns of the scan that measures. With the 32 windows a column can have,
# a selection is read whole up to some two thousand window lengths.
_COLUMNS = 64
# Bins that a sine is spread over by the Hann window.
_NOISE_BANDWIDTH = 1.5


@dataclass(frozen=True)
class Measurement:
    """Measurements of frames between two frequencies.

    Levels are in decibels relative to a sine as large as the recording can
    hold; ``-inf`` stands for silence.
    """

    #: Where the spectrum between the frequencies is highest, in Hz.
    peak_frequency: float
    #: Mean power between the frequencies.
    band_level: float
    #: The largest sample, at any frequency.
    peak_level: float
    #: Share of the frames that the measurements are made from; 1 is all.
    share: float


def measuring_scan(
    sound: Sound,
    start: float,
    stop: float,
    *,
    channel: int = 0,
    channels: Sequence[int] | None = None,
    nfft: int = 1024,
    padding: int = 1,
) -> Scan:
    """The scan to run for :func:`measure` of frames ``[start, stop)``.

    Of ``channel``, or of each of ``channels``: every snapshot of the scan
    is measured by itself.
    """
    return Scan(
        sound,
        start,
        stop,
        _COLUMNS,
        channel=channel,
        channels=channels,
        nfft=nfft,
        padding=padding,
    )


def _decibel(power: float) -> float:
    return 10.0 * math.log10(power) if power > 0 else -math.inf


def measure(scan: Scan, snap: Snapshot, low: float, high: float) -> Measurement | None:
    """Measure what ``scan`` has read, between ``low`` and ``high`` Hz.

    ``None`` if it has read nothing, as in a gap of the recording.
    """
    count = snap.count
    if not count.any():
        return None
    spectrum = (snap.mean * count[:, None]).sum(axis=0) / count.sum()
    bin_hz = scan.sound.samplerate / (scan.nfft * scan.padding)
    first = min(math.ceil(low / bin_hz), scan.nbins - 1)
    last = max(math.floor(high / bin_hz), first)
    band = spectrum[first : last + 1]
    amplitude = float(max(np.abs(snap.low).max(), np.abs(snap.high).max()))
    read = min(1.0, scan.nwindows * scan.nfft / scan.span)
    return Measurement(
        peak_frequency=(first + int(band.argmax())) * bin_hz,
        band_level=_decibel(float(band.sum()) / (_NOISE_BANDWIDTH * scan.padding)),
        peak_level=_decibel(amplitude**2),
        share=1.0 if scan.exact else read,
    )
