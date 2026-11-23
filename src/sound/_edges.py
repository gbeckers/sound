"""Edges — where a sound starts and stops, found in a band of a spectrogram.

An annotator draws a rough box around a sound: a little room before and after
it, the band it is in, the channel it is clearest in. :func:`snap` finds where
in that box the sound starts and stops, and :func:`split` finds each of a run
of sounds in it, such as the elements of a trill. Both look at the same thing
the annotator looks at: the power in the band, column by column of a
spectrogram.

How
---
1. The **level**: the power in the band, in dB, per column of a spectrogram
   (Hann window of ``window`` frames, a column every ``hop`` frames), smoothed
   over ``smooth`` seconds. See :func:`band_level`. The window is short by
   default (128 frames, 2.7 ms at 48 kHz): the band of a box is wide compared
   with the 375 Hz that a column then resolves, and edges matter more here
   than fine frequency.
2. The **floor**: the median level in the first and last ``margin`` of the
   box, where the annotator left room. It can be given instead, for instance
   from a stretch of noise elsewhere in the recording.
3. A sound is where the level is more than ``threshold_db`` above the floor.
   Its start and stop are where the level crosses that, interpolated between
   columns, so that they are finer than a column.
4. Sounds less than ``min_gap`` apart are one; sounds shorter than
   ``min_duration`` after that are none.
5. With ``decay_db``, a sound stops where its level has fallen ``decay_db``
   below its own peak, if that comes before the threshold: it cuts off most
   of a tail of echo. Starts are not moved, since echo does not smear them.

Times are frames and the band is in fractions of the sample rate, as in an
:class:`~sound.Annotation`; only the settings are in seconds and decibels.
Nothing here depends on Qt.

The window makes a sound appear somewhat before it starts and last somewhat
after it stops, by up to about half a window each (1.3 ms for 128 frames at
48 kHz), the more so the louder the sound is above the threshold. That is
much the same for every sound of a recording, and so hardly changes the
intervals between starts, but durations come out up to a window long and
gaps up to a window short. ``min_gap`` is compared with the gap as it is
found, so a longer window merges sounds that a shorter one keeps apart.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from typing import Final

import numpy as np

from ._annotations import Annotation
from ._sound import Sound

_TINY: Final = 1e-30  # power below which the level is taken as nothing


@dataclass(frozen=True)
class SnapSettings:
    """How :func:`snap` and :func:`split` find edges.

    Parameters
    ----------
    threshold_db :
        How far above the floor a sound is, in dB.
    min_gap :
        Sounds less than this many seconds apart are one.
    min_duration :
        Sounds shorter than this many seconds are none.
    smooth :
        Seconds over which the level is smoothed.
    window :
        Length of the spectrogram window, in frames.
    hop :
        Frames from one column of the spectrogram to the next.
    margin :
        The part of the box at each end, as a fraction of it, whose level is
        the floor.
    decay_db :
        Stop a sound where it has fallen this many dB below its peak;
        ``None``: only at the threshold.
    """

    threshold_db: float = 12.0
    min_gap: float = 0.005
    min_duration: float = 0.003
    smooth: float = 0.001
    window: int = 128
    hop: int = 16
    margin: float = 0.1
    decay_db: float | None = None

    def __post_init__(self) -> None:
        if not self.threshold_db > 0:
            raise ValueError(f"`threshold_db` must be > 0; got {self.threshold_db}")
        for name in ("min_gap", "min_duration", "smooth"):
            if not getattr(self, name) >= 0:
                raise ValueError(f"`{name}` must be >= 0; got {getattr(self, name)}")
        if not (self.window >= 4 and 1 <= self.hop <= self.window):
            raise ValueError(
                f"needs a window of 4 frames or more and 1 <= hop <= window; "
                f"got {self.window} and {self.hop}"
            )
        if not 0 < self.margin < 0.5:
            raise ValueError(f"`margin` must be between 0 and 0.5; got {self.margin}")
        if self.decay_db is not None and not self.decay_db > 0:
            raise ValueError(f"`decay_db` must be > 0; got {self.decay_db}")

    def as_text(self) -> str:
        """All settings as ``key=value`` words, for the ``snap`` column.

        Defaults are written too, so that the text still says what was done
        when the defaults change. :meth:`from_text` reads it back.
        """
        words = []
        for f in dataclasses.fields(self):
            value = getattr(self, f.name)
            words.append(f"{f.name}={'none' if value is None else repr(value)}")
        return " ".join(words)

    @classmethod
    def from_text(cls, text: str) -> SnapSettings:
        """Settings from ``key=value`` words, as :meth:`as_text` writes them."""
        kinds = {f.name: f.type for f in dataclasses.fields(cls)}
        given: dict[str, float | int | None] = {}
        for word in text.split():
            name, is_, value = word.partition("=")
            if not is_ or name not in kinds:
                raise ValueError(f"not a setting of a snap: {word!r}")
            try:
                if value == "none":
                    given[name] = None
                elif name in ("window", "hop"):
                    given[name] = int(value)
                else:
                    given[name] = float(value)
            except ValueError:
                raise ValueError(f"not a number: {word!r}") from None
        return cls(**given)  # type: ignore[arg-type]


@dataclass(frozen=True)
class Edges:
    """Where a sound starts and stops: frames ``[start, stop)`` of a recording.

    ``open_start`` and ``open_stop`` say that the sound was already there at
    the start of the box, or still there at its end: the box was too tight,
    and the edge is that of the box and not of the sound.
    """

    start: int
    stop: int
    open_start: bool = False
    open_stop: bool = False


def band_level(
    samples: np.ndarray,
    low: float | None,
    high: float | None,
    *,
    window: int = 256,
    hop: int = 32,
    smooth: int = 1,
) -> np.ndarray:
    """The power in a band per column of a spectrogram, in dB.

    Parameters
    ----------
    samples :
        One channel.
    low, high :
        The band, in fractions of the sample rate; ``None`` for both is all
        of it.
    window, hop :
        Hann window length and frames between columns. Column ``i`` is centred
        on frame ``i * hop + window // 2``.
    smooth :
        Number of columns the power is averaged over before it is turned into
        dB (a centred moving average).

    Returns
    -------
    numpy.ndarray
        One level per column; empty when there are fewer than ``window``
        samples. The level is relative: 0 dB is the power of a full-scale sine
        that fills the band's bins, roughly.
    """
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 1:
        raise ValueError(f"needs one channel; got samples of shape {samples.shape}")
    if len(samples) < window:
        return np.empty(0)
    columns = np.lib.stride_tricks.sliding_window_view(samples, window)[::hop]
    taper = np.hanning(window)
    spectrum = np.fft.rfft(columns * taper, axis=1)
    fractions = np.fft.rfftfreq(window)
    if low is None and high is None:
        inside = np.ones(len(fractions), dtype=bool)
    else:
        low, high = low or 0.0, 0.5 if high is None else high
        inside = (fractions >= low) & (fractions <= high)
        if not inside.any():  # a band narrower than a bin: the nearest bin
            inside[np.argmin(np.abs(fractions - (low + high) / 2))] = True
    power = (np.abs(spectrum[:, inside]) ** 2).sum(axis=1) / (taper.sum() ** 2 / 4)
    if smooth > 1:
        kernel = np.ones(smooth) / smooth
        padded = np.pad(power, (smooth // 2, (smooth - 1) // 2), mode="edge")
        power = np.convolve(padded, kernel, mode="valid")
    return 10 * np.log10(np.maximum(power, _TINY))


def find_sounds(
    level: np.ndarray,
    floor: float,
    settings: SnapSettings,
    samplerate: float,
) -> list[tuple[float, float, bool, bool]]:
    """Sounds in a level, as columns (fractional) where each starts and stops.

    The core of :func:`snap` and :func:`split`, on a level as
    :func:`band_level` gives it. Returns ``(start, stop, open_start,
    open_stop)`` per sound, in fractional column indices; a sound that is
    there in the first or last column is open there.
    """
    if len(level) == 0:
        return []
    threshold = floor + settings.threshold_db
    above = level > threshold
    if not above.any():
        return []
    steps = np.diff(above.astype(np.int8))
    starts: list[int] = (np.flatnonzero(steps == 1) + 1).tolist()
    stops: list[int] = np.flatnonzero(steps == -1).tolist()  # the last column above
    if above[0]:
        starts.insert(0, 0)
    if above[-1]:
        stops.append(len(level) - 1)

    def cross(i: int, j: int, at: float) -> float:
        # Where between columns i and j the level crosses `at`.
        a, b = level[i], level[j]
        return i + (at - a) / (b - a) * (j - i) if b != a else float(i)

    runs: list[tuple[float, float, int, int]] = []
    for first, last in zip(starts, stops, strict=True):
        start = float(first) if first == 0 else cross(first - 1, first, threshold)
        stop = (
            float(last) if last == len(level) - 1 else cross(last, last + 1, threshold)
        )
        runs.append((start, stop, first, last))

    columns_per_second = samplerate / settings.hop
    merged = [runs[0]]
    for run in runs[1:]:
        if (run[0] - merged[-1][1]) / columns_per_second < settings.min_gap:
            merged[-1] = (merged[-1][0], run[1], merged[-1][2], run[3])
        else:
            merged.append(run)

    sounds = []
    for start, stop, first, last in merged:
        open_start, open_stop = first == 0, last == len(level) - 1  # plain bools
        if settings.decay_db is not None and not open_stop:
            top = first + int(np.argmax(level[first : last + 1]))
            at = max(threshold, level[top] - settings.decay_db)
            if at > threshold:
                end = top + int(np.flatnonzero(level[top : last + 1] > at)[-1])
                stop = cross(end, end + 1, at) if end < last else stop
        if (stop - start) / columns_per_second >= settings.min_duration or (
            open_start or open_stop
        ):
            sounds.append((start, stop, open_start, open_stop))
    return sounds


def _box_level(
    sound: Sound, box: Annotation, settings: SnapSettings
) -> tuple[np.ndarray, int]:
    """The level of the box, and the frame on which its column 0 is centred.

    The box is read with half a window more on each side where the recording
    has it, so that the first and last column are centred on its edges.
    """
    if box.channel is None and sound.nchannels != 1:
        raise ValueError(
            f"say which channel: the recording has {sound.nchannels} and the "
            "annotation is of all"
        )
    channel = 0 if box.channel is None else box.channel
    half = settings.window // 2
    first = max(box.start - half, 0)
    last = min(box.stop + half, sound.nframes)
    samples = sound.read_frames(first, last - first, channels=channel)
    level = band_level(
        samples,
        box.low,
        box.high,
        window=settings.window,
        hop=settings.hop,
        smooth=max(1, round(settings.smooth * sound.samplerate / settings.hop)),
    )
    return level, first + half


def _floor(level: np.ndarray, settings: SnapSettings) -> float:
    n = max(1, math.ceil(len(level) * settings.margin))
    return float(np.median(np.concatenate([level[:n], level[-n:]])))


def _edges(
    sound: Sound,
    box: Annotation,
    settings: SnapSettings,
    floor_db: float | None,
) -> list[Edges]:
    level, centre = _box_level(sound, box, settings)
    if len(level) < 3:
        return []
    floor = _floor(level, settings) if floor_db is None else floor_db
    found = []
    for start, stop, open_start, open_stop in find_sounds(
        level, floor, settings, sound.samplerate
    ):
        first = max(box.start, math.floor(centre + start * settings.hop))
        last = min(box.stop, math.ceil(centre + stop * settings.hop))
        if open_start:
            first = box.start
        if open_stop:
            last = box.stop
        if last > first:
            found.append(Edges(first, last, open_start, open_stop))
    return found


def floor_of(
    sound: Sound, noise: Annotation, settings: SnapSettings | None = None
) -> float:
    """The median level of a stretch of noise, to give :func:`snap` as floor.

    Use it when the box cannot have room on both sides, for instance in a fast
    song where the next sound follows closely. ``noise`` gives the stretch,
    band and channel; give the band of the boxes it is to be the floor of.
    """
    settings = settings or SnapSettings()
    level, _ = _box_level(sound, noise, settings)
    if len(level) == 0:
        raise ValueError("the stretch of noise is shorter than a window")
    return float(np.median(level))


def snap(
    sound: Sound,
    box: Annotation,
    settings: SnapSettings | None = None,
    *,
    floor_db: float | None = None,
) -> Edges | None:
    """Where the sound in a rough box starts and stops.

    Parameters
    ----------
    sound :
        The recording.
    box :
        A rough box around the sound: its time with some room on both sides,
        its band, and its channel (which may be ``None`` only for a recording
        of one channel).
    settings :
        How; :class:`SnapSettings` by default.
    floor_db :
        The level of the background, as :func:`floor_of` gives it; by default
        the level in the margins of the box.

    Returns
    -------
    Edges or None
        From the start of the first sound in the box to the stop of the last,
        so that a sound with a short dip in it is not cut: use :func:`split`
        for the sounds one by one. ``None`` if nothing in the box rises above
        the threshold.
    """
    settings = settings or SnapSettings()
    found = _edges(sound, box, settings, floor_db)
    if not found:
        return None
    return Edges(
        found[0].start, found[-1].stop, found[0].open_start, found[-1].open_stop
    )


def split(
    sound: Sound,
    box: Annotation,
    settings: SnapSettings | None = None,
    *,
    floor_db: float | None = None,
) -> list[Edges]:
    """Each of the sounds in a box, such as the elements of a trill.

    As :func:`snap`, but every sound separated from the next by at least
    ``settings.min_gap`` is returned by itself, in order.
    """
    return _edges(sound, box, settings or SnapSettings(), floor_db)


def snapped(
    sound: Sound,
    box: Annotation,
    settings: SnapSettings | None = None,
    *,
    floor_db: float | None = None,
) -> Annotation | None:
    """The annotation ``box`` with the edges that :func:`snap` finds.

    Its ``edges`` is ``"snap"`` and its ``snap`` the settings used; all else
    is as in ``box``. ``None`` if nothing is found.
    """
    settings = settings or SnapSettings()
    edges = snap(sound, box, settings, floor_db=floor_db)
    if edges is None:
        return None
    return dataclasses.replace(
        box, start=edges.start, stop=edges.stop, edges="snap", snap=settings.as_text()
    )


def split_into(
    sound: Sound,
    box: Annotation,
    settings: SnapSettings | None = None,
    *,
    floor_db: float | None = None,
) -> list[Annotation]:
    """Annotations of each of the sounds that :func:`split` finds in ``box``.

    Each is like ``box`` (band, channel, label, flags, level, parent,
    annotator) with its own start and stop, no ``id``, ``edges`` ``"split"``
    and ``snap`` the settings used.
    """
    settings = settings or SnapSettings()
    return [
        dataclasses.replace(
            box,
            start=e.start,
            stop=e.stop,
            id="",
            edges="split",
            snap=settings.as_text(),
        )
        for e in split(sound, box, settings, floor_db=floor_db)
    ]
