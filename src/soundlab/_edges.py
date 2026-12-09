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
5. With ``dip_db``, a sound is split where its level dips ``dip_db`` below
   the lower of the peaks on either side, though it stays above the
   threshold: the elements of a trill whose gaps are filled with echo or
   noise. A gap that ``min_gap`` joined counts as a dip too, as deep as the
   level falls in it, and is split at the threshold as usual. The deepest
   dip is split first, then the parts in the same way, and only where both
   parts are at least ``min_duration`` long. At a dip above the threshold
   the parts meet at its bottom (interpolated between columns): where one
   element ends and the next begins is not known better than that. Starts
   found at dips are found alike, so the intervals between them are as
   exact as the columns allow; the start of the first part is found at the
   threshold, and can differ from them by a fraction of a window.
6. With ``decay_db``, a sound stops where its level has fallen ``decay_db``
   below its own peak, if that comes before the threshold: it cuts off most
   of a tail of echo. Starts are not moved, since echo does not smear them.
   It is applied to each part that ``dip_db`` makes, but not at a dip.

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

from sound import Annotation, Box, Sound

from ._snapsettings import SnapSettings

_TINY: Final = 1e-30  # power below which the level is taken as nothing


@dataclass(frozen=True)
class Edges:
    """Where a sound starts and stops: frames ``[start, stop)`` of a recording.

    ``open_start`` and ``open_stop`` say that the sound was already there at
    the start of the box, or still there at its end: the box was too tight,
    and the edge is that of the box and not of the sound. ``floor_db`` is the
    level of the background it was found against, as :func:`floor_of` gives
    it: given to :func:`snap` again with the same box and settings, it finds
    the same edges.
    """

    start: int
    stop: int
    open_start: bool = False
    open_stop: bool = False
    floor_db: float | None = None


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
    # Runs closer than ``min_gap`` are one sound, of those runs.
    groups = [[runs[0]]]
    for run in runs[1:]:
        if (run[0] - groups[-1][-1][1]) / columns_per_second < settings.min_gap:
            groups[-1].append(run)
        else:
            groups.append([run])

    min_columns = settings.min_duration * columns_per_second
    pieces: list[tuple[float, float, int, int, bool]] = []  # ..., ends at a dip
    for group in groups:
        if settings.dip_db is None:
            pieces.append((group[0][0], group[-1][1], group[0][2], group[-1][3], False))
        else:
            pieces += _split_at_dips(level, group, settings.dip_db, min_columns)

    sounds = []
    for start, stop, first, last, at_dip in pieces:
        open_start, open_stop = first == 0, last == len(level) - 1  # plain bools
        if settings.decay_db is not None and not open_stop and not at_dip:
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


# A stretch of a sound that is above the threshold throughout: where it starts
# and stops (fractional columns), and its first and last column.
_Run = tuple[float, float, int, int]


def _split_at_dips(
    level: np.ndarray, runs: list[_Run], dip_db: float, min_columns: float
) -> list[tuple[float, float, int, int, bool]]:
    """A sound, of ``runs``, split where it dips ``dip_db`` below both sides.

    A dip is a gap between runs, where the level falls below the threshold,
    or a dip within a run, where it does not. Parts split at a gap keep the
    edges where the level crosses the threshold; parts split within a run
    meet at the bottom of the dip. No part is shorter than ``min_columns``,
    and every part has a run in it: none is background alone. Returns
    ``(start, stop, first, last, ends_at_dip)`` per part, in order, where
    ``ends_at_dip`` says that it ends at the bottom of a dip within a run.
    """
    done: list[tuple[float, float, int, int, bool]] = []
    todo: list[tuple[list[_Run], bool]] = [(runs, False)]  # the last done first
    while todo:
        part, at_dip = todo.pop()
        dip = _deepest_dip(level, part, min_columns)
        if dip is None or dip[0] < dip_db:
            done.append((part[0][0], part[-1][1], part[0][2], part[-1][3], at_dip))
            continue
        _, left, right, within = dip
        todo.append((left, within))
        todo.append((right, at_dip))
    return done[::-1]


def _deepest_dip(
    level: np.ndarray, part: list[_Run], min_columns: float
) -> tuple[float, list[_Run], list[_Run], bool] | None:
    """The deepest dip of a sound that leaves both parts long enough.

    Returns its depth, the runs of the parts on each side and whether it is
    within a run; ``None`` if there is no such dip.
    """
    start, stop, first, last = part[0][0], part[-1][1], part[0][2], part[-1][3]
    inner = level[first : last + 1]
    before = np.maximum.accumulate(inner)  # the highest so far
    after = np.maximum.accumulate(inner[::-1])[::-1]  # the highest from here
    depth = np.minimum(before, after) - inner
    best: tuple[float, list[_Run], list[_Run], bool] | None = None
    for i, (a, b, f, la) in enumerate(part):
        if la - f < 2:  # a dip within a run needs a column on each side
            continue
        columns = np.arange(f + 1, la)
        bottoms = _bottoms(level, columns)
        deep = np.where(
            (bottoms - start >= min_columns) & (stop - bottoms >= min_columns),
            depth[columns - first],
            -np.inf,
        )
        k = int(np.argmax(deep))
        if np.isfinite(deep[k]) and (best is None or deep[k] > best[0]):
            bottom, column = float(bottoms[k]), int(columns[k])
            best = (
                float(deep[k]),
                [*part[:i], (a, bottom, f, column)],
                [(bottom, b, column, la), *part[i + 1 :]],
                True,
            )
    for i in range(len(part) - 1):
        stopped, started = part[i], part[i + 1]
        if stopped[1] - start < min_columns or stop - started[0] < min_columns:
            continue
        deep_gap = float(depth[stopped[3] + 1 - first : started[2] - first].max())
        if best is None or deep_gap > best[0]:
            best = (deep_gap, part[: i + 1], part[i + 1 :], False)
    return best


