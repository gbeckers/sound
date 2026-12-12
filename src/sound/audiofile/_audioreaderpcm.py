"""
Native reading of uncompressed PCM and IEEE-float audio.

Frames in these encodings have a fixed size, so any range of frames can be read
straight from its byte position in the file. This module also defines
:class:`SamplesReader`, the small interface that every decoding backend
provides to :class:`~sound.AudioFile`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from .._samples import SampleFormat, convert_samples, validate_dtype
from . import _pipeline
from ._waveformat import waveformatid
from ._wavemetadatachunks import FmtChunk, FmtChunkWAVEFORMATEXTENSIBLE


class SamplesReader(Protocol):
    """What a decoding backend provides to :class:`~sound.AudioFile`."""

    @property
    def samplerate(self) -> int: ...
    @property
    def nframes(self) -> int: ...
    @property
    def nchannels(self) -> int: ...
    @property
    def dtype(self) -> np.dtype: ...
    @property
    def encoding(self) -> str: ...
    @property
    def source_format(self) -> SampleFormat: ...
    def read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        """Return frames ``[start, stop)`` as an owned ``(stop - start, n)`` array."""

    def close(self) -> None: ...


class WAVEFmtUnsupportedError(Exception):
    """The fmt chunk describes an encoding that the native reader cannot decode."""

    def __init__(self, message, errors=None):
        super().__init__(message, errors)
        self.message = message


def _native_encodingstring(dtype: np.dtype, is_int24: bool) -> str:
    """Encoding label such as ``"WAVE/PCM_16"``, matching libsndfile's names."""
    if is_int24:
        return "WAVE/PCM_24"
    return {
        np.dtype("uint8"): "WAVE/PCM_U8",
        np.dtype("int16"): "WAVE/PCM_16",
        np.dtype("int32"): "WAVE/PCM_32",
        np.dtype("float32"): "WAVE/FLOAT",
        np.dtype("float64"): "WAVE/DOUBLE",
    }.get(dtype, f"WAVE/{dtype}")


# Microsoft KSDATAFORMAT subtype GUIDs for WAVE_FORMAT_EXTENSIBLE
_KSDATAFORMAT_SUBTYPE_PCM = "00000001-0000-0010-8000-00aa00389b71"
_KSDATAFORMAT_SUBTYPE_IEEE_FLOAT = "00000003-0000-0010-8000-00aa00389b71"


def _resolve_nativesampleformat(fmt: FmtChunk) -> tuple[np.dtype, bool]:
    """
    Return (numpy dtype, is_int24) for the given fmt chunk.

    For 24-bit PCM the dtype is int32 (sign-extended output container) and is_int24 is
    True. Raises WAVEFmtUnsupportedError for unsupported format/depth combos.
    """
    formattag = fmt.formattag
    if formattag == waveformatid["WAVE_FORMAT_EXTENSIBLE"]:
        if not isinstance(fmt, FmtChunkWAVEFORMATEXTENSIBLE):
            raise WAVEFmtUnsupportedError(
                "WAVE_FORMAT_EXTENSIBLE requires a WAVEFORMATEXTENSIBLE fmt chunk"
            )
        sf = str(fmt.subformat)
        if sf == _KSDATAFORMAT_SUBTYPE_PCM:
            formattag = waveformatid["WAVE_FORMAT_PCM"]
        elif sf == _KSDATAFORMAT_SUBTYPE_IEEE_FLOAT:
            formattag = waveformatid["WAVE_FORMAT_IEEE_FLOAT"]
        else:
            raise WAVEFmtUnsupportedError(f"Unsupported EXTENSIBLE subformat: {sf}")
    if isinstance(fmt, FmtChunkWAVEFORMATEXTENSIBLE) and (
        fmt.validbitspersample != fmt.nbitspersample
    ):
        # Do not let fallback decoding silently choose another convention.
        raise ValueError(
            "WAVE valid bits differing from container width are not supported: "
            f"{fmt.validbitspersample} valid bits in {fmt.nbitspersample} bits"
        )
    nbitspersample = fmt.nbitspersample
    if formattag == waveformatid["WAVE_FORMAT_PCM"]:
        match nbitspersample:
            case 8:
                return np.dtype("<u1"), False
            case 16:
                return np.dtype("<i2"), False
            case 24:
                return np.dtype("<i4"), True
            case 32:
                return np.dtype("<i4"), False
            case _:
                raise ValueError(f"Unsupported PCM bit depth: {nbitspersample}")
    elif formattag == waveformatid["WAVE_FORMAT_IEEE_FLOAT"]:
        match nbitspersample:
            case 32:
                return np.dtype("<f4"), False
            case 64:
                return np.dtype("<f8"), False
            case _:
                raise ValueError(f"Unsupported IEEE float bit depth: {nbitspersample}")
    else:
        raise WAVEFmtUnsupportedError(f"Unsupported format tag: {formattag:#06x}")


