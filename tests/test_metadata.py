"""Tests for the AudioMetadata harvester and the bext date/time parsers."""

from __future__ import annotations

import struct
import tempfile
from datetime import date, datetime, time
from pathlib import Path

import numpy as np
import pytest

from sound import AudioFile
from sound.audiofile._metadata import (
    AudioMetadata,
    LoudnessInfo,
    _parse_iso_date_only,
)
from sound.audiofile._wavemetadatachunks import (
    parse_bext_origination_date,
    parse_bext_origination_time,
)

# ---------------------------------------------------------------------------
# WAVE / chunk builders
# ---------------------------------------------------------------------------


def _chunk(fourcc: bytes, body: bytes) -> bytes:
    data = struct.pack("<4sI", fourcc, len(body)) + body
    if len(body) % 2:
        data += b"\x00"
    return data


def _make_wave(*chunks: bytes) -> bytes:
    body = b"WAVE" + b"".join(chunks)
    return struct.pack("<4sI", b"RIFF", len(body)) + body


def _fmt_pcm(nchannels: int = 1, samplerate: int = 44100, bps: int = 16) -> bytes:
    blocksize = nchannels * (bps // 8)
    body = struct.pack(
        "<HHIIHH", 1, nchannels, samplerate, samplerate * blocksize, blocksize, bps
    )
    return _chunk(b"fmt ", body)


def _data_chunk(n_frames: int = 4, nchannels: int = 1, bps: int = 16) -> bytes:
    n_bytes = n_frames * nchannels * (bps // 8)
    return _chunk(b"data", bytes(n_bytes))


def _bext_body(
    *,
    description: bytes = b"",
    originator: bytes = b"",
    originatorreference: bytes = b"",
    originationdate: bytes = b"",
    originationtime: bytes = b"",
    timereference: int = 0,
    version: int = 0,
    umid: bytes = b"\x00" * 64,
    loudness: tuple[int, int, int, int, int] | None = None,
    codinghistory: bytes = b"",
) -> bytes:
    body = bytearray()
    body += description.ljust(256, b"\x00")[:256]
    body += originator.ljust(32, b"\x00")[:32]
    body += originatorreference.ljust(32, b"\x00")[:32]
    body += originationdate.ljust(10, b"\x00")[:10]
    body += originationtime.ljust(8, b"\x00")[:8]
    body += struct.pack("<Q", timereference)
    body += struct.pack("<H", version)
    # 254-byte reserved area: optionally carries UMID (v1+) and loudness (v2).
    reserved = bytearray(254)
    if version >= 1:
        reserved[0:64] = umid.ljust(64, b"\x00")[:64]
    if version >= 2 and loudness is not None:
        struct.pack_into("<hhhhh", reserved, 64, *loudness)
    body += bytes(reserved)
    body += codinghistory
    return bytes(body)


def _bext_chunk(**kwargs) -> bytes:
    return _chunk(b"bext", _bext_body(**kwargs))


def _list_info_chunk(*items: tuple[bytes, str]) -> bytes:
    body = b"INFO"
    for fourcc, text in items:
        payload = text.encode("latin-1") + b"\x00"
        if len(payload) % 2:
            payload += b"\x00"
        body += struct.pack("<4sI", fourcc, len(payload)) + payload
    return _chunk(b"LIST", body)


def _olym_chunk(
    *,
    model: bytes = b"LS-11\x00\x00\x00\x00\x00\x00\x00\x00\x00",
    filenumber: int = 7,
    datetimeoriginal: bytes = b"202305011200",
    datetimeend: bytes = b"202305011300",
    recordingtime: bytes = b"003600",
    duration: int = 3_600_000,
) -> bytes:
    body = bytearray(516)
    body[12:26] = model[:14].ljust(14, b"\x00")
    struct.pack_into("<I", body, 28, filenumber)
    body[38:50] = datetimeoriginal[:12].ljust(12, b"\x00")
    body[50:62] = datetimeend[:12].ljust(12, b"\x00")
    body[62:68] = recordingtime[:6].ljust(6, b"\x00")
    struct.pack_into("<I", body, 512, duration)
    return _chunk(b"olym", bytes(body))


def _peak_chunk(
    version: int = 1,
    timestamp: int = 1234567890,
    channels: list[tuple[float, int]] | None = None,
) -> bytes:
    if channels is None:
        channels = [(0.9, 1000)]
    body = struct.pack("<II", version, timestamp)
    for value, frame in channels:
        body += struct.pack("<fI", value, frame)
    return _chunk(b"PEAK", body)


def _write_wave_tmp(wave_bytes: bytes, suffix: str = ".wav") -> Path:
    tf = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    tf.write(wave_bytes)
    tf.close()
    return Path(tf.name)


# ---------------------------------------------------------------------------
# Date parsing
# ---------------------------------------------------------------------------


class TestParseBextDateAndTime:
    def test_iso_hyphen_separator(self):
        assert parse_bext_origination_date("2023-05-01") == date(2023, 5, 1)
        assert parse_bext_origination_time("12-00-05") == time(12, 0, 5)

    def test_colon_separator(self):
        # Sound Devices style: YYYY:MM:DD
        assert parse_bext_origination_date("2023:05:01") == date(2023, 5, 1)
        assert parse_bext_origination_time("12:00:05") == time(12, 0, 5)

    def test_surrounding_whitespace_is_ignored(self):
        assert parse_bext_origination_date(" 2023-05-01 ") == date(2023, 5, 1)
        assert parse_bext_origination_time(" 12:00:05 ") == time(12, 0, 5)

    def test_empty_returns_none(self):
        assert parse_bext_origination_date("") is None
        assert parse_bext_origination_time("") is None

    def test_range_form_returns_none(self):
        assert parse_bext_origination_date("2023/2025") is None
        assert parse_bext_origination_date("2023--2025") is None

    def test_malformed_returns_none(self):
        assert parse_bext_origination_date("not-a-date") is None
        assert parse_bext_origination_date("2023-13-01") is None
        assert parse_bext_origination_date("2023-05:01") is None  # mixed separators
        assert parse_bext_origination_time("not-a-time") is None
        assert parse_bext_origination_time("25:00:00") is None


class TestParseIsoDateOnly:
    def test_basic(self):
        assert _parse_iso_date_only("2024-01-15") == datetime(2024, 1, 15, 0, 0, 0)

    def test_colon_form(self):
        assert _parse_iso_date_only("2024:01:15") == datetime(2024, 1, 15, 0, 0, 0)

    def test_empty(self):
        assert _parse_iso_date_only("") is None

    def test_malformed(self):
        assert _parse_iso_date_only("garbage") is None
        assert _parse_iso_date_only("2024/2025") is None


# ---------------------------------------------------------------------------
# Harvest from RIFF/WAVE chunks
# ---------------------------------------------------------------------------


class TestHarvestNoMetadataChunks:
    def test_minimal_wave_yields_empty_metadata(self):
        wave = _make_wave(_fmt_pcm(), _data_chunk())
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert isinstance(md, AudioMetadata)
                assert md.recording_datetime is None
                assert md.description is None
                assert md.title is None
                assert md.sources == {}
        finally:
            path.unlink()


class TestHarvestBext:
    def test_v0_basic_fields(self):
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                description=b"Bird recording near pond",
                originator=b"Field Unit 3",
                originatorreference=b"REC-2023-001",
                originationdate=b"2023-05-01",
                originationtime=b"08:30:00",
                timereference=44100 * 60,
                version=0,
                codinghistory=b"A=PCM,F=44100,W=16,M=mono",
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.recording_datetime == datetime(2023, 5, 1, 8, 30, 0)
                assert md.description == "Bird recording near pond"
                assert md.originator == "Field Unit 3"
                assert md.originator_reference == "REC-2023-001"
                assert md.time_reference_samples == 44100 * 60
                assert md.coding_history.startswith("A=PCM")
                assert md.sources["recording_datetime"] == "bext"
                assert md.sources["description"] == "bext"
                assert md.sources["originator"] == "bext"
                assert md.umid is None
                assert md.loudness is None
        finally:
            path.unlink()

    def test_v1_umid(self):
        umid = bytes.fromhex("ab" * 64)
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                originationdate=b"2024-06-01",
                originationtime=b"12:00:00",
                version=1,
                umid=umid,
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.umid == "ab" * 64
                assert md.sources["umid"] == "bext"
        finally:
            path.unlink()

    def test_v1_zero_umid_is_omitted(self):
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                originationdate=b"2024-06-01",
                originationtime=b"12:00:00",
                version=1,
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                assert af.embedded_metadata.umid is None
        finally:
            path.unlink()

    def test_v2_loudness(self):
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                originationdate=b"2024-06-01",
                originationtime=b"12:00:00",
                version=2,
                loudness=(-2300, 700, -150, -1900, -2000),
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert isinstance(md.loudness, LoudnessInfo)
                assert md.loudness.integrated_lufs == pytest.approx(-23.0)
                assert md.loudness.range_lu == pytest.approx(7.0)
                assert md.loudness.max_truepeak_dbtp == pytest.approx(-1.5)
                assert md.loudness.max_momentary_lufs == pytest.approx(-19.0)
                assert md.loudness.max_shortterm_lufs == pytest.approx(-20.0)
                assert md.sources["loudness"] == "bext"
        finally:
            path.unlink()

    def test_unparseable_date_leaves_datetime_none(self):
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                description=b"still has a description",
                originationdate=b"2023/2025",  # range — unparseable
                originationtime=b"00:00:00",
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.recording_datetime is None
                assert md.description == "still has a description"
                assert "recording_datetime" not in md.sources
        finally:
            path.unlink()


class TestHarvestOlym:
    def test_olym_supplies_model_and_datetime(self):
        wave = _make_wave(
            _fmt_pcm(),
            _olym_chunk(
                model=b"LS-11\x00\x00\x00\x00\x00\x00\x00\x00\x00",
                datetimeoriginal=b"230501120000",
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.device_model == "LS-11"
                assert md.recording_datetime == datetime(2023, 5, 1, 12, 0, 0)
                assert md.sources["device_model"] == "olym"
                assert md.sources["recording_datetime"] == "olym"
        finally:
            path.unlink()

    def test_bext_datetime_wins_over_olym(self):
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                originationdate=b"2020-01-01",
                originationtime=b"00:00:00",
            ),
            _olym_chunk(datetimeoriginal=b"202305011200"),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.recording_datetime == datetime(2020, 1, 1, 0, 0)
                assert md.sources["recording_datetime"] == "bext"
                # olym still contributes the device model
                assert md.device_model == "LS-11"
        finally:
            path.unlink()

    def test_garbage_olym_datetime_is_skipped(self):
        wave = _make_wave(
            _fmt_pcm(),
            _olym_chunk(datetimeoriginal=b"NotADateXXX!"),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.recording_datetime is None
                assert md.device_model == "LS-11"  # model still picked up
        finally:
            path.unlink()


class TestHarvestListInfo:
    def test_listinfo_fields_map_to_metadata(self):
        wave = _make_wave(
            _fmt_pcm(),
            _list_info_chunk(
                (b"INAM", "My Recording"),
                (b"ICMT", "near the river"),
                (b"ICOP", "(c) 2024 Gabriel"),
                (b"ISFT", "sound 0.3.0"),
                (b"IART", "Field Recordist"),
                (b"ICRD", "2024-01-15"),
            ),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.title == "My Recording"
                assert md.comment == "near the river"
                assert md.copyright == "(c) 2024 Gabriel"
                assert md.software == "sound 0.3.0"
                assert md.artist == "Field Recordist"
                assert md.recording_datetime == datetime(2024, 1, 15, 0, 0)
                assert md.sources["title"] == "LIST-INFO/INAM"
                assert md.sources["recording_datetime"] == "LIST-INFO/ICRD"
        finally:
            path.unlink()

    def test_bext_originator_wins_over_listinfo_artist(self):
        # originator and artist are different fields, but if both bext and
        # LIST-INFO are present we want LIST-INFO's IART to NOT overwrite
        # bext's originator — they target different metadata fields and
        # both should be populated independently.
        wave = _make_wave(
            _fmt_pcm(),
            _bext_chunk(
                originator=b"Field Unit 3",
                originationdate=b"2023-05-01",
                originationtime=b"08:30:00",
            ),
            _list_info_chunk((b"IART", "Field Recordist")),
            _data_chunk(),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.originator == "Field Unit 3"  # bext
                assert md.artist == "Field Recordist"  # LIST-INFO
        finally:
            path.unlink()


class TestHarvestPeak:
    def test_peak_per_channel(self):
        wave = _make_wave(
            _fmt_pcm(nchannels=2, bps=16),
            _peak_chunk(channels=[(0.92, 1000), (0.81, 2500)]),
            _data_chunk(n_frames=8, nchannels=2),
        )
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md = af.embedded_metadata
                assert md.peak_per_channel == ((0.92, 1000), (0.81, 2500)) or (
                    md.peak_per_channel is not None
                    and len(md.peak_per_channel) == 2
                    and md.peak_per_channel[0][1] == 1000
                )
                assert md.sources["peak_per_channel"] == "PEAK"
        finally:
            path.unlink()


# ---------------------------------------------------------------------------
# Caching behaviour
# ---------------------------------------------------------------------------


class TestCaching:
    def test_metadata_is_cached(self):
        wave = _make_wave(_fmt_pcm(), _data_chunk())
        path = _write_wave_tmp(wave)
        try:
            with AudioFile(path) as af:
                md1 = af.embedded_metadata
                md2 = af.embedded_metadata
                assert md1 is md2
        finally:
            path.unlink()


# ---------------------------------------------------------------------------
# sndfile path (non-WAVE container) — gated on soundfile availability
# ---------------------------------------------------------------------------


sf = pytest.importorskip("soundfile")


class TestHarvestFromSndfile:
    def test_flac_strings_populate_metadata(self, tmp_path):
        path = tmp_path / "tagged.flac"
        samples = np.zeros((1024, 1), dtype="int16")
        with sf.SoundFile(
            str(path),
            mode="w",
            samplerate=44100,
            channels=1,
            format="FLAC",
            subtype="PCM_16",
        ) as f:
            f.title = "FLAC Title"
            f.comment = "FLAC Comment"
            f.copyright = "(c) 2024"
            f.software = "test"
            f.artist = "Artist Name"
            f.date = "2024-03-15"
            f.write(samples)
        with AudioFile(path) as af:
            md = af.embedded_metadata
            assert md.title == "FLAC Title"
            assert md.comment == "FLAC Comment"
            assert md.copyright == "(c) 2024"
            # libsndfile appends its own version string, so accept any
            # prefix of the value we wrote.
            assert md.software.startswith("test")
            assert md.artist == "Artist Name"
            assert md.recording_datetime == datetime(2024, 3, 15, 0, 0)
            assert md.sources["title"] == "sndfile/title"
            assert md.sources["recording_datetime"] == "sndfile/date"

    def test_untagged_flac_yields_empty_metadata(self, tmp_path):
        path = tmp_path / "untagged.flac"
        samples = np.zeros((1024, 1), dtype="int16")
        sf.write(str(path), samples, 44100, subtype="PCM_16", format="FLAC")
        with AudioFile(path) as af:
            md = af.embedded_metadata
            assert md.title is None
            assert md.comment is None
            assert md.recording_datetime is None
            assert md.sources == {}
