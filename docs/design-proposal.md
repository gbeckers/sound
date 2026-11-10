# Proposal: sidecar schema and `Sound` base class

Status: accepted and implemented. Where the code differs from this text, the
code is right:

- `Sound.__init__` takes `channels` (names or `Channel(name, scale, unit)`
  objects) instead of `channel_names`, plus `metadata`.
- `ChannelStackSound` takes its start time from its first child and does not
  compare the children's timestamps.
- `scan(directory)` is not written yet.

## 1. Core model

A `Sound` is a rectangular, lazily read array of `nframes × nchannels` samples
with one sample rate and, optionally, a wall-clock anchor for frame 0.

- **Frames are the canonical unit.** All positions inside the library are
  integer frame indices. Seconds and datetimes are converted at the API edge.
- **`samplerate` is a `float`.** The value in a file header is the *nominal*
  rate; a sidecar may replace it with the measured one.
- **`start_datetime` is a tz-aware stdlib `datetime` or `None`.** It anchors
  frame 0. Its microsecond resolution limits only how precisely the anchor is
  known, since no internal arithmetic goes through datetimes. (I earlier
  floated `datetime64[ns]`; it has no time zone support, which matters more
  here than sub-microsecond anchors.)
- **A recording is a list of segments on one timeline.** Each segment is one or
  more files that are simultaneous (their channels are stacked). A segment
  either abuts the previous one or has its own start time, in which case there
  may be a gap before it. This one structure replaces the five `kind` values:

| Old `kind` | As segments |
|---|---|
| `single_file` | one segment, one file |
| `time_split` | N segments, one file each, abutting |
| `channel_split` | one segment, N files |
| `time_and_channel_split` | M segments, N files each, abutting |
| `intermittent` | N segments, each with a start time |
| (not expressible before) | intermittent *and* channel-split, or a split recording with one known gap |

## 2. Sidecar schema (v1)

File name: `<stem>.sound.yaml`, next to the audio. Paths are relative to the
sidecar's directory. Opening `x.wav` directly applies `x.sound.yaml` if it
exists and describes `x.wav` alone; a recording of several files is opened
through its sidecar.

```yaml
sound: 1                      # schema version, required

# --- layout ---------------------------------------------------------
segments:                     # required, at least one, in time order
  - [day1_001_A.wav, day1_001_B.wav]    # two files, channels stacked A then B
  - [day1_002_A.wav, day1_002_B.wav]    # no start: abuts the previous segment
  - files: [day2_001_A.wav, day2_001_B.wav]
    start: "2025-05-04T04:10:00+02:00"  # explicit start: a gap may precede it

timing: contiguous            # contiguous (default) | embedded
fill: 0                       # value for gap frames; omit to make gap reads raise

# --- overrides (each one replaces what the files say) ----------------
samplerate: 47998.7           # Hz, float allowed
start: "2025-05-03T04:12:10.250+02:00"  # time of frame 0
timezone: Europe/Amsterdam    # applied to naive timestamps, embedded or sidecar
channels:                     # one entry per channel of the whole Sound
  - name: left
    scale: 0.0012             # full-scale-normalized sample × scale = value in unit
    unit: Pa
  - name: right

# --- descriptive metadata --------------------------------------------
metadata:                     # known keys only; override embedded values
  recordist: Gabriël Beckers
  description: Dawn chorus, reed bed
  location: {description: Oostvaardersplassen, latitude: 52.45, longitude: 5.36, elevation: -4}
  recorder: Sound Devices MixPre-6 II
  microphones: [Sennheiser MKH 8020, Sennheiser MKH 8020]
  technique: AB 40 cm
  notes: Wind picked up after 06:00.
  copyright: CC BY 4.0
usermetadata:                 # free-form, never validated
  experiment: playback-07
```

### Rules

**Segments.** An entry is a string (one file), a list of strings (channel
files), or a mapping with `files` and optional `start`. Within a segment all
files must have the same number of frames. All segments must have the same
total channel count.

**Where a segment sits on the timeline**, first match wins:

1. its own `start` in the sidecar;
2. with `timing: embedded`, the timestamp embedded in its first file;
3. otherwise it abuts the previous segment.

`timing: embedded` is for triggered recorders: thousands of event files are
placed by their own timestamps without listing a start for each. For BWF files
the position uses `bext` date plus `timereference` (samples since midnight),
which is sample-accurate, and falls back to the one-second `bext` time only if
`timereference` is zero.

Segments may not overlap after rounding to frames. That is an error to fix
with an explicit `start`, not something to guess at.

**Overrides.** `samplerate`, `start`, `timezone`, `channels` and every key
under `metadata` replace the embedded value. Nothing is a cross-check. Top-level
`start` is the start of the first segment; giving both is an error. Each
resolved value records where it came from (`"sidecar"`, `"bext"`, `"olym"`,
…), continuing the `sources` idea in the existing `AudioMetadata`.

**Sample rate and segment positions.** Offsets are computed once at open, as
`round((segment_start − start) × samplerate)` using the *effective* rate.