def _int24_to_int32(raw: np.ndarray) -> np.ndarray:
    """Sign-extend packed little-endian 24-bit samples (uint8 bytes) to int32."""
    out = np.empty(raw.size // 3 * 4, dtype=np.uint8)
    out[0::4] = raw[0::3]
    out[1::4] = raw[1::3]
    out[2::4] = raw[2::3]
    out[3::4] = np.where(raw[2::3] >= 0x80, np.uint8(0xFF), np.uint8(0x00))
    return out.view("<i4")


class NativePCMReader:
    """
    Reader for a block of uncompressed PCM or IEEE-float frames.

    The block is typically the body of a RIFF/WAVE ``data`` chunk, but any
    headerless range of a file or bytes object works. The file is opened for
    the duration of each read only, so a recording made of thousands of files
    does not hold thousands of file handles.

    Parameters
    ----------
    source :
        File path, or a bytes object holding the file's content.
    offset :
        Byte position of the first frame.
    size :
        Size of the block of frames in bytes. A trailing partial frame is
        ignored.
    sampledtype :
        Dtype of the stored samples, as returned by
        ``_resolve_nativesampleformat``; ``int32`` for 24-bit PCM.
    is_int24 :
        Whether samples are stored as packed 24-bit integers.
    nchannels :
        Number of interleaved channels.
    samplerate :
        Sample rate stated by the file.
    dtype :
        ``"native"`` retains decoded codes; ``"auto"`` selects an exact
        floating representation. Explicit ``"float32"`` or ``"float64"``
        selects full-scale-relative amplitude, permitting precision reduction.
    """

    def __init__(
        self,
        source: str | Path | bytes,
        *,
        offset: int,
        size: int,
        sampledtype: np.dtype,
        is_int24: bool,
        nchannels: int,
        samplerate: int,
        dtype: str = "native",
    ) -> None:
        validate_dtype(dtype)
        self._source = source
        self._offset = offset
        self._sampledtype = np.dtype(sampledtype)
        self._is_int24 = is_int24
        self._samplesize = 3 if is_int24 else self._sampledtype.itemsize
        self._framesize = nchannels * self._samplesize
        self._nframes = size // self._framesize
        self._nchannels = nchannels
        self._samplerate = samplerate
        self._source_format = SampleFormat(
            "float" if self._sampledtype.kind == "f" else "pcm",
            24 if is_int24 else self._sampledtype.itemsize * 8,
            self._sampledtype.kind == "u",
        )
        self._dtype = self._source_format.output_dtype(dtype)
        self._encoding = _native_encodingstring(self._sampledtype, is_int24)
        # Samples that are returned as stored need no decoding to speak of;
        # pipelining such reads did not make them faster in measurements.
        self._nothing_to_decode = not is_int24 and self._dtype == np.dtype(
            self._sampledtype.newbyteorder("=")
        )

    @property
    def samplerate(self) -> int:
        """Sample rate in frames/sec as stated by the file."""
        return self._samplerate

    @property
    def nframes(self) -> int:
        """Total number of sample frames."""
        return self._nframes

    @property
    def nchannels(self) -> int:
        """Number of channels."""
        return self._nchannels

    @property
    def samplesize(self) -> int:
        """Size of one stored sample in bytes."""
        return self._samplesize

    @property
    def dtype(self) -> np.dtype:
        """Dtype of the arrays that :meth:`read` returns."""
        return self._dtype

    @property
    def source_format(self) -> SampleFormat:
        return self._source_format

    @property
    def encoding(self) -> str:
        """Audio encoding string, e.g. ``"WAVE/PCM_24"``."""
        return self._encoding

    def close(self) -> None:
        pass

    def _read_bytes(self, start: int, nbytes: int) -> np.ndarray:
        """Return ``nbytes`` bytes from ``start`` as an owned uint8 array."""
        if isinstance(self._source, bytes):
            raw = np.frombuffer(self._source, np.uint8, count=nbytes, offset=start)
            return raw.copy()
        with open(self._source, "rb") as f:
            f.seek(start)
            raw = np.fromfile(f, dtype=np.uint8, count=nbytes)
        if raw.size != nbytes:
            raise EOFError(
                f"could not read {nbytes:,} bytes at position {start:,} "
                f"from {self._source}"
            )
        return raw

    def read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        """Return frames ``[start, stop)`` as an owned ``(stop - start, n)`` array.

        A large read from a file that needs decoding (24-bit samples, or a
        dtype other than the stored one) is pipelined: read in chunks in this
        thread and decoded in a pool of threads (see
        :func:`sound.set_read_threads`). The result is the same either way.
        """
        nframes = stop - start
        position = self._offset + start * self._framesize
        source = self._source
        nbytes = nframes * self._framesize
        if (
            isinstance(source, bytes)
            or self._nothing_to_decode
            or (pipeline := _pipeline.plan(nbytes)) is None
        ):
            return self._decode(self._read_bytes(position, nbytes), nframes, channels)
        pool, threads, chunk_bytes = pipeline
        width = self._nchannels if channels is None else len(channels)
        out = np.empty((nframes, width), dtype=self._dtype)
        _pipeline.pipelined_read(
            source,
            position,
            nframes,
            self._framesize,
            out,
            lambda raw, n: self._decode(raw, n, channels),
            pool,
            threads,
            chunk_bytes,
        )
        return out

    def _decode(
        self, raw: np.ndarray, nframes: int, channels: list[int] | None
    ) -> np.ndarray:
        """Turn ``nframes`` frames of raw bytes into samples of ``dtype``.

        May return a view of ``raw``.
        """
        if self._is_int24:
            samples = _int24_to_int32(raw)
        else:
            samples = raw.view(self._sampledtype)
        frames = samples.reshape(nframes, self._nchannels)
        if channels is not None:
            frames = frames[:, channels]
        frames = frames.astype(frames.dtype.newbyteorder("="), copy=False)
        return convert_samples(frames, self._source_format, self._dtype)

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__}: "
            f"{self._nframes} frames, "
            f"{self._nchannels} channels, "
            f"{self._encoding}>"
        )
