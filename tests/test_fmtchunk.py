"""Tests for the fmt chunk hierarchy: WAVEFORMAT, PCMWAVEFORMAT, WAVEFORMATEX,
WAVEFORMATEXTENSIBLE, and the FmtChunkDispatcher routing."""

import struct
import uuid

from sound.audiofile._riffwave import RIFFWAVEMetaData
from sound.audiofile._wavemetadatachunks import (
    FmtChunkPCMWAVEFORMAT,
    FmtChunkWAVEFORMAT,
    FmtChunkWAVEFORMATEX,
    FmtChunkWAVEFORMATEXTENSIBLE,
)

# WAVE file builders


def _wave(fmt_body: bytes, data_body: bytes = b"\x00" * 8) -> bytes:
    fmt_chunk = struct.pack("<4sI", b"fmt ", len(fmt_body)) + fmt_body
    data_chunk = struct.pack("<4sI", b"data", len(data_body)) + data_body
    body = b"WAVE" + fmt_chunk + data_chunk
    return struct.pack("<4sI", b"RIFF", len(body)) + body


def _fmt_waveformat(
    nchannels: int, samplerate: int, blocksize: int, formattag: int = 1
) -> bytes:
    """14-byte WAVEFORMAT body (no nbitspersample field)."""
    avgbyterate = samplerate * blocksize
    return struct.pack(
        "<HHIIH", formattag, nchannels, samplerate, avgbyterate, blocksize
    )


def _fmt_pcmwaveformat(nchannels: int, samplerate: int, nbitspersample: int) -> bytes:
    """16-byte PCMWAVEFORMAT body."""
    bps = (nbitspersample + 7) // 8
    blocksize = nchannels * bps
    return struct.pack(
        "<HHIIHH",
        1,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
    )


def _fmt_waveformatex(
    nchannels: int, samplerate: int, nbitspersample: int, formattag: int = 1
) -> bytes:
    """18-byte WAVEFORMATEX body (cbSize=0)."""
    bps = (nbitspersample + 7) // 8
    blocksize = nchannels * bps
    return struct.pack(
        "<HHIIHHH",
        formattag,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
        0,
    )


def _fmt_waveformatextensible(
    nchannels: int, samplerate: int, nbitspersample: int
) -> bytes:
    """40-byte WAVEFORMATEXTENSIBLE body (PCM subformat)."""
    bps = (nbitspersample + 7) // 8
    blocksize = nchannels * bps
    subformat = uuid.UUID("00000001-0000-0010-8000-00aa00389b71")
    return struct.pack(
        "<HHIIHHHHI16s",
        0xFFFE,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
        22,  # cbSize
        nbitspersample,  # validbitspersample
        0,  # channelmask
        subformat.bytes_le,
    )


def _open_fmt(wave_bytes: bytes):
    return RIFFWAVEMetaData(wave_bytes).get_metadatachunk("fmt")


# FmtChunkWAVEFORMAT — 14-byte body, nbitspersample derived


