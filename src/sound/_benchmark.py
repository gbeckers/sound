"""Timing of reads from a recording where it is stored: ``python -m sound benchmark``.

How fast a recording can be read depends on where it is stored (an internal
SSD, a USB disk, a network drive) and on how it is encoded. This module times
:meth:`~sound.Sound.read_frames` on a real recording, so that users can see
what their storage gives and compare reading methods. It only reports: it
changes no settings and writes nothing.

Cold reads
    By default every timed read is of a part of the recording that this run
    has not read before. The parts start at a random place (the seed is
    reported, so a run can be repeated) and are separated by a gap, so that
    read-ahead for one part does not serve the next. Where the operating
    system allows it (``os.posix_fadvise``, on Linux), the local file cache
    is also emptied for the recording's files before each read. A cache
    elsewhere, such as on a network server, is not affected by that; a part
    that an earlier run happened to read may come from such a cache.

Warm reads
    With ``warm=True`` each part is read once before it is timed, so the
    timings show reading from the local file cache: decoding speed rather
    than storage speed.
"""

from __future__ import annotations

import bisect
import os
import platform
import secrets
import sys
import textwrap
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ._sound import Extent, Sound
from .audiofile._pipeline import default_threads, get_read_threads, read_threads

DEFAULT_SECONDS = (10.0, 60.0, 600.0)
DEFAULT_REPEATS = 5
DEFAULT_MAX_OUTPUT_BYTES = 1_000_000_000
DEFAULT_GAP_SECONDS = 5.0


@dataclass(frozen=True)
class ReadTiming:
    """Timings of one reading method for one read length."""

    method: str
    seconds: float
    """Length of each read, in seconds of audio."""
    nframes: int
    output_bytes: int
    """Size of the array that each read returns."""
    stored_bytes: int | None
    """Approximate size of the read part in the files; ``None`` if unknown."""
    times: tuple[float, ...]
    """Duration of each timed read, in seconds."""

    @property
    def median(self) -> float:
        return float(np.median(self.times))

    @property
    def rate(self) -> float:
        """Median megabytes per second: stored bytes if known, else output."""
        nbytes = self.output_bytes if self.stored_bytes is None else self.stored_bytes
        return nbytes / 1e6 / self.median


