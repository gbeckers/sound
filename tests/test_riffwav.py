import struct

import numpy as np
import pytest

from sound.audiofile._riffwave import ChunkInfo, RIFFWAVEError, RIFFWAVEMetaData

# TODO
# read from file


def _pcm_wav_bytes(nframes: int = 11025, samplerate: int = 44100, nchannels: int = 1):
    """Write a PCMWAVEFORMAT (size-24 fmt) WAVE with int16 samples. Includes 'fmt ' chunk,
    'data' chunk, and two 'test' chunks, which is allowed in RIFF format."""
    samples = np.zeros(nframes, dtype="<i2")
    body = samples.tobytes()
    bps = 2
    blocksize = nchannels * bps
    fmt = struct.pack(
        "<HHIIHH",
        1,  # WAVE_FORMAT_PCM
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        16,  # nbitspersample
    )
    fmt_chunk = struct.pack("<4sI", b"fmt ", len(fmt)) + fmt
    data_chunk = struct.pack("<4sI", b"data", len(body)) + body
    test = bytes("ABCDEFGHIJKLMNOP", encoding="ascii")
    test_chunk = struct.pack("<4sI", b"test", len(test)) + test
    riff_body = fmt_chunk + test_chunk + data_chunk + test_chunk
    return struct.pack("<4sI4s", b"RIFF", len(riff_body) + 4, b"WAVE") + riff_body


class TestRIFFWAVEStructure:
    b = _pcm_wav_bytes(nframes=10, samplerate=44100, nchannels=1)
    rw = RIFFWAVEMetaData(b)

    def test_correct_rifftype(self):
        assert self.rw._rifftype == "RIFF"

    def test_chunkindex(self):
        assert len(self.rw.chunkindex) == 3
        assert "fmt" in self.rw.chunkindex
        assert "data" in self.rw.chunkindex
        assert "test" in self.rw.chunkindex
        assert isinstance(self.rw.chunkindex["fmt"], list)
        assert isinstance(self.rw.chunkindex["data"], list)
        assert isinstance(self.rw.chunkindex["test"], list)
        assert len(self.rw.chunkindex["fmt"]) == 1
        assert len(self.rw.chunkindex["data"]) == 1
        assert len(self.rw.chunkindex["test"]) == 2
        assert isinstance(self.rw.chunkindex["data"][0], ChunkInfo)

    def test_chunkpositions(self):
        assert len(self.rw.chunkpositions) == 4
        assert self.rw.chunkpositions[0][0] == "fmt"
        assert self.rw.chunkpositions[1][0] == "test"
        assert self.rw.chunkpositions[2][0] == "data"
        assert self.rw.chunkpositions[3][0] == "test"
        assert self.rw.chunkpositions[3][2] == 24


class TestIncorrectRIFFWAVStructure:
    b = _pcm_wav_bytes(nframes=1, samplerate=44100, nchannels=1)

    def test_incorrect_fourcc(self):
        ba = bytearray(self.b)
        ba[0] = 88  # XIFF instead of RIFF
        with pytest.raises(RIFFWAVEError, match="Unsupported RIFF type"):
            RIFFWAVEMetaData(bytes(ba))

    def test_nonascii_fourcc(self):
        ba = bytearray(self.b)
        ba[0] = 255  # cannot be decoded to ascii
        with pytest.raises(RIFFWAVEError, match="Invalid RIFF/WAVE header"):
            RIFFWAVEMetaData(bytes(ba))

    def test_too_short_header(self):
        with pytest.raises(RIFFWAVEError, match="Invalid RIFF/WAVE header"):
            RIFFWAVEMetaData(self.b[:11])

    def test_non_riffwav(self):
        ba = bytearray(self.b)
        ba[9] = 88
        with pytest.raises(RIFFWAVEError, match="Unsupported RIFF form type"):
            RIFFWAVEMetaData(bytes(ba))


class TestRIFFWAVFormat:
    b = _pcm_wav_bytes(nframes=10, samplerate=44100, nchannels=1)
    rw = RIFFWAVEMetaData(b)

    def test_has_fmt_chunk_property(self):
        assert hasattr(self.rw, "fmt")

    def test_fmt_has_requiredfields(self):
        assert isinstance(self.rw.fmt.formattag, int)
        assert isinstance(self.rw.fmt.nchannels, int)
        assert isinstance(self.rw.fmt.samplerate, int)
        assert isinstance(self.rw.fmt.nbitspersample, int)
