"""Reader backed by libsndfile via the ``soundfile`` package.

This is the fallback path used by :class:`~sound.AudioFile` for audio files
that :mod:`._audioreaderpcm` cannot decode — either non-WAVE containers (FLAC,
OGG, MP3, …) or WAVE files using a codec other than PCM / IEEE float.

``soundfile`` is a dependency of ``sound``, but it is imported only when this
reader is first used: importing it loads the libsndfile library, which reading
uncompressed WAVE does not need.

Open files
    libsndfile reads through an open file, and opening one costs time on
    every read (more so for MP3). Each reader therefore keeps its file open,
    but at most :data:`MAX_OPEN_FILES` readers in a process do so at once:
    the one used least recently is closed when another opens, and reopens
    itself when it is read again. A recording made of thousands of FLAC
    files thus does not run into the operating system's limit on open files.
"""

from __future__ import annotations

import contextlib
import os
import threading
import weakref
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np

from .._samples import SampleFormat, convert_samples, validate_dtype
from ._mp3 import Mp3Layout, SplicedFile, scan

#: Readers that may have their file open at the same time, in one process.
MAX_OPEN_FILES = 64

_INSTALL_MSG = (
    "Reading this file requires the 'soundfile' package, a dependency of "
    "sound that cannot be imported. Reinstall it with: pip install soundfile"
)

# PCM values supplied by libsndfile are left aligned in int16/int32.
_PCM_BITS = {"PCM_S8": 8, "PCM_U8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32}


class _OpenFiles:
    """The readers that have their file open, least recently used first.

    Readers are held by weak reference, so this does not keep them alive.
    A reader is closed to make room only if its lock can be taken without
    waiting: one that is reading is passed over, so the limit can be
    exceeded briefly by readers that are all busy, and no thread ever waits
    for another reader's lock while holding its own.
    """

    def __init__(self) -> None:
        # Reentrant: a reader that is garbage collected while this thread
        # holds the lock closes itself, which takes the lock again.
        self._lock = threading.RLock()
        self._readers: OrderedDict[int, weakref.ref[SoundFileReader]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._readers)

    def used(self, reader: SoundFileReader) -> None:
        """Note that ``reader`` has its file open and was just used.

        Then close the files of the readers used least recently, as far as
        needed to stay within :data:`MAX_OPEN_FILES`.
        """
        key = id(reader)
        with self._lock:
            ref = self._readers.get(key)
            if ref is not None and ref() is reader:
                self._readers.move_to_end(key)
            else:  # new, or an id reused after a reader was collected
                self._readers.pop(key, None)
                self._readers[key] = weakref.ref(reader)
            excess = len(self._readers) - MAX_OPEN_FILES
            oldest_first = [(k, r) for k, r in self._readers.items() if k != key]
        for k, r in oldest_first:
            if excess <= 0:
                break
            other = r()
            if other is None:  # collected without closing
                self._drop(k, r)
                excess -= 1
            elif other._close_file_if_idle():
                excess -= 1

    def forget(self, reader: SoundFileReader) -> None:
        """Note that ``reader`` no longer has its file open."""
        with self._lock:
            ref = self._readers.get(id(reader))
            if ref is not None and ref() in (reader, None):
                del self._readers[id(reader)]

    def _drop(self, key: int, ref: weakref.ref[SoundFileReader]) -> None:
        with self._lock:
            if self._readers.get(key) is ref:
                del self._readers[key]

    def reset_after_fork(self) -> None:
        self._lock = threading.RLock()


_open_files = _OpenFiles()
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_open_files.reset_after_fork)