class Benchmark:
    """A planned series of timed reads from one Sound.

    All read positions are chosen when the object is made, so a recording
    that is too short, or a read that would be too large, is reported before
    anything is read. :meth:`run` does the reading.

    Parameters
    ----------
    sound :
        The recording.
    seconds :
        Lengths of the reads, in seconds of audio.
    repeats :
        Number of timed reads per length and method.
    warm :
        Read each part once before timing it (see the module docstring).
    max_output_bytes :
        Refuse read lengths whose result would be larger than this, to stay
        clear of running out of memory.
    seed :
        Seed for the random place where the parts start; ``None`` picks one.
    gap_seconds :
        Distance between parts in cold runs.
    threads :
        Numbers of decoding threads to compare with serial reading, each at
        least 2. By default the number in effect, or if that is 1 the
        default number (see :func:`sound.set_read_threads`). Pipelining
        applies to uncompressed WAVE; other files read the same way in every
        method.
    chunk_bytes :
        Chunk size for the pipelined reads; by default the one in effect.

    Raises
    ------
    ValueError
        A length or repeat count below 1 frame or 1, a read larger than
        ``max_output_bytes``, a thread count below 2, a chunk size below 1,
        or a recording too short to hold every part.
    """

    def __init__(
        self,
        sound: Sound,
        seconds: Sequence[float] = DEFAULT_SECONDS,
        *,
        repeats: int = DEFAULT_REPEATS,
        warm: bool = False,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        seed: int | None = None,
        gap_seconds: float = DEFAULT_GAP_SECONDS,
        threads: Sequence[int] | None = None,
        chunk_bytes: int | None = None,
    ) -> None:
        if repeats < 1:
            raise ValueError(f"repeats must be at least 1; got {repeats}")
        current_threads, current_chunk = get_read_threads()
        if threads is None:
            n = current_threads if current_threads > 1 else default_threads()
            threads = [n] if n > 1 else []  # one CPU: serial only
        if any(t < 2 for t in threads):
            raise ValueError(f"thread counts must be at least 2; got {list(threads)}")
        self.chunk_bytes = current_chunk if chunk_bytes is None else chunk_bytes
        if self.chunk_bytes < 1:
            raise ValueError(f"chunk_bytes must be at least 1; got {chunk_bytes}")
        #: Thread count of each method by name; 1 is serial.
        self.method_threads = {"serial": 1} | {f"{t} threads": t for t in threads}
        methods = tuple(self.method_threads)
        framebytes = sound.nchannels * sound.dtype.itemsize
        lengths = []
        for s in seconds:
            n = round(s * sound.samplerate)
            if n < 1:
                raise ValueError(f"a read of {s} s is shorter than one frame")
            if n * framebytes > max_output_bytes:
                raise ValueError(
                    f"a read of {s:g} s would return {n * framebytes / 1e6:,.0f} MB, "
                    f"more than the limit of {max_output_bytes / 1e6:,.0f} MB"
                )
            lengths.append((float(s), n))
        self.sound = sound
        self.repeats = repeats
        self.warm = warm
        self.methods = methods
        self.seed = secrets.randbits(32) if seed is None else seed
        self.paths = file_paths(sound)
        self.can_drop_cache = hasattr(os, "posix_fadvise") and bool(self.paths)
        self._stored_per_frame = stored_bytes_per_frame(sound)
        gap = 0 if warm else round(gap_seconds * sound.samplerate)
        regions = _FreshRegions(sound.coverage, gap, np.random.default_rng(self.seed))
        # (seconds, nframes, [(method, start), ...]) in the order of reading.
        self._plan: list[tuple[float, int, list[tuple[str, int]]]] = []
        try:
            for s, n in lengths:
                if warm:
                    start = regions.take(n)
                    reads = [(m, start) for _ in range(repeats) for m in methods]
                else:
                    reads = [
                        (m, regions.take(n)) for _ in range(repeats) for m in methods
                    ]
                self._plan.append((s, n, reads))
        except _RecordingTooShort:
            nreads = len(lengths) if warm else len(lengths) * repeats * len(methods)
            raise ValueError(
                f"the recording ({sound.duration:,.1f} s) is too short to read "
                f"{nreads} separate parts of these lengths"
                + ("" if warm else f" with {gap_seconds:g} s between them")
                + "; use shorter or fewer lengths, fewer repeats, or warm reads"
            ) from None

    def header(self) -> str:
        """What is read, how, and on what system, as text."""
        snd = self.sound
        encodings = sorted(encodings_of(snd))
        nfiles = len(self.paths)
        lines = [
            f"Read timing: {snd.source_path or repr(snd)}",
            "  "
            + " · ".join(
                [
                    f"{nfiles} file{'s' if nfiles != 1 else ''}",
                    f"{snd.duration / 60:,.1f} min",
                    f"{snd.nchannels} ch",
                    f"{snd.samplerate:g} Hz",
                    ", ".join(encodings) or "encoding unknown",
                    f"read as {snd.dtype}",
                ]
            ),
        ]
        if self.warm:
            lines.append(
                "  warm: each part is read once before it is timed, so it comes "
                "from the file cache"
            )
        else:
            dropped = (
                "the local file cache is emptied for these files before each read"
                if self.can_drop_cache
                else "the local file cache cannot be emptied on this system"
            )
            lines.append(
                f"  cold: every read is of a part not read before in this run, "
                f"from a random place (seed {self.seed}); {dropped}. A cache on a "
                f"network server is not affected by this."
            )
        if len(self.method_threads) > 1:
            lines.append(
                f"  methods: serial, and pipelined in chunks of "
                f"{_binary_size(self.chunk_bytes)} decoded by "
                + ", ".join(f"{t}" for t in list(self.method_threads.values())[1:])
                + " threads. Pipelining applies to uncompressed WAVE only, and"
                f" to reads of at least two chunks ({_binary_size(2 * self.chunk_bytes)}"
                " in the file) that need decoding; other reads, such as float32"
                " read as float32, are the same in every method."
            )
        lines.append(
            f"  {platform.platform()}, Python {platform.python_version()}, "
            f"NumPy {np.__version__}, {os.cpu_count()} CPUs; "
            f"median and range of {self.repeats} read{'s' if self.repeats != 1 else ''}"
        )
        return "\n".join(
            textwrap.fill(
                line,
                79,
                subsequent_indent="  ",
                break_long_words=False,
                break_on_hyphens=False,
            )
            for line in lines
        )

    def run(self) -> Iterator[ReadTiming]:
        """Do the reads; yield the timings of each length as they are done."""
        for s, n, reads in self._plan:
            times: dict[str, list[float]] = {m: [] for m in self.methods}
            if self.warm:  # every read of this length is of the same part
                self.sound.read_frames(reads[0][1], n)
            for method, start in reads:
                with read_threads(self.method_threads[method], self.chunk_bytes):
                    if not self.warm and self.can_drop_cache:
                        drop_cached(self.paths)
                    t = time.perf_counter()
                    out = self.sound.read_frames(start, n)
                    times[method].append(time.perf_counter() - t)
                del out
            stored = (
                None
                if self._stored_per_frame is None
                else round(n * self._stored_per_frame)
            )
            for m in self.methods:
                yield ReadTiming(
                    method=m,
                    seconds=s,
                    nframes=n,
                    output_bytes=n * self.sound.nchannels * self.sound.dtype.itemsize,
                    stored_bytes=stored,
                    times=tuple(times[m]),
                )

    @staticmethod
    def column_titles() -> str:
        return (
            f"  {'length':>8}  {'stored':>10}  {'method':<10}  {'median':>10}  "
            f"{'range':>17}  {'rate':>10}"
        )

    @staticmethod
    def format_timing(t: ReadTiming) -> str:
        """One table row: length, size in the files, method, times and rate."""
        stored = "?" if t.stored_bytes is None else f"≈{_mb(t.stored_bytes)}"
        span = f"{_ms(min(t.times))}–{_ms(max(t.times))}"
        unit = "MB/s" if t.stored_bytes is not None else "MB/s out"
        return (
            f"  {t.seconds:>6g} s  {stored:>10}  {t.method:<10}  "
            f"{_ms(t.median):>7} ms  {span:>14} ms  {t.rate:>6,.0f} {unit}"
        )


