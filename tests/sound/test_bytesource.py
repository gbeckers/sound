"""ByteSource implementations, and RIFF parsing from a real file.

Replaces the tests for the former mmap-backed ``RIFFWAVEFile`` reader. Reading
samples from files is covered in ``test_datachunk.py`` and ``test_audiofile.py``.
"""

import pytest
from conftest import ramp, wav_bytes

from sound.audiofile._bytesource import (
    BytesBufferSource,
    ByteSource,
    MMapBufferSource,
    make_source,
)
from sound.audiofile._riffwave import RIFFWAVEMetaData

CONTENT = bytes(range(200))


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "content.bin"
    p.write_bytes(CONTENT)
    return p


@pytest.fixture(params=["mmap", "bytes"])
def source(request, path):
    with make_source(path if request.param == "mmap" else CONTENT) as src:
        yield src


def test_make_source_picks_the_implementation(path):
    with make_source(path) as from_path, make_source(str(path)) as from_str:
        assert isinstance(from_path, MMapBufferSource)
        assert isinstance(from_str, MMapBufferSource)
    assert isinstance(make_source(CONTENT), BytesBufferSource)
    with pytest.raises(TypeError, match="Unsupported source type"):
        make_source(123)


def test_sources_follow_the_protocol(source):
    assert isinstance(source, ByteSource)
    assert source.size == 200


def test_view_gives_the_content_without_copying(source):
    view = source.view()
    assert isinstance(view, memoryview)
    assert bytes(view[10:14]) == CONTENT[10:14]
    assert len(view) == 200


def test_read_returns_a_copy(source):
    assert source.read(0, 4) == CONTENT[:4]
    assert source.read(196, 4) == CONTENT[196:]
    assert isinstance(source.read(50, 10), bytes)


def test_read_past_the_end_raises(source):
    with pytest.raises(EOFError, match="Could not read 10 bytes"):
        source.read(195, 10)


def test_mmap_source_can_be_read_repeatedly_then_closed(path):
    src = MMapBufferSource(path)
    assert [src.read(i, 2) for i in (0, 100, 0)] == [
        CONTENT[0:2],
        CONTENT[100:102],
        CONTENT[0:2],
    ]
    src.close()
    with pytest.raises(ValueError):
        src.view()[0]


def test_riff_metadata_from_a_file_matches_from_bytes(tmp_path):
    content = wav_bytes(ramp(16, 2), 44100)
    wav = tmp_path / "test.wav"
    wav.write_bytes(content)
    from_file, from_bytes = RIFFWAVEMetaData(wav), RIFFWAVEMetaData(content)
    assert from_file.chunkpositions == from_bytes.chunkpositions
    assert from_file.fmt.nchannels == 2 and from_file.fmt.samplerate == 44100
    data = from_file.chunkindex["data"][0]
    assert data.bodysize == 16 * 2 * 2
    assert from_file.read_bytes(data.bodyoffset, 4) == ramp(1, 2).tobytes()
    with from_file.view_databody() as body:
        assert bytes(body) == ramp(16, 2).tobytes()
    wav.unlink()  # nothing was left open
