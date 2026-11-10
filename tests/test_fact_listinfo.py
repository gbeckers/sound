"""Tests for FactChunk and ListInfoChunk."""

import struct

from sound.audiofile._riffwave import RIFFWAVEMetaData
from sound.audiofile._wavemetadatachunks import FactChunk, ListInfoChunk

# ---------------------------------------------------------------------------
# WAVE file builders
# ---------------------------------------------------------------------------


def _make_wave(*chunks: bytes) -> bytes:
    body = b"WAVE" + b"".join(chunks)
    return struct.pack("<4sI", b"RIFF", len(body)) + body


def _chunk(fourcc: bytes, body: bytes) -> bytes:
    data = struct.pack("<4sI", fourcc, len(body)) + body
    if len(body) % 2:
        data += b"\x00"
    return data


def _fmt_pcm(nchannels=1, samplerate=44100, nbitspersample=16) -> bytes:
    bps = nbitspersample // 8
    blocksize = nchannels * bps
    body = struct.pack(
        "<HHIIHH",
        1,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
    )
    return _chunk(b"fmt ", body)


def _fact_chunk(samplecount: int) -> bytes:
    return _chunk(b"fact", struct.pack("<I", samplecount))


def _info_subchunk(fourcc: bytes, text: str) -> bytes:
    encoded = text.encode("latin-1") + b"\x00"
    data = struct.pack("<4sI", fourcc, len(encoded)) + encoded
    if len(encoded) % 2:
        data += b"\x00"
    return data


def _list_info_chunk(*items: tuple) -> bytes:
    """Build a LIST-INFO chunk from (fourcc_bytes, text) pairs."""
    body = b"INFO"
    for fourcc, text in items:
        body += _info_subchunk(fourcc, text)
    return _chunk(b"LIST", body)


def _data_chunk(nframes=4, nchannels=1) -> bytes:
    return _chunk(b"data", bytes(nframes * nchannels * 2))


def _open(wave_bytes: bytes, chunkid: str):
    return RIFFWAVEMetaData(wave_bytes).get_metadatachunk(chunkid)


# ---------------------------------------------------------------------------
# FactChunk
# ---------------------------------------------------------------------------


class TestFactChunk:
    def test_samplecount(self):
        wave = _make_wave(_fmt_pcm(), _fact_chunk(88200), _data_chunk())
        chunk = _open(wave, "fact")
        assert isinstance(chunk, FactChunk)
        assert chunk.samplecount == 88200

    def test_samplecount_zero(self):
        wave = _make_wave(_fmt_pcm(), _fact_chunk(0), _data_chunk())
        assert _open(wave, "fact").samplecount == 0

    def test_samplecount_large(self):
        large = 2**32 - 1  # max uint32
        wave = _make_wave(_fmt_pcm(), _fact_chunk(large), _data_chunk())
        assert _open(wave, "fact").samplecount == large

    def test_repr(self):
        wave = _make_wave(_fmt_pcm(), _fact_chunk(1024), _data_chunk())
        assert "1024" in repr(_open(wave, "fact"))

    def test_to_dict(self):
        wave = _make_wave(_fmt_pcm(), _fact_chunk(512), _data_chunk())
        d = _open(wave, "fact").to_dict()
        assert d["samplecount"] == 512


# ---------------------------------------------------------------------------
# ListInfoChunk
# ---------------------------------------------------------------------------


class TestListInfoChunk:
    def _wave(self, *items):
        return _make_wave(_fmt_pcm(), _list_info_chunk(*items), _data_chunk())

    def test_single_entry(self):
        wave = self._wave((b"INAM", "Dawn chorus"))
        chunk = _open(wave, "LIST-INFO")
        assert isinstance(chunk, ListInfoChunk)
        assert chunk.info["INAM"] == "Dawn chorus"

    def test_multiple_entries(self):
        wave = self._wave(
            (b"INAM", "Track 1"),
            (b"IART", "Field recorder"),
            (b"ICMT", "Recorded at sunrise"),
        )
        info = _open(wave, "LIST-INFO").info
        assert info["INAM"] == "Track 1"
        assert info["IART"] == "Field recorder"
        assert info["ICMT"] == "Recorded at sunrise"

    def test_empty_info(self):
        wave = _make_wave(_fmt_pcm(), _list_info_chunk(), _data_chunk())
        assert _open(wave, "LIST-INFO").info == {}

    def test_odd_length_value(self):
        # "abc" encodes to 3 bytes + null = 4 bytes (even), no padding needed
        # "ab" encodes to 2 bytes + null = 3 bytes (odd), needs 1 pad byte
        wave = self._wave((b"ICMT", "ab"))
        assert _open(wave, "LIST-INFO").info["ICMT"] == "ab"

    def test_null_stripped_from_value(self):
        wave = self._wave((b"INAM", "hello"))
        assert _open(wave, "LIST-INFO").info["INAM"] == "hello"

    def test_latin1_value(self):
        # é is 0xE9 in latin-1
        wave = self._wave((b"INAM", "caf\xe9"))
        assert _open(wave, "LIST-INFO").info["INAM"] == "caf\xe9"

    def test_repr(self):
        wave = self._wave((b"INAM", "x"), (b"IART", "y"))
        assert "2" in repr(_open(wave, "LIST-INFO"))

    def test_str_contains_keys_and_values(self):
        wave = self._wave((b"INAM", "Dawn"), (b"ICRD", "2024-05-01"))
        s = str(_open(wave, "LIST-INFO"))
        assert "INAM" in s
        assert "Dawn" in s
        assert "ICRD" in s

    def test_to_dict(self):
        wave = self._wave((b"INAM", "Test"))
        d = _open(wave, "LIST-INFO").to_dict()
        assert d["info"] == {"INAM": "Test"}
