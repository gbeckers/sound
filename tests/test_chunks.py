"""Tests for PEAKChunk, CueChunk/CuePoint, OlymChunk, and iXMLChunk."""

import datetime
import struct

import pytest

from sound.audiofile._riffwave import RIFFWAVEMetaData
from sound.audiofile._wavemetadatachunks import (
    CueChunk,
    CuePoint,
    MalformedChunkError,
    OlymChunk,
    PEAKChunk,
    iXMLChunk,
)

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


def _fmt_pcm() -> bytes:
    body = struct.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 16)
    return _chunk(b"fmt ", body)


def _data_chunk() -> bytes:
    return _chunk(b"data", bytes(8))


def _open(wave_bytes: bytes, chunkid: str):
    return RIFFWAVEMetaData(wave_bytes).get_metadatachunk(chunkid)


# ---------------------------------------------------------------------------
# PEAKChunk helpers
# ---------------------------------------------------------------------------


def _peak_body(
    version: int, timestamp: int, channels: list[tuple[float, int]]
) -> bytes:
    """channels: list of (peak_value, frame_number) per channel."""
    body = struct.pack("<II", version, timestamp)
    for value, frame in channels:
        body += struct.pack("<fI", value, frame)
    return body


def _peak_wave(version=1, timestamp=1234567890, channels=None) -> bytes:
    if channels is None:
        channels = [(0.9, 1000)]
    return _make_wave(
        _fmt_pcm(),
        _chunk(b"PEAK", _peak_body(version, timestamp, channels)),
        _data_chunk(),
    )


# ---------------------------------------------------------------------------
# CueChunk helpers
# ---------------------------------------------------------------------------

_CUE_POINT_FMT = "<II4sIII"


def _cue_point_bytes(
    name: int,
    position: int,
    fcc: bytes = b"data",
    chunk_start: int = 0,
    block_start: int = 0,
    sample_offset: int = 0,
) -> bytes:
    return struct.pack(
        _CUE_POINT_FMT, name, position, fcc, chunk_start, block_start, sample_offset
    )


def _cue_wave(*points: bytes) -> bytes:
    body = struct.pack("<I", len(points)) + b"".join(points)
    return _make_wave(_fmt_pcm(), _chunk(b"cue ", body), _data_chunk())


# ---------------------------------------------------------------------------
# OlymChunk helpers
# ---------------------------------------------------------------------------


def _olym_body(
    model: bytes = b"LS-11\x00\x00\x00\x00\x00\x00\x00\x00\x00",
    filenumber: int = 7,
    datetimeoriginal: bytes = b"230501120000"[:12],
    datetimeend: bytes = b"230501130000"[:12],
    recordingtime: bytes = b"003600",
    duration: int = 3_600_000,
) -> bytes:
    body = bytearray(516)
    body[12:28] = model[:16].ljust(16, b"\x00")
    struct.pack_into("<I", body, 28, filenumber)
    body[38:50] = datetimeoriginal[:12].ljust(12, b"\x00")
    body[50:62] = datetimeend[:12].ljust(12, b"\x00")
    body[62:68] = recordingtime[:6].ljust(6, b"\x00")
    struct.pack_into("<I", body, 512, duration)
    return bytes(body)


def _olym_wave(**kwargs) -> bytes:
    return _make_wave(_fmt_pcm(), _chunk(b"olym", _olym_body(**kwargs)), _data_chunk())


# ---------------------------------------------------------------------------
# iXMLChunk helpers
# ---------------------------------------------------------------------------


def _ixml_wave(xml: str, encoding: str = "utf-8") -> bytes:
    body = xml.encode(encoding)
    return _make_wave(_fmt_pcm(), _chunk(b"iXML", body), _data_chunk())


# ---------------------------------------------------------------------------
# TestPEAKChunk
# ---------------------------------------------------------------------------


class TestPEAKChunk:
    def test_version(self):
        chunk = _open(_peak_wave(version=1), "PEAK")
        assert isinstance(chunk, PEAKChunk)
        assert chunk.version == 1

    def test_timestamp(self):
        chunk = _open(_peak_wave(timestamp=987654321), "PEAK")
        assert chunk.timestamp == 987654321

    def test_mono_positionpeak(self):
        wave = _peak_wave(channels=[(0.75, 512)])
        chunk = _open(wave, "PEAK")
        peaks = chunk.positionpeak
        assert len(peaks) == 1
        assert abs(peaks[0][0] - 0.75) < 1e-6
        assert peaks[0][1] == 512

    def test_stereo_positionpeak(self):
        wave = _peak_wave(channels=[(0.5, 100), (0.9, 200)])
        chunk = _open(wave, "PEAK")
        peaks = chunk.positionpeak
        assert len(peaks) == 2
        assert abs(peaks[0][0] - 0.5) < 1e-6
        assert peaks[0][1] == 100
        assert abs(peaks[1][0] - 0.9) < 1e-6
        assert peaks[1][1] == 200

    def test_repr(self):
        assert "PEAK" in repr(_open(_peak_wave(), "PEAK"))


