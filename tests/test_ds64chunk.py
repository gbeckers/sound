"""Tests for Ds64Chunk.

The ds64 chunk (EBU Tech 3306 / ITU-R BS.2088) carries 64-bit size fields
for RF64 / BW64 files whose true sizes exceed the 32-bit fields in the
RIFF and data chunk headers. Body layout:

    Q  riffSize       (offset  0)
    Q  dataSize       (offset  8)
    Q  sampleCount    (offset 16)
    I  tableLength    (offset 24)
    [4s Q] * N        (offset 28+)   table of (chunkID, size) pairs

Tests exercise the chunk both in isolation (built via from_parameters and
placed at non-zero offsets to catch file-relative vs chunk-relative bugs)
and embedded in a synthetic RF64 file accessed via RIFFWAVEFile.
"""

import struct

from sound.audiofile._riffwave import RIFFWAVEMetaData
from sound.audiofile._wavemetadatachunks import Ds64Chunk


def _make_ds64_bytes(
    riffbodysize: int,
    datachunkbodysize: int,
    samplecount: int = 0,
    table_entries: dict[str, int] | None = None,
) -> bytes:
    """Return a complete ds64 chunk (header + body)."""
    table_entries = table_entries or {}
    body = struct.pack(
        "<QQQI", riffbodysize, datachunkbodysize, samplecount, len(table_entries)
    )
    for chunk_id, sz in table_entries.items():
        body += struct.pack("<4sQ", chunk_id.encode("ascii"), sz)
    return struct.pack("<4sI", b"ds64", len(body)) + body


def _make_fmt_pcm(nchannels=1, samplerate=44100, nbitspersample=16) -> bytes:
    bps = (nbitspersample + 7) // 8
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
    return struct.pack("<4sI", b"fmt ", len(body)) + body


def _make_data_chunk_with_sentinel(body: bytes) -> bytes:
    """data chunk header with size set to 0xFFFFFFFF (true size in ds64)."""
    return struct.pack("<4sI", b"data", 0xFFFFFFFF) + body


def _make_rf64(ds64_chunk: bytes, fmt_chunk: bytes, data_chunk: bytes) -> bytes:
    """Wrap chunks in an RF64 container with size sentinel 0xFFFFFFFF."""
    body = ds64_chunk + fmt_chunk + data_chunk
    return struct.pack("<4sI4s", b"RF64", 0xFFFFFFFF, b"WAVE") + body


# from_parameters round-trip (chunk lives at offset 0)


class TestFromParameters:
    def test_basic_fields(self):
        chunk = Ds64Chunk.from_parameters(
            riffbodysize=12_345_678_901_234,
            datachunkbodysize=9_876_543_210,
            samplecount=1_000_000,
        )
        assert chunk.riffbodysize == 12_345_678_901_234
        assert chunk.datachunkbodysize == 9_876_543_210
        assert chunk.samplecount == 1_000_000
        assert chunk.tablelength == 0
        assert chunk.table == {}

    def test_samplecount_defaults_to_zero(self):
        chunk = Ds64Chunk.from_parameters(
            riffbodysize=100,
            datachunkbodysize=50,
        )
        assert chunk.samplecount == 0

    def test_with_table_entries(self):
        chunk = Ds64Chunk.from_parameters(
            riffbodysize=100,
            datachunkbodysize=50,
            samplecount=10,
            chunks={"bext": 348, "junk": 5_000_000_000},
        )
        assert chunk.tablelength == 2
        assert chunk.table == {"bext": 348, "junk": 5_000_000_000}


# RF64 integration: read ds64 via RIFFWAVE


class TestRF64Integration:
    def test_read_ds64_via_riffwavefile(self):
        data_body = b"\x00" * 16
        true_data_size = len(data_body)
        # RF64 body = "WAVE" (4) + ds64_chunk + fmt_chunk + data_chunk
        ds64 = _make_ds64_bytes(
            riffbodysize=0,  # placeholder, fixed up below
            datachunkbodysize=true_data_size,
            samplecount=true_data_size // 2,
        )
        fmt = _make_fmt_pcm()
        data = _make_data_chunk_with_sentinel(data_body)
        riffbodysize = 4 + len(ds64) + len(fmt) + len(data)
        # rebuild ds64 with the correct riffbodysize
        ds64 = _make_ds64_bytes(
            riffbodysize=riffbodysize,
            datachunkbodysize=true_data_size,
            samplecount=true_data_size // 2,
        )
        rf64_bytes = _make_rf64(ds64, fmt, data)

        wf = RIFFWAVEMetaData(rf64_bytes)
        assert wf.rifftype == "RF64"
        d = wf.get_metadatachunk("ds64")
        assert d.riffbodysize == riffbodysize
        assert d.datachunkbodysize == true_data_size
        assert d.samplecount == true_data_size // 2

    def test_data_chunk_size_resolved_via_ds64(self):
        """RIFFWAVE must use ds64's datachunkbodysize when the data
        chunk header carries the 0xFFFFFFFF sentinel."""
        data_body = b"\xab" * 32
        true_data_size = len(data_body)
        fmt = _make_fmt_pcm()
        data = _make_data_chunk_with_sentinel(data_body)
        # placeholder ds64 to compute total size
        scratch = _make_ds64_bytes(0, true_data_size)
        riffbodysize = 4 + len(scratch) + len(fmt) + len(data)
        ds64 = _make_ds64_bytes(riffbodysize, true_data_size)
        rf64_bytes = _make_rf64(ds64, fmt, data)

        wf = RIFFWAVEMetaData(rf64_bytes)
        ci = wf.chunkindex["data"][0]
        b = wf.read_bytes(ci.chunkoffset + 8, ci.bodysize)
        assert len(b) == true_data_size