class TestFmtChunkWAVEFORMAT:
    def test_dispatcher_routes_correctly(self):
        body = _fmt_waveformat(1, 44100, 2)
        assert len(body) == 14
        fmt = _open_fmt(_wave(body))
        assert isinstance(fmt, FmtChunkWAVEFORMAT)

    def test_not_subclass(self):
        body = _fmt_waveformat(1, 44100, 2)
        fmt = _open_fmt(_wave(body))
        assert type(fmt) is FmtChunkWAVEFORMAT

    def test_formattag(self):
        body = _fmt_waveformat(1, 44100, 2, formattag=1)
        assert _open_fmt(_wave(body)).formattag == 1

    def test_nchannels(self):
        assert _open_fmt(_wave(_fmt_waveformat(2, 44100, 4))).nchannels == 2

    def test_samplerate(self):
        assert _open_fmt(_wave(_fmt_waveformat(1, 48000, 2))).samplerate == 48000

    def test_blocksize(self):
        assert _open_fmt(_wave(_fmt_waveformat(1, 44100, 2))).blocksize == 2

    # nbitspersample derivation — the core of the fix
    def test_nbitspersample_mono_16(self):
        # blocksize=2, nchannels=1 → (2//1)*8 = 16
        fmt = _open_fmt(_wave(_fmt_waveformat(1, 44100, 2)))
        assert fmt.nbitspersample == 16

    def test_nbitspersample_stereo_16(self):
        # blocksize=4, nchannels=2 → (4//2)*8 = 16
        fmt = _open_fmt(_wave(_fmt_waveformat(2, 44100, 4)))
        assert fmt.nbitspersample == 16

    def test_nbitspersample_mono_8(self):
        fmt = _open_fmt(_wave(_fmt_waveformat(1, 22050, 1)))
        assert fmt.nbitspersample == 8

    def test_nbitspersample_mono_24(self):
        fmt = _open_fmt(_wave(_fmt_waveformat(1, 44100, 3)))
        assert fmt.nbitspersample == 24

    def test_nbitspersample_mono_32(self):
        fmt = _open_fmt(_wave(_fmt_waveformat(1, 44100, 4)))
        assert fmt.nbitspersample == 32

    def test_nbitspersample_zero_channels(self):
        # Pathological case: nchannels=0 must not divide by zero
        body = _fmt_waveformat(0, 44100, 0)
        fmt = _open_fmt(_wave(body))
        assert fmt.nbitspersample == 0

    def test_nbitspersample_in_fields(self):
        fmt = _open_fmt(_wave(_fmt_waveformat(1, 44100, 2)))
        assert "nbitspersample" in fmt._fields

    def test_to_dict_includes_nbitspersample(self):
        fmt = _open_fmt(_wave(_fmt_waveformat(1, 44100, 2)))
        assert "nbitspersample" in fmt.to_dict()


# FmtChunkPCMWAVEFORMAT — 16-byte body, explicit nbitspersample


class TestFmtChunkPCMWAVEFORMAT:
    def test_dispatcher_routes_correctly(self):
        body = _fmt_pcmwaveformat(1, 44100, 16)
        assert len(body) == 16
        fmt = _open_fmt(_wave(body))
        assert isinstance(fmt, FmtChunkPCMWAVEFORMAT)
        assert not isinstance(fmt, FmtChunkWAVEFORMATEX)

    def test_nbitspersample_explicit(self):
        assert _open_fmt(_wave(_fmt_pcmwaveformat(1, 44100, 24))).nbitspersample == 24

    def test_nbitspersample_zero(self):
        body = struct.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 0)
        assert _open_fmt(_wave(body)).nbitspersample == 0


# FmtChunkWAVEFORMATEX — 18-byte body


class TestFmtChunkWAVEFORMATEX:
    def test_dispatcher_routes_correctly(self):
        body = _fmt_waveformatex(1, 44100, 16)
        assert len(body) == 18
        fmt = _open_fmt(_wave(body))
        assert isinstance(fmt, FmtChunkWAVEFORMATEX)
        assert not isinstance(fmt, FmtChunkWAVEFORMATEXTENSIBLE)

    def test_extensionsize(self):
        assert _open_fmt(_wave(_fmt_waveformatex(1, 44100, 16))).extensionsize == 0

    def test_nbitspersample(self):
        assert _open_fmt(_wave(_fmt_waveformatex(1, 44100, 32))).nbitspersample == 32


# FmtChunkWAVEFORMATEXTENSIBLE — 40-byte body


class TestFmtChunkWAVEFORMATEXTENSIBLE:
    def test_dispatcher_routes_correctly(self):
        body = _fmt_waveformatextensible(2, 48000, 24)
        assert len(body) == 40
        fmt = _open_fmt(_wave(body))
        assert isinstance(fmt, FmtChunkWAVEFORMATEXTENSIBLE)

    def test_validbitspersample(self):
        fmt = _open_fmt(_wave(_fmt_waveformatextensible(1, 44100, 24)))
        assert fmt.validbitspersample == 24

    def test_subformat_pcm(self):
        fmt = _open_fmt(_wave(_fmt_waveformatextensible(1, 44100, 16)))
        expected = uuid.UUID("00000001-0000-0010-8000-00aa00389b71")
        assert fmt.subformat == expected