def _bottoms(level: np.ndarray, columns: np.ndarray) -> np.ndarray:
    """Where the bottom of a dip at each of ``columns`` is, between columns.

    The vertex of the parabola through a column and its neighbours, kept
    within half a column of it; the column itself where there is no
    neighbour or no curvature.
    """
    bottoms = columns.astype(np.float64)
    inside = (columns > 0) & (columns < len(level) - 1)
    c = columns[inside]
    a, b, d = level[c - 1], level[c], level[c + 1]
    curve = a - 2 * b + d
    with np.errstate(divide="ignore", invalid="ignore"):
        shift = np.where(curve > 0, 0.5 * (a - d) / curve, 0.0)
    bottoms[inside] += np.clip(shift, -0.5, 0.5)
    return bottoms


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
    found: list[Edges] = []
    met = None  # the column where the last one stopped, and its frame
    for start, stop, open_start, open_stop in find_sounds(
        level, floor, settings, sound.samplerate
    ):
        first = max(box.start, math.floor(centre + start * settings.hop))
        if met is not None and start == met[0]:
            first = met[1]  # parts that meet at a dip meet at one frame
        last = min(box.stop, math.ceil(centre + stop * settings.hop))
        met = (stop, last)
        if open_start:
            first = box.start
        if open_stop:
            last = box.stop
        if last > first:
            found.append(Edges(first, last, open_start, open_stop, floor))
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
        found[0].start,
        found[-1].stop,
        found[0].open_start,
        found[-1].open_stop,
        found[0].floor_db,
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
    floor_from: str = "",
) -> Annotation | None:
    """The annotation ``box`` with the edges that :func:`snap` finds.

    Its ``edges`` is ``"snap"``, its ``snap`` the settings used (by name, as
    :meth:`SnapSettings.as_dict` gives them), its
    ``floor_db`` the level of the background, its ``floor_from`` where that
    was taken from (``"margins"`` when no ``floor_db`` is given, else
    ``floor_from``, such as the ``id`` of the noise it was measured in), and
    its ``rough`` the box looked in: what :func:`find_again` needs. All else
    is as in ``box``. ``None`` if nothing is found.
    """
    settings = settings or SnapSettings()
    edges = snap(sound, box, settings, floor_db=floor_db)
    if edges is None:
        return None
    return dataclasses.replace(
        box,
        start=edges.start,
        stop=edges.stop,
        edges="snap",
        snap=settings.as_dict(),
        floor_db=edges.floor_db,
        floor_from="margins" if floor_db is None else floor_from,
        rough=Box(box.start, box.stop, box.low, box.high),
    )


def split_into(
    sound: Sound,
    box: Annotation,
    settings: SnapSettings | None = None,
    *,
    floor_db: float | None = None,
    floor_from: str = "",
) -> list[Annotation]:
    """Annotations of each of the sounds that :func:`split` finds in ``box``.

    Each is like ``box`` (band, channel, label, flags, level, parent,
    annotator) with its own start and stop, no ``id``, ``edges`` ``"split"``,
    ``snap`` the settings used, and ``floor_db``, ``floor_from`` and
    ``rough`` as :func:`snapped` gives them.
    """
    settings = settings or SnapSettings()
    return [
        dataclasses.replace(
            box,
            start=e.start,
            stop=e.stop,
            id="",
            edges="split",
            snap=settings.as_dict(),
            floor_db=e.floor_db,
            floor_from="margins" if floor_db is None else floor_from,
            rough=Box(box.start, box.stop, box.low, box.high),
        )
        for e in split(sound, box, settings, floor_db=floor_db)
    ]


def overlapping(found: list[Edges], start: int, stop: int) -> Edges | None:
    """From the first to the last of ``found`` that overlap ``[start, stop)``.

    ``None`` if none does. For the sounds of a box, as :func:`split` finds
    them, that belong to an annotation, and not those beside it.
    """
    over = [e for e in found if e.start < stop and e.stop > start]
    if not over:
        return None
    return Edges(
        over[0].start,
        over[-1].stop,
        over[0].open_start,
        over[-1].open_stop,
        over[0].floor_db,
    )


def find_again(sound: Sound, annotation: Annotation) -> Edges | None:
    """The edges of ``annotation`` found again, as they were found.

    From what it keeps: the rough box it was found in, the settings and the
    level of the background, so that nothing else in the recording, such as
    noise marked since, changes them. Of the sounds found in the rough box,
    those that overlap the annotation are taken; for an annotation snapped
    in a box as drawn, that is what :func:`snap` finds, and for one of the
    parts of a split, that part.

    Returns ``None`` if nothing is found there. For an annotation that keeps
    them, the edges are where it is, unless the recording has changed.

    Raises
    ------
    ValueError
        Its edges were not found in the sound, it does not keep the rough
        box or the settings (it was made before they were kept), or what it
        keeps as settings are not settings of a snap.
    """
    if annotation.edges not in ("snap", "split"):
        raise ValueError(
            f"its edges were not found in the sound (edges {annotation.edges!r})"
        )
    if annotation.rough is None or annotation.snap is None:
        raise ValueError(
            "it does not keep the rough box and settings it was found with"
        )
    rough = annotation.rough
    box = Annotation(rough.start, rough.stop, rough.low, rough.high, annotation.channel)
    settings = SnapSettings.from_dict(annotation.snap)
    found = split(sound, box, settings, floor_db=annotation.floor_db)
    return overlapping(found, annotation.start, annotation.stop)