# ---------------------------------------------------------------------------
# TestCueChunk
# ---------------------------------------------------------------------------


class TestCueChunk:
    def test_empty(self):
        chunk = _open(_cue_wave(), "cue")
        assert isinstance(chunk, CueChunk)
        assert chunk.cuepoints == ()

    def test_single_point_all_fields(self):
        pt = _cue_point_bytes(
            name=1,
            position=4410,
            fcc=b"data",
            chunk_start=0,
            block_start=0,
            sample_offset=4410,
        )
        chunk = _open(_cue_wave(pt), "cue")
        assert len(chunk.cuepoints) == 1
        cp = chunk.cuepoints[0]
        assert isinstance(cp, CuePoint)
        assert cp.id == 1
        assert cp.position == 4410
        assert cp.chunk_id == "data"
        assert cp.chunk_start == 0
        assert cp.block_start == 0
        assert cp.sample_offset == 4410

    def test_multiple_points_ordered(self):
        pts = [
            _cue_point_bytes(name=1, position=1000),
            _cue_point_bytes(name=2, position=2000),
            _cue_point_bytes(name=3, position=3000),
        ]
        chunk = _open(_cue_wave(*pts), "cue")
        assert len(chunk.cuepoints) == 3
        assert [cp.id for cp in chunk.cuepoints] == [1, 2, 3]
        assert [cp.position for cp in chunk.cuepoints] == [1000, 2000, 3000]

    def test_chunk_id_decoded(self):
        pt = _cue_point_bytes(name=1, position=0, fcc=b"data")
        chunk = _open(_cue_wave(pt), "cue")
        assert chunk.cuepoints[0].chunk_id == "data"

    def test_repr_shows_count(self):
        pts = [_cue_point_bytes(name=i, position=i * 100) for i in range(3)]
        chunk = _open(_cue_wave(*pts), "cue")
        assert "3" in repr(chunk)

    def test_str_contains_positions(self):
        pt = _cue_point_bytes(name=5, position=8820)
        chunk = _open(_cue_wave(pt), "cue")
        s = str(chunk)
        assert "8820" in s
        assert "5" in s

    def test_cuepoint_is_frozen(self):
        pt = _cue_point_bytes(name=1, position=100)
        chunk = _open(_cue_wave(pt), "cue")
        cp = chunk.cuepoints[0]
        with pytest.raises((AttributeError, TypeError)):
            cp.position = 999


# ---------------------------------------------------------------------------
# TestOlymChunk
# ---------------------------------------------------------------------------


class TestOlymChunk:
    def test_model(self):
        chunk = _open(
            _olym_wave(model=b"LS-11\x00\x00\x00\x00\x00\x00\x00\x00\x00"), "olym"
        )
        assert isinstance(chunk, OlymChunk)
        assert chunk.model == "LS-11"

    def test_model_null_stripping(self):
        """Null bytes must be stripped; no other characters should be removed."""
        chunk = _open(
            _olym_wave(model=b"LS-5\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"), "olym"
        )
        assert chunk.model == "LS-5"
        assert "x" not in chunk.model or "x" in "LS-5"  # no stray 'x' stripped

    def test_full_model_field(self):
        chunk = _open(_olym_wave(model=b"0123456789ABCDEF"), "olym")
        assert chunk.model == "0123456789ABCDEF"
        assert chunk.filenumber == 7

    @pytest.mark.parametrize("invalid", [b"", b"not-a-date!!", b"230229120000"])
    def test_bad_timestamps_leave_other_fields_readable(self, invalid):
        chunk = _open(_olym_wave(datetimeoriginal=invalid, datetimeend=invalid), "olym")
        fields = chunk.to_dict()
        assert fields["datetimeoriginal"] is None
        assert fields["datetimeend"] is None
        assert fields["duration"] == 3_600_000

    def test_index_slots(self):
        body = bytearray(_olym_body()) + b"\xff" * (972 - 516)
        body[522:526] = bytes(4)
        body[542:546] = b"\x39\x30\x00\x00"
        body[672:676] = b"\x00\x00\x01\x00"
        chunk = _open(
            _make_wave(_fmt_pcm(), _chunk(b"olym", body), _data_chunk()), "olym"
        )
        assert chunk.to_dict()["index_marks_ms"] == {1: 0, 3: 12345, 16: 65536}

    @pytest.mark.parametrize("size", [516, 525, 676, 972])
    def test_unused_or_absent_indices(self, size):
        body = _olym_body() + b"\xff" * (size - 516)
        wave = _make_wave(_fmt_pcm(), _chunk(b"olym", body), _data_chunk())
        assert _open(wave, "olym").index_marks_ms == {}

    def test_partial_index_does_not_hide_earlier_mark(self):
        body = _olym_body() + bytes(6) + struct.pack("<I", 1500) + bytes(9)
        wave = _make_wave(_fmt_pcm(), _chunk(b"olym", body), _data_chunk())
        assert _open(wave, "olym").index_marks_ms == {1: 1500}

    def test_filenumber(self):
        chunk = _open(_olym_wave(filenumber=42), "olym")
        assert chunk.filenumber == 42

    def test_datetimeoriginal(self):
        chunk = _open(_olym_wave(datetimeoriginal=b"230501120000"[:12]), "olym")
        assert chunk.datetimeoriginal == datetime.datetime(2023, 5, 1, 12, 0, 0)

    def test_datetimeend(self):
        chunk = _open(_olym_wave(datetimeend=b"230501130000"[:12]), "olym")
        assert chunk.datetimeend == datetime.datetime(2023, 5, 1, 13, 0, 0)

    def test_recordingtime(self):
        chunk = _open(_olym_wave(recordingtime=b"003600"), "olym")
        assert chunk.recordingtime == "003600"

    def test_duration(self):
        chunk = _open(_olym_wave(duration=3_600_000), "olym")
        assert chunk.duration == 3_600_000

    def test_repr(self):
        assert "olym" in repr(_open(_olym_wave(), "olym"))


