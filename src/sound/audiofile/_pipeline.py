"""Pipelined reading of large blocks of uncompressed samples.

A large read is split into chunks of about :data:`DEFAULT_CHUNK_BYTES`. The
calling thread reads the chunks one after the other from one open file, so
the storage sees a single sequential read, and hands each chunk to a shared
pool of threads that decode it into its own part of the result. Decoding
(unpacking 24-bit samples, converting to float) takes most of the time of a
read from a fast disk, and NumPy releases the GIL while it does so.

Each chunk is decoded by itself, with the same element-by-element operations
as a whole read, so the result is identical to reading serially; only the
speed differs. Raw bytes go into a small ring of reusable buffers, so beyond
the result itself a read needs only a few chunks of memory.

Settings are process-wide: :func:`set_read_threads` changes them, and the
environment variable ``SOUND_READ_THREADS`` gives the number of threads when
``sound`` is imported (``1`` turns pipelining off).
"""

from __future__ import annotations

import os
import queue
import threading
import warnings
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .._indices import as_index

DEFAULT_CHUNK_BYTES = 1 << 20
MAX_DEFAULT_THREADS = 4
ENVIRONMENT_VARIABLE = "SOUND_READ_THREADS"


def default_threads() -> int:
    """Threads used unless set otherwise: the CPU count, at most 4."""
    return max(1, min(os.cpu_count() or 1, MAX_DEFAULT_THREADS))


def _threads_from_environment() -> int:
    text = os.environ.get(ENVIRONMENT_VARIABLE, "").strip()
    if not text:
        return default_threads()
    try:
        threads = int(text)
        if threads < 1:
            raise ValueError
    except ValueError:
        warnings.warn(
            f"{ENVIRONMENT_VARIABLE}={text!r} is not a whole number of at least 1; "
            f"using {default_threads()} threads",
            RuntimeWarning,
            stacklevel=2,
        )
        return default_threads()
    return threads


_lock = threading.Lock()
_threads = _threads_from_environment()
_chunk_bytes = DEFAULT_CHUNK_BYTES
_pool: ThreadPoolExecutor | None = None


def set_read_threads(
    threads: int | None = None, *, chunk_bytes: int = DEFAULT_CHUNK_BYTES
) -> None:
    """Set how many threads decode large reads of uncompressed WAVE files.

    Affects every reader in this process, from the next read on. Values that
    reads return do not depend on these settings.

    Parameters
    ----------
    threads :
        Number of decoding threads. ``1`` reads serially, in the calling
        thread. ``None`` (default) means the number of CPUs, at most 4. Set
        ``1`` when you already read in several processes or threads of your
        own and want to keep each to one CPU.
    chunk_bytes :
        Size of the parts that a read is split into, in bytes of the file.
        Reads smaller than two chunks are done serially.

    Raises
    ------
    TypeError
        A count is not an integer; floats and booleans are not accepted.
    ValueError
        ``threads`` or ``chunk_bytes`` below 1.
    """
    if threads is None:
        threads = default_threads()
    threads = as_index(threads, "threads")
    chunk_bytes = as_index(chunk_bytes, "chunk_bytes")
    if threads < 1:
        raise ValueError(f"threads must be at least 1; got {threads}")
    if chunk_bytes < 1:
        raise ValueError(f"chunk_bytes must be at least 1; got {chunk_bytes}")
    global _threads, _chunk_bytes, _pool
    with _lock:
        if threads != _threads:
            # Reads under way keep the pool they took; its threads end when
            # the last of them lets go of it.
            _pool = None
        _threads, _chunk_bytes = threads, chunk_bytes


def get_read_threads() -> tuple[int, int]:
    """The current ``(threads, chunk_bytes)``; see :func:`set_read_threads`."""
    with _lock:
        return _threads, _chunk_bytes


@contextmanager
def read_threads(
    threads: int, chunk_bytes: int = DEFAULT_CHUNK_BYTES
) -> Iterator[None]:
    """Use other settings inside a ``with`` block, then restore the previous.

    The settings are process-wide, so other threads see them too.
    """
    before = get_read_threads()
    set_read_threads(threads, chunk_bytes=chunk_bytes)
    try:
        yield
    finally:
        set_read_threads(before[0], chunk_bytes=before[1])


def _reset_after_fork() -> None:
    # A child process has none of the parent's threads: a pool inherited
    # from the parent would accept work and never do it.
    global _lock, _pool
    _lock = threading.Lock()
    _pool = None


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


def plan(nbytes: int) -> tuple[ThreadPoolExecutor, int, int] | None:
    """``(pool, threads, chunk_bytes)`` for a read of ``nbytes``, or ``None``.

    ``None`` means: read serially, because pipelining is off or the read is
    smaller than two chunks.
    """
    global _pool
    with _lock:
        if _threads < 2 or nbytes < 2 * _chunk_bytes:
            return None
        if _pool is None:
            _pool = ThreadPoolExecutor(_threads, thread_name_prefix="sound-decode")
        return _pool, _threads, _chunk_bytes


def pipelined_read(
    path: str | Path,
    offset: int,
    nframes: int,
    framesize: int,
    out: np.ndarray,
    decode: Callable[[np.ndarray, int], np.ndarray],
    pool: ThreadPoolExecutor,
    threads: int,
    chunk_bytes: int,
) -> None:
    """Read ``nframes`` frames from ``offset`` in ``path`` and decode into ``out``.

    ``decode(raw, n)`` turns ``n`` frames of raw bytes into an array of
    ``n`` rows that is stored in ``out``. ``raw`` is reused after ``decode``
    returns, so ``decode`` must not keep it.

    Raises
    ------
    EOFError
        The file ends before the last frame. Nothing is returned then.
    """
    chunkframes = max(1, chunk_bytes // framesize)
    nchunks = -(-nframes // chunkframes)
    free: queue.SimpleQueue[np.ndarray] = queue.SimpleQueue()
    for _ in range(min(nchunks, 2 * threads)):
        free.put(np.empty(chunkframes * framesize, dtype=np.uint8))
    failed = threading.Event()

    def decode_chunk(buffer: np.ndarray, start: int, stop: int) -> None:
        try:
            raw = buffer[: (stop - start) * framesize]
            out[start:stop] = decode(raw, stop - start)
        except BaseException:
            failed.set()
            raise
        finally:
            free.put(buffer)

    futures: list[Future[None]] = []
    try:
        with open(path, "rb", buffering=0) as f:
            f.seek(offset)
            for start in range(0, nframes, chunkframes):
                stop = min(nframes, start + chunkframes)
                buffer = free.get()  # waits until a chunk is decoded
                if failed.is_set():
                    break
                view = memoryview(buffer)[: (stop - start) * framesize]
                got = 0
                while got < len(view):
                    n = f.readinto(view[got:])
                    if not n:
                        raise EOFError(
                            f"could not read {nframes * framesize:,} bytes at "
                            f"position {offset:,} from {path}"
                        )
                    got += n
                futures.append(pool.submit(decode_chunk, buffer, start, stop))
    except BaseException:
        for fut in futures:
            fut.cancel()
        for fut in futures:  # let chunks under way finish before leaving
            if not fut.cancelled():
                fut.exception()
        raise
    for fut in futures:
        if fut.exception() is not None:
            for other in futures:
                other.cancel()
            fut.result()  # raises