**Strictness.** Unknown keys at the top level or under `metadata` raise, so a
typo such as `samplerates` cannot be silently ignored.

**YAML loading.** Timestamps are read as strings and parsed with
`datetime.fromisoformat`. The loader is a `SafeLoader` with the implicit
timestamp and sexagesimal-integer resolvers removed; otherwise PyYAML turns an
unquoted `04:12:10` into the integer 15130. Quoting is then optional.

**No globs.** File lists are explicit so that a sidecar is a reproducible
description. A helper `scan(directory)` generates the sidecar for common
recorder naming schemes; the user then edits it.

### Open question

Calibration (`scale`, `unit`) is in the schema, but I have left it out of the
read path below: reads return raw samples, and the scale is available per
channel. Whether `read_frames` should grow a `calibrated=True` option is worth
deciding once there is a real use for it.

## 3. `Sound` base class

`Sound` becomes an abstract base class instead of a `Protocol`. A subclass
passes the invariants to `__init__` and implements one method, `_read`.
Everything else is written once here, which removes the three copies of
`read_strided_frames`, `read_at`, `duration` and `end_datetime`, and makes
bounds behaviour identical everywhere: out-of-range reads raise, nothing is
silently clamped.

```python
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from sound.audiofile._channels import ChannelSelector, normalize_channels


@dataclass(frozen=True)
class Extent:
    """A half-open range of frames, ``[start, stop)``, that holds real samples."""

    start: int
    stop: int


class Sound(ABC):
    """Random-access audio with one sample rate and an optional time anchor."""

    def __init__(
        self,
        *,
        samplerate: float,
        nframes: int,
        nchannels: int,
        dtype: np.dtype | str,
        start_datetime: datetime | None = None,
        channel_names: Sequence[str] | None = None,
    ) -> None:
        samplerate = float(samplerate)
        if not math.isfinite(samplerate) or samplerate <= 0:
            raise ValueError(f"samplerate must be positive and finite; got {samplerate}")
        if nframes < 0 or nchannels < 1:
            raise ValueError(f"invalid shape: {nframes} frames, {nchannels} channels")
        if start_datetime is not None and start_datetime.tzinfo is None:
            raise ValueError("start_datetime must be tz-aware")
        if channel_names is None:
            channel_names = [f"ch{i}" for i in range(nchannels)]
        if len(channel_names) != nchannels:
            raise ValueError(
                f"{len(channel_names)} channel names for {nchannels} channels"
            )
        self._samplerate = samplerate
        self._nframes = int(nframes)
        self._nchannels = int(nchannels)
        self._dtype = np.dtype(dtype)
        self._start_datetime = start_datetime
        self._channel_names = tuple(channel_names)

    # --- the one method a subclass must write ---------------------------

    @abstractmethod
    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        """Return frames ``[start, stop)`` as an owned ``(stop - start, n)`` array.

        Arguments are already validated: ``0 <= start < stop <= nframes`` and
        ``channels`` is ``None`` (all, in order) or a non-empty list of valid
        indices. The result has dtype ``self.dtype``.
        """

    # --- shape and format -----------------------------------------------

    @property
    def samplerate(self) -> float:
        return self._samplerate

    @property
    def nframes(self) -> int:
        return self._nframes

    @property
    def nchannels(self) -> int:
        return self._nchannels

    @property
    def dtype(self) -> np.dtype:
        return self._dtype

    @property
    def channel_names(self) -> tuple[str, ...]:
        return self._channel_names

    @property
    def duration(self) -> float:
        """Length in seconds, gaps included."""
        return self._nframes / self._samplerate

    @property
    def coverage(self) -> tuple[Extent, ...]:
        """Frame ranges that hold recorded samples, in order.

        One extent spanning everything unless the Sound has gaps.
        """
        return (Extent(0, self._nframes),)

    # --- time -----------------------------------------------------------

    @property
    def start_datetime(self) -> datetime | None:
        return self._start_datetime

    @property
    def end_datetime(self) -> datetime | None:
        if self._start_datetime is None:
            return None
        return self.datetime_at(self._nframes)

    def frame_at(self, when: datetime) -> int:
        """Index of the frame nearest to ``when``; may lie outside the Sound."""
        if when.tzinfo is None:
            raise ValueError("`when` must be tz-aware")
        seconds = (when - self._anchor()) / timedelta(seconds=1)
        return round(seconds * self._samplerate)

    def datetime_at(self, frame: int) -> datetime:
        """Wall-clock time of ``frame``, to microsecond resolution."""
        return self._anchor() + timedelta(seconds=frame / self._samplerate)

    def _anchor(self) -> datetime:
        if self._start_datetime is None:
            raise ValueError("this Sound has no start_datetime")
        return self._start_datetime

    # --- reading --------------------------------------------------------

    def read_frames(
        self,
        start: int = 0,
        count: int | None = None,
        channels: ChannelSelector = None,
    ) -> np.ndarray:
        """Read ``count`` frames from ``start`` (default: to the end).

        Shape is ``(count, nchannels)``; a list of channels gives
        ``(count, len(channels))`` and a single ``int`` drops the channel axis.
        Raises ``ValueError`` if the range is not inside ``[0, nframes]``.
        """
        if count is None:
            count = self._nframes - start
        if start < 0 or count < 0 or start + count > self._nframes:
            raise ValueError(
                f"frames [{start}, {start + count}) outside [0, {self._nframes})"
            )
        ch = normalize_channels(channels, self._nchannels)
        selected = [ch] if isinstance(ch, int) else ch
        if count == 0:
            width = self._nchannels if selected is None else len(selected)
            out = np.empty((0, width), dtype=self._dtype)
        else:
            out = self._read(start, start + count, selected)
        return out[:, 0] if isinstance(ch, int) else out

    def read_at(
        self,
        when: datetime,
        duration: float | timedelta,
        channels: ChannelSelector = None,
    ) -> np.ndarray:
        """Read ``duration`` (seconds or timedelta) starting at ``when``."""
        if isinstance(duration, timedelta):
            duration = duration / timedelta(seconds=1)
        if duration < 0:
            raise ValueError(f"duration must be non-negative; got {duration}")
        return self.read_frames(
            self.frame_at(when), round(duration * self._samplerate), channels
        )

    def read_strided_frames(
        self,
        start: int,
        window_size: int,
        hop_size: int,
        n_windows: int | None = None,
        channels: ChannelSelector = None,
    ) -> np.ndarray:
        """Read windows of ``window_size`` frames, ``hop_size`` apart.

        Shape is ``(n_windows, window_size[, n])``. ``n_windows=None`` means as
        many as fit. Overlapping windows come back as a read-only view on one
        contiguous read; copy it before writing.
        """
        if window_size < 1 or hop_size < 1:
            raise ValueError("window_size and hop_size must be >= 1")
        if n_windows is None:
            n_windows = max(0, (self._nframes - start - window_size) // hop_size + 1)
        if n_windows < 0:
            raise ValueError(f"n_windows must be non-negative; got {n_windows}")
        if n_windows == 0:
            empty = self.read_frames(min(max(start, 0), self._nframes), 0, channels)
            return np.empty((0, window_size, *empty.shape[1:]), dtype=self._dtype)
        if hop_size < window_size:
            span = (n_windows - 1) * hop_size + window_size
            block = self.read_frames(start, span, channels)
            windows = np.lib.stride_tricks.sliding_window_view(
                block, window_size, axis=0
            )[::hop_size]
            return np.moveaxis(windows, -1, 1)
        first = self.read_frames(start, window_size, channels)
        out = np.empty((n_windows, *first.shape), dtype=self._dtype)
        out[0] = first
        for i in range(1, n_windows):
            out[i] = self.read_frames(start + i * hop_size, window_size, channels)
        return out

    def iter_blocks(
        self,
        blocksize: int,
        start: int = 0,
        stop: int | None = None,
        channels: ChannelSelector = None,
    ) -> Iterator[np.ndarray]:
        """Yield consecutive blocks of up to ``blocksize`` frames."""
        if blocksize < 1:
            raise ValueError(f"blocksize must be >= 1; got {blocksize}")
        stop = self._nframes if stop is None else stop
        for pos in range(start, stop, blocksize):
            yield self.read_frames(pos, min(blocksize, stop - pos), channels)

    # --- lifecycle ------------------------------------------------------

    def close(self) -> None:  # noqa: B027 - optional hook, not abstract
        """Release file handles. The default does nothing."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__}: {self._nframes} frames, "
            f"{self._nchannels} ch, {self._samplerate:g} Hz>"
        )
```