class SoundFileReader:
    """Seekable wrapper over :class:`soundfile.SoundFile`.

    ``soundfile`` is imported lazily, in ``__init__``, so that importing this
    module does not load libsndfile. If it cannot be imported, an
    :class:`ImportError` with a hint to reinstall it is raised.

    Samples follow sound's shared conversion rules. PCM is decoded as
    right-aligned codes before full-scale scaling. Other codecs decode to
    float64 by default; native codes are unavailable for those codecs.

    The file is open while the reader is in use, but at most
    :data:`MAX_OPEN_FILES` readers keep theirs open at once (see the module
    docstring). If the file has changed when it is opened again, reading
    raises :class:`ValueError`.
    """

    def __init__(self, path: str | Path, dtype: str = "auto") -> None:
        validate_dtype(dtype)
        try:
            import soundfile as _sf
        except ImportError as e:
            raise ImportError(_INSTALL_MSG) from e
        # First, so that close(), also from __del__, works when this fails.
        self._lock = threading.Lock()
        self._closed = False
        self._soundfile_module: Any = _sf
        self._path = Path(path)
        self._spliced: SplicedFile | None = None
        self._layout: Mp3Layout | None = None  # set if a frame count is added
        self._sf: Any = _sf.SoundFile(str(self._path), mode="r")
        if self._sf.subtype == "MPEG_LAYER_III":
            self._give_frame_count(_sf)
        self._nframes = self._decodable_length()
        self._nchannels = self._sf.channels
        self._samplerate = self._sf.samplerate
        self._encoding = f"{self._sf.format}/{self._sf.subtype}"
        # What reopening must find again, or the file has changed.
        self._identity = self._identity_of(self._sf)
        self._tags = {
            name: value
            for name in ("title", "comment", "copyright", "software", "artist", "date")
            if (value := getattr(self._sf, name, None))
        }
        subtype = self._sf.subtype
        if subtype in _PCM_BITS:
            self._source_format = SampleFormat(
                "pcm", _PCM_BITS[subtype], subtype == "PCM_U8"
            )
            self._decode_dtype = "int16" if self._source_format.bits <= 16 else "int32"
        elif subtype in ("FLOAT", "DOUBLE"):
            self._source_format = SampleFormat(
                "float", 32 if subtype == "FLOAT" else 64
            )
            self._decode_dtype = self._source_format.dtype.name
        else:
            # Lossy/companded/other codecs have decoder output, not accessible
            # original PCM codes. Decode to double; make no source-exact claim.
            self._source_format = SampleFormat("decoded", 64)
            self._decode_dtype = "float64"
        self._dtype = self._source_format.output_dtype(dtype)
        _open_files.used(self)

    @property
    def path(self) -> Path:
        return self._path

    @property
    def samplerate(self) -> int:
        return self._samplerate

    @property
    def nchannels(self) -> int:
        return self._nchannels

    @property
    def nframes(self) -> int:
        return self._nframes

    @property
    def dtype(self) -> np.dtype:
        return self._dtype

    @property
    def source_format(self) -> SampleFormat:
        return self._source_format

    @property
    def encoding(self) -> str:
        """`"<container>/<codec>"` (e.g. `"FLAC/PCM_16"`, `"WAV/ALAW"`)."""
        return self._encoding

    @property
    def tags(self) -> dict[str, str]:
        """String tags that libsndfile exposes (title, comment, date, …)."""
        return dict(self._tags)

    @staticmethod
    def _identity_of(sndfile: Any) -> tuple[Any, ...]:
        return (len(sndfile), sndfile.samplerate, sndfile.channels, sndfile.subtype)

    def _open(self) -> None:
        """Open the file again, as it was opened first. Call with the lock."""
        _sf = self._soundfile_module
        spliced = None
        if self._layout is not None:
            spliced = SplicedFile.with_info_frame(self._path, self._layout)
        try:
            sndfile = _sf.SoundFile(
                spliced if spliced is not None else str(self._path), mode="r"
            )
        except BaseException:
            if spliced is not None:
                spliced.close()
            raise
        if self._identity_of(sndfile) != self._identity:
            sndfile.close()
            if spliced is not None:
                spliced.close()
            raise ValueError(f"{self._path} has changed since it was opened")
        self._sf, self._spliced = sndfile, spliced

    def _close_file(self) -> None:
        """Close the open file, if any. Call with the lock."""
        if self._sf is not None:
            self._sf.close()
            self._sf = None
        if self._spliced is not None:
            self._spliced.close()
            self._spliced = None
        _open_files.forget(self)

    def _close_file_if_idle(self) -> bool:
        """Close the file to make room, unless a read is under way.

        Returns whether a file was closed.
        """
        if not self._lock.acquire(blocking=False):
            return False
        try:
            was_open = self._sf is not None
            self._close_file()
            return was_open
        finally:
            self._lock.release()

    def _give_frame_count(self, _sf: Any) -> None:
        """Reopen an MP3 that stores no frame count with one added.

        libsndfile guesses the length of such a file and reads no further than
        its guess, so that the end of the recording may be out of reach; see
        :mod:`._mp3`. If anything about the file is unexpected it stays open
        as it was.

        With a frame count, the decoder also leaves out the 529 frames of
        silence that MP3 decoding puts in front.
        """
        try:
            layout = scan(self._path)
        except OSError:
            return
        if layout is None or layout.has_info_frame or layout.nframes == 0:
            return
        spliced = SplicedFile.with_info_frame(self._path, layout)
        try:
            sndfile = _sf.SoundFile(spliced, mode="r")
        except Exception:
            spliced.close()
            return
        plain = self._sf
        same = (sndfile.subtype, sndfile.samplerate, sndfile.channels) == (
            plain.subtype,
            plain.samplerate,
            plain.channels,
        )
        # One MPEG frame is 1152 or 576 audio frames; the decoder may trim
        # some from the total, but never as much as two MPEG frames.
        counted = layout.nframes * (1152 if plain.samplerate >= 32000 else 576)
        if not same or not counted - 2304 < len(sndfile) <= counted:
            sndfile.close()
            spliced.close()
            return
        plain.close()
        self._sf, self._spliced, self._layout = sndfile, spliced, layout

    def _decodable_length(self) -> int:
        """Number of frames that can really be read.

        An MP3 without a Xing/Info header stores no frame count, and
        libsndfile then estimates one from the file size and the bitrate of
        the first frame. Tags count as audio in that estimate and a variable
        bitrate makes it arbitrary, so it can lie anywhere past the last frame
        that decodes. :meth:`_give_frame_count` normally prevents that, but
        it leaves files alone that it does not understand. For MPEG files the
        end is therefore looked for: in the last second of the claimed length,
        and failing that by bisection.

        The estimate is only ever lowered. When it is too low, the frames
        beyond it cannot be read through libsndfile at all.
        """
        claimed = len(self._sf)
        if not self._sf.subtype.startswith("MPEG") or claimed == 0:
            return claimed
        if self._spliced is not None:
            # Every frame was counted. Looking for the end would make the
            # decoder walk through the whole file, which takes a while when
            # it reads through Python.
            return claimed
        second = self._sf.samplerate

        def frames_from(start: int, count: int) -> int:
            self._sf.seek(start)
            return len(self._sf.read(count, dtype="float32", always_2d=True))

        try:
            lo, hi = 0, max(0, claimed - second)  # data ends in [lo, claimed]
            if frames_from(hi, 1):
                lo = hi
            else:
                while hi - lo > second:
                    mid = (lo + hi) // 2
                    if frames_from(mid, 1):
                        lo = mid
                    else:
                        hi = mid
            return min(claimed, lo + frames_from(lo, claimed - lo))
        except Exception:  # cannot check; keep what libsndfile reported
            return claimed

    def read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        """Return frames ``[start, stop)`` as an owned ``(stop - start, n)`` array."""
        with self._lock:  # one place in the file for all who read from it
            if self._closed:
                raise ValueError(f"{self._path} is closed")
            if self._sf is None:
                self._open()
            self._sf.seek(start)
            arr = self._sf.read(
                frames=stop - start, dtype=self._decode_dtype, always_2d=True
            )
            _open_files.used(self)
        if arr.shape[0] != stop - start:
            raise EOFError(f"could not read frames [{start}, {stop}) from {self._path}")
        if channels is not None:
            arr = arr[:, channels]
        fmt = self._source_format
        if fmt.kind == "pcm":
            shift = arr.dtype.itemsize * 8 - fmt.bits
            if shift:
                arr = arr >> shift
            if fmt.unsigned:
                arr = (arr + 128).astype(np.uint8)
        return convert_samples(arr, fmt, self._dtype)

    def close(self) -> None:
        """Close the file for good; safe to call more than once, from any thread.

        A read in progress in another thread finishes first. Reads after
        closing raise :class:`ValueError`.
        """
        with self._lock:
            self._closed = True
            self._close_file()

    def __enter__(self) -> SoundFileReader:
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__}: "
            f"{self._nframes} frames, "
            f"{self._nchannels} channels, "
            f"{self._encoding}>"
        )