def _binary_size(nbytes: int) -> str:
    if nbytes >= 2**20:
        return f"{nbytes / 2**20:g} MiB"
    if nbytes >= 2**10:
        return f"{nbytes / 2**10:g} KiB"
    return f"{nbytes} bytes"


def _mb(nbytes: float) -> str:
    return f"{nbytes / 1e6:,.1f} MB"


def _ms(seconds: float) -> str:
    ms = seconds * 1e3
    return f"{ms:,.2f}" if ms < 10 else f"{ms:,.0f}" if ms >= 1000 else f"{ms:,.1f}"


class _RecordingTooShort(Exception):
    pass


class _FreshRegions:
    """Hands out parts of the recorded frames that do not overlap.

    Parts are taken one after the other from a random place in the coverage,
    ``gap`` frames apart, wrapping around once. A part never spans a gap in
    the coverage; the rest of an extent that is too short is skipped.
    """

    def __init__(self, coverage: Sequence[Extent], gap: int, rng: np.random.Generator):
        self._extents = [e for e in coverage if e.stop > e.start]
        self._gap = gap
        sizes = [e.stop - e.start for e in self._extents]
        self._total = sum(sizes)
        if self._total == 0:
            raise _RecordingTooShort
        # Map a random place among the covered frames to (extent, frame).
        place = int(rng.integers(self._total))
        ends = np.cumsum(sizes).tolist()
        self._i = bisect.bisect_right(ends, place)
        self._pos = (
            self._extents[self._i].start + place - (ends[self._i] - sizes[self._i])
        )
        self._passed = 0  # covered frames taken or skipped so far

    def take(self, n: int) -> int:
        """Start frame of the next part of ``n`` frames."""
        while True:
            extent = self._extents[self._i]
            room = extent.stop - self._pos
            if n <= room:
                if self._passed + n > self._total:
                    raise _RecordingTooShort
                start = self._pos
                step = min(n + self._gap, room)
                self._passed += step
                self._pos += step
                if self._pos == extent.stop:
                    self._next_extent()
                return start
            self._passed += room
            if self._passed >= self._total:
                raise _RecordingTooShort
            self._next_extent()

    def _next_extent(self) -> None:
        self._i = (self._i + 1) % len(self._extents)
        self._pos = self._extents[self._i].start