## 4. Concrete classes on top of it

Three subclasses instead of four, each small because it only implements
`_read` (plus `close` and, for gaps, `coverage`):

| Class | Built from | Replaces |
|---|---|---|
| `AudioFile(path, *, dtype, samplerate=None, start_datetime=None, timezone=None)` | one file; keyword arguments are the sidecar overrides | the current stub |
| `ChannelStackSound(children)` | simultaneous Sounds with equal `nframes` | same class; keeps its read logic |
| `SegmentedSound(children, offsets, *, fill=None)` | Sounds placed at integer frame offsets | `TimeConcatSound` and `IntermittentSound` |

`TimeConcatSound` is the case where each offset is the previous child's end, so
it and `IntermittentSound` share one implementation; the existing gap-filling
read in `_intermittent.py` already handles both.

`open_sound(path)` reads the sidecar, opens each file as an `AudioFile` with
the overrides applied, wraps each multi-file segment in a `ChannelStackSound`,
computes the offsets, and returns a `SegmentedSound`. Trivial layers are
skipped, so a one-file sidecar returns a plain `AudioFile`.

## 5. What this does not cover

- Files in one recording with different sample rates or bit depths.
- Clock drift between independently clocked recorders.
- Channel files in a segment that differ by a few frames. Currently an error;
  a `truncate`/`pad` policy could be added if your recorders do this.
- Writing audio.