# ---------------------------------------------------------------------------
# TestiXMLChunk
# ---------------------------------------------------------------------------

_SIMPLE_XML = "<BWFXML><IXML_VERSION>1.0</IXML_VERSION><TAPE>001</TAPE></BWFXML>"
_NESTED_XML = "<root><a><b>deep</b></a><c>flat</c></root>"
_REPEATED_XML = "<root><track>A</track><track>B</track></root>"


class TestiXMLChunk:
    def test_basic_parse(self):
        chunk = _open(_ixml_wave(_SIMPLE_XML), "iXML")
        assert isinstance(chunk, iXMLChunk)

    def test_xmlstr_round_trips(self):
        chunk = _open(_ixml_wave(_SIMPLE_XML), "iXML")
        assert "BWFXML" in chunk.xmlstr

    def test_get_existing_element(self):
        chunk = _open(_ixml_wave(_SIMPLE_XML), "iXML")
        assert chunk.get("TAPE") == "001"
        assert chunk.get("IXML_VERSION") == "1.0"

    def test_get_missing_returns_default(self):
        chunk = _open(_ixml_wave(_SIMPLE_XML), "iXML")
        assert chunk.get("NONEXISTENT") is None
        assert chunk.get("NONEXISTENT", "fallback") == "fallback"

    def test_to_dict_flat(self):
        chunk = _open(_ixml_wave(_SIMPLE_XML), "iXML")
        d = chunk.to_dict()
        assert d["TAPE"] == "001"
        assert d["IXML_VERSION"] == "1.0"

    def test_to_dict_nested(self):
        chunk = _open(_ixml_wave(_NESTED_XML), "iXML")
        d = chunk.to_dict()
        assert d["a"] == {"b": "deep"}
        assert d["c"] == "flat"

    def test_to_dict_repeated_tags_become_list(self):
        chunk = _open(_ixml_wave(_REPEATED_XML), "iXML")
        d = chunk.to_dict()
        assert d["track"] == ["A", "B"]

    def test_null_padding_stripped(self):
        xml_with_nulls = _SIMPLE_XML + "\x00\x00\x00"
        chunk = _open(_ixml_wave(xml_with_nulls), "iXML")
        assert chunk.xmlstr == _SIMPLE_XML

    def test_latin1_fallback(self):
        xml_latin1 = "<root><note>caf\xe9</note></root>"
        chunk = _open(_ixml_wave(xml_latin1, encoding="latin-1"), "iXML")
        assert chunk.get("note") == "caf\xe9"

    def test_empty_body_raises(self):
        with pytest.raises(MalformedChunkError, match="empty"):
            _open(_ixml_wave(""), "iXML")

    def test_whitespace_only_raises(self):
        with pytest.raises(MalformedChunkError, match="empty"):
            _open(_ixml_wave("   \x00\x00"), "iXML")

    def test_invalid_xml_raises(self):
        with pytest.raises(MalformedChunkError, match="invalid XML"):
            _open(_ixml_wave("<unclosed>"), "iXML")