def _leaves(sound: Sound) -> Iterator[Sound]:
    children = getattr(sound, "children", None)
    if children is None:
        yield sound
    else:
        for c in children:
            yield from _leaves(c)


def file_paths(sound: Sound) -> list[Path]:
    """The distinct files that ``sound`` reads samples from."""
    paths: list[Path] = []
    for leaf in _leaves(sound):
        p = getattr(leaf, "path", None)
        if isinstance(p, Path) and p not in paths:
            paths.append(p)
    return paths


def encodings_of(sound: Sound) -> set[str]:
    return {e for leaf in _leaves(sound) if (e := getattr(leaf, "encoding", None))}


def stored_bytes_per_frame(sound: Sound) -> float | None:
    """Approximate bytes in the files per frame of ``sound``.

    File size divided by frame count, so headers and metadata are included;
    negligible for long recordings. Children of a combination along time are
    assumed to be stored alike, so the first one is used. ``None`` if not
    known.
    """
    children = getattr(sound, "children", None)
    if children is not None:
        from ._channel_stack import ChannelStackSound

        parts = [stored_bytes_per_frame(c) for c in children]
        if any(p is None for p in parts):
            return None
        if isinstance(sound, ChannelStackSound):
            return sum(p for p in parts if p is not None)
        return parts[0]
    path = getattr(sound, "path", None)
    if not isinstance(path, Path) or sound.nframes == 0:
        return None
    try:
        return path.stat().st_size / sound.nframes
    except OSError:
        return None


def drop_cached(paths: Sequence[Path]) -> None:
    """Ask the operating system to forget cached contents of ``paths``.

    Only clean pages of these files are dropped, and only from this
    computer's cache; nothing is written. Does nothing where
    ``os.posix_fadvise`` does not exist.
    """
    if not hasattr(os, "posix_fadvise"):
        return
    for p in paths:
        fd = os.open(p, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)


def run_cli(
    path: str,
    *,
    seconds: Sequence[float],
    repeats: int,
    warm: bool,
    max_output_mb: float,
    seed: int | None,
    dtype: str,
    threads: Sequence[int] | None = None,
    chunk_kib: float | None = None,
) -> int:
    """``python -m sound benchmark``: print the header, then rows as they come."""
    from ._sidecar import open_sound

    try:
        sound = open_sound(path, dtype=dtype)
    except (OSError, ValueError, ImportError) as e:
        print(f"{path}: {e}", file=sys.stderr)
        return 1
    with sound:
        try:
            bench = Benchmark(
                sound,
                seconds,
                repeats=repeats,
                warm=warm,
                max_output_bytes=int(max_output_mb * 1e6),
                seed=seed,
                threads=threads,
                chunk_bytes=None if chunk_kib is None else round(chunk_kib * 1024),
            )
        except ValueError as e:
            print(f"{path}: {e}", file=sys.stderr)
            return 1
        print(bench.header())
        print()
        print(Benchmark.column_titles())
        for timing in bench.run():
            print(Benchmark.format_timing(timing), flush=True)
    return 0
