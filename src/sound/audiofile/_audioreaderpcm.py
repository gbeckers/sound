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

from . import _pipeline
from ._waveformat import waveformatid
from ._wavemetadatachunks import FmtChunk, FmtChunkWAVEFORMATEXTENSIBLE

VALID_DTYPES = ("float32", "float64", "int16", "int32", "native")


def validate_dtype(dtype: str) -> None:
    """Raise ``ValueError`` if ``dtype`` is not one of :data:`VALID_DTYPES`."""
    if dtype not in VALID_DTYPES:
        raise ValueError(f"dtype must be one of {VALID_DTYPES}, got {dtype!r}")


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


def _convert_native_dtype(
    arr: np.ndarray, is_int24: bool, target: np.dtype
) -> np.ndarray:
    """
    Convert a natively-decoded sample array to `target` numpy dtype.

    Source dtypes correspond to native WAVE codecs as produced by
    `uint8` (PCM_U8), `int16` (PCM_16), `int32` (PCM_24
    sign-extended in the low 24 bits when `is_int24`,
    otherwise PCM_32), `float32` (FLOAT), `float64` (DOUBLE).

    Normalization of integer dtypes matches libsndfile so the native
    and sndfile backends produce equivalent values for the same file:
    float outputs lie in [-1, 1]; int outputs occupy the high bits
    of the target type. The one deliberate difference: float samples read
    as integers are scaled to the full integer range here, where libsndfile
    by default truncates them to -1, 0 or 1 (see :func:`_float_to_int`).
    """
    src = arr.dtype
    target = np.dtype(target)
    # No-op when source already matches and the int32 isn't a PCM_24 we'd
    # be expected to renormalize. (PCM_24 → "native" int32 keeps as-is;
    # PCM_24 → "int32" shifts up — handled below.)
    if src == target and not (is_int24 and target == np.int32):
        return arr
    if target == np.float32 or target == np.float64:
        if src == np.uint8:
            return (arr.astype(target) - 128.0) * (1.0 / 128.0)
        if src == np.int16:
            return arr.astype(target) * (1.0 / 32768.0)
        if src == np.int32:
            scale = 1.0 / 8388608.0 if is_int24 else 1.0 / 2147483648.0
            return arr.astype(target) * scale
        return arr.astype(target)
    if target == np.int16:
        if src == np.uint8:
            return ((arr.astype(np.int16) - 128) << 8).astype(np.int16)
        if src == np.int32:
            shift = 8 if is_int24 else 16
            return (arr >> shift).astype(np.int16)
        if src == np.float32 or src == np.float64:
            return _float_to_int(arr, np.dtype(np.int16))
        return arr.astype(np.int16)
    if target == np.int32:
        if src == np.uint8:
            return ((arr.astype(np.int32) - 128) << 24).astype(np.int32)
        if src == np.int16:
            return (arr.astype(np.int32) << 16).astype(np.int32)
        if src == np.int32:
            # is_int24: shift the 24-bit value into the high bits (libsndfile
            # convention) so the int32 range matches what soundfile would give.
            return (arr << 8).astype(np.int32)
        if src == np.float32 or src == np.float64:
            return _float_to_int(arr, np.dtype(np.int32))
    raise ValueError(f"unsupported conversion: {src} -> {target}")


def _float_to_int(arr: np.ndarray, target: np.dtype) -> np.ndarray:
    """Scale float samples to the full range of ``target`` (int16 or int32).

    Full scale (1.0) becomes the largest integer, ``2**15 - 1`` or
    ``2**31 - 1``, and each sample is rounded to the nearest integer, ties
    to even. Values beyond full scale, which floating point recordings can
    hold, are cut off at the ends of the range; NaN becomes 0.

    The arithmetic is done in the dtype of ``arr``. float32 cannot hold
    ``2**31 - 1``: its largest value below ``2**31`` is ``2**31 - 128``, so
    that is where float32 samples read as int32 are cut off. The 24 bits
    of precision of float32 do not reach the steps that this loses.
    """
    info = np.iinfo(target)
    floattype = arr.dtype.type
    top = floattype(info.max)
    if int(top) > info.max:  # rounded up past the range: step back one
        top = np.nextafter(top, floattype(0))
    scaled = arr * floattype(info.max)
    np.copyto(scaled, 0, where=np.isnan(scaled))  # infinities are cut off below
    np.rint(scaled, out=scaled)
    np.clip(scaled, floattype(info.min), top, out=scaled)
    return scaled.astype(target)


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
                raise WAVEFmtUnsupportedError(
                    f"Unsupported PCM bit depth: {nbitspersample}"
                )
    elif formattag == waveformatid["WAVE_FORMAT_IEEE_FLOAT"]:
        match nbitspersample:
            case 32:
                return np.dtype("<f4"), False
            case 64:
                return np.dtype("<f8"), False
            case _:
                raise WAVEFmtUnsupportedError(
                    f"Unsupported IEEE float bit depth: {nbitspersample}"
                )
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
        Dtype of the arrays that :meth:`read` returns: ``"native"`` (as
        stored; 24-bit PCM sign-extended into int32), or one of
        ``"float32"``, ``"float64"``, ``"int16"``, ``"int32"``, normalized the
        way libsndfile does it.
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
        self._convert = dtype != "native"
        self._dtype = (
            np.dtype(dtype)
            if self._convert
            else np.dtype(self._sampledtype.newbyteorder("="))
        )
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
        if not self._convert:
            return frames
        return _convert_native_dtype(frames, self._is_int24, self._dtype)

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__}: "
            f"{self._nframes} frames, "
            f"{self._nchannels} channels, "
            f"{self._encoding}>"
        )
