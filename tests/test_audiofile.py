"""AudioFile: decoding, embedded metadata, overrides."""

import warnings
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from conftest import bext_chunk, chunk, ramp, wav_bytes

from sound import AudioFile, Sound

sf = pytest.importorskip("soundfile")


def test_is_a_sound(make_wav):
    with AudioFile(make_wav("a.wav", ramp(100, 2))) as af:
        assert isinstance(af, Sound)
        assert (af.nframes, af.nchannels, af.samplerate) == (100, 2, 48000.0)
        assert af.encoding == "WAVE/PCM_16"
        assert af.dtype == np.dtype("float32")
        assert af.riff is not None and af.riff.fmt.nchannels == 2
        assert af.sources == {"samplerate": "fmt"}
        assert "a.wav" in repr(af)


def test_native_dtype_returns_stored_values(make_wav):
    data = ramp(50, 3)
    af = AudioFile(make_wav("a.wav", data), dtype="native")
    np.testing.assert_array_equal(af.read_frames(), data)
    np.testing.assert_array_equal(af.read_frames(10, 5, [2, 0]), data[10:15][:, [2, 0]])
    np.testing.assert_array_equal(af.read_frames(10, 5, 1), data[10:15, 1])


def test_24_bit_native_is_sign_extended(make_wav):
    data = np.array([[-8388608, 8388607], [-1, 1], [0, 123456]])
    af = AudioFile(make_wav("a.wav", data, bits=24), dtype="native")
    assert af.encoding == "WAVE/PCM_24" and af.dtype == np.dtype("int32")
    np.testing.assert_array_equal(af.read_frames(), data)


@pytest.mark.parametrize(
    "bits, floating",
    [(8, False), (16, False), (24, False), (32, False), (32, True), (64, True)],
)
@pytest.mark.parametrize("dtype", ["float32", "float64", "int16", "int32"])
def test_decoding_matches_libsndfile(make_wav, bits, floating, dtype):
    rng = np.random.default_rng(bits)
    if floating:
        data = rng.uniform(-0.99, 0.99, (64, 2))
    elif bits == 8:
        data = rng.integers(0, 256, (64, 2))
    else:
        data = rng.integers(-(2 ** (bits - 1)), 2 ** (bits - 1), (64, 2))
    path = make_wav("a.wav", data, bits=bits, floating=floating)
    ours = AudioFile(path, dtype=dtype).read_frames()
    theirs = sf.read(str(path), dtype=dtype, always_2d=True)[0]
    assert ours.dtype == theirs.dtype
    if floating and dtype.startswith("int"):
        # libsndfile truncates floats to -1, 0, 1 here; we scale to full range.
        fullscale = 32767 if dtype == "int16" else 2147483647
        stored = data.astype(f"f{bits // 8}").astype("float64")
        assert np.abs(ours - stored * fullscale).max() <= 1
    else:
        np.testing.assert_array_equal(ours, theirs)


def test_reads_do_not_keep_the_file_open(make_wav):
    path = make_wav("a.wav", ramp(10))
    af = AudioFile(path, dtype="native")
    af.read_frames()
    path.unlink()  # would fail on Windows, and reads would still work, if open
    with pytest.raises(FileNotFoundError):
        af.read_frames()


def test_samplerate_override(make_wav):
    af = AudioFile(make_wav("a.wav", ramp(48000)), samplerate=47998.7)
    assert af.samplerate == 47998.7 and af.nominal_samplerate == 48000.0
    assert af.duration == pytest.approx(48000 / 47998.7)
    assert af.sources["samplerate"] == "override"


def test_bext_start_is_utc_unless_told_otherwise(make_wav):
    extra = bext_chunk("2025-05-03", "04:12:10")
    path = make_wav("a.wav", ramp(10), extra=extra)
    af = AudioFile(path)
    assert af.start_datetime == datetime(2025, 5, 3, 4, 12, 10, tzinfo=UTC)
    assert af.sources["start_datetime"] == "bext"
    local = AudioFile(path, timezone="Europe/Amsterdam")
    assert local.start_datetime == datetime(2025, 5, 3, 2, 12, 10, tzinfo=UTC)
    assert local.start_datetime.tzinfo == ZoneInfo("Europe/Amsterdam")


def test_bext_timereference_gives_subsecond_start(make_wav):
    timeref = (4 * 3600 + 12 * 60 + 10) * 48000 + 12000  # 04:12:10.25
    extra = bext_chunk("2025-05-03", "04:12:10", timeref)
    af = AudioFile(make_wav("a.wav", ramp(10), extra=extra))
    assert af.start_datetime == datetime(2025, 5, 3, 4, 12, 10, 250000, tzinfo=UTC)
    assert af.sources["start_datetime"] == "bext/timereference"


def test_bext_timereference_that_is_not_time_of_day_is_ignored(make_wav):
    extra = bext_chunk("2025-05-03", "04:12:10", 48000 * 3600)  # 01:00:00 timecode
    af = AudioFile(make_wav("a.wav", ramp(10), extra=extra))
    assert af.start_datetime == datetime(2025, 5, 3, 4, 12, 10, tzinfo=UTC)
    assert af.sources["start_datetime"] == "bext"


def test_start_override(make_wav):
    extra = bext_chunk("2025-05-03", "04:12:10")
    path = make_wav("a.wav", ramp(10), extra=extra)
    when = datetime(2025, 6, 1, 12, tzinfo=UTC)
    af = AudioFile(path, start_datetime=when)
    assert af.start_datetime == when and af.sources["start_datetime"] == "override"
    naive = AudioFile(path, start_datetime=datetime(2025, 6, 1, 12), timezone="UTC")
    assert naive.start_datetime == when


def test_no_embedded_time_means_no_start(make_wav):
    listinfo = chunk(b"LIST", b"INFO" + chunk(b"ICRD", b"2025-05-03\x00"))
    af = AudioFile(make_wav("a.wav", ramp(10), extra=listinfo))
    assert af.start_datetime is None  # a date alone is not a start time
    assert af.embedded_metadata.recording_datetime == datetime(2025, 5, 3)


def test_descriptive_metadata_from_file_and_override(make_wav):
    info = (
        b"INFO" + chunk(b"IART", b"G. Beckers\x00") + chunk(b"ICMT", b"windy\x00\x00")
    )
    path = make_wav("a.wav", ramp(10), extra=chunk(b"LIST", info))
    assert dict(AudioFile(path).metadata) == {
        "recordist": "G. Beckers",
        "notes": "windy",
    }
    overridden = AudioFile(path, metadata={"notes": "calm", "technique": "AB"})
    assert dict(overridden.metadata) == {
        "recordist": "G. Beckers",
        "notes": "calm",
        "technique": "AB",
    }


def test_time_anchored_read(make_wav):
    data = ramp(48000)
    extra = bext_chunk("2025-05-03", "04:12:10")
    af = AudioFile(make_wav("a.wav", data, extra=extra), dtype="native")
    when = af.start_datetime + timedelta(seconds=0.5)
    np.testing.assert_array_equal(af.read_at(when, 0.001), data[24000:24048])


def test_truncated_file_reads_what_is_there(tmp_path):
    whole = wav_bytes(ramp(100))
    path = tmp_path / "cut.wav"
    path.write_bytes(whole[:-50])  # 25 frames missing; header still says 100
    with pytest.warns(UserWarning, match="extends past the end"):
        af = AudioFile(path, dtype="native")
    assert af.nframes == 75
    np.testing.assert_array_equal(af.read_frames(), ramp(75))


def test_unfinalized_header_reads_what_is_there(tmp_path):
    whole = bytearray(wav_bytes(ramp(100)))
    whole[4:8] = bytes(4)  # RIFF size never written
    path = tmp_path / "crashed.wav"
    path.write_bytes(whole)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert AudioFile(path).nframes == 100


def test_flac_goes_through_libsndfile(tmp_path):
    data = ramp(200, 2)
    path = tmp_path / "a.flac"
    sf.write(str(path), data, 44100, subtype="PCM_16")
    with AudioFile(path, dtype="native") as af:
        assert af.riff is None and af.encoding == "FLAC/PCM_16"
        assert af.sources == {"samplerate": "sndfile"}
        np.testing.assert_array_equal(af.read_frames(), data)
        np.testing.assert_array_equal(af.read_frames(50, 10, 1), data[50:60, 1])
        assert af.read_strided_frames(0, 16, 8).shape == (24, 16, 2)


def test_mp3_without_frame_count_reads_to_its_real_end(tmp_path):
    # Constant bitrate, no Xing/Info frame, an ID3v2 tag in front: libsndfile
    # estimates the length from the file size and counts the tag as audio.
    path = tmp_path / "a.mp3"
    tone = 0.1 * np.sin(2 * np.pi * 440 * np.arange(96000) / 48000)
    try:
        sf.write(
            path,
            tone,
            48000,
            format="MP3",
            bitrate_mode="CONSTANT",
            compression_level=0.0,
        )
    except (sf.LibsndfileError, TypeError, ValueError):
        pytest.skip("this libsndfile / soundfile cannot write constant-bitrate MP3")
    raw = path.read_bytes()
    info_frame = raw[: 144 * 320000 // 48000]  # first frame: 320 kbps, 48 kHz
    assert raw[1] & 0xE0 == 0xE0 and raw[2] == 0xE4 and b"Info" in info_frame
    tag = b"ID3\x04\x00\x00" + bytes([0, 0, 0x1F, 0x76]) + bytes(4086)
    path.write_bytes(tag + raw[len(info_frame) :])
    with sf.SoundFile(path) as f:
        claimed, decodable = len(f), len(f.read())
    if claimed == decodable:
        pytest.skip("this libsndfile reports the length of such a file correctly")

    with AudioFile(path) as audio:
        assert audio.nframes == decodable
        assert audio.read_frames().shape == (decodable, 1)
        assert audio.read_frames(decodable - 100, 100).shape == (100, 1)
        with pytest.raises(ValueError):
            audio.read_frames(decodable - 100, 101)


def test_compressed_wave_goes_through_libsndfile(tmp_path):
    path = tmp_path / "ulaw.wav"
    sf.write(str(path), ramp(200), 8000, subtype="ULAW")
    with AudioFile(path) as af:
        assert af.riff is not None and af.encoding == "WAV/ULAW"
        assert af.read_frames().shape == (200, 1)


def test_not_audio(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("not audio at all, just some text")
    with pytest.raises(ValueError, match="cannot read"):
        AudioFile(path)
    with pytest.raises(ValueError, match="dtype must be one of"):
        AudioFile(path, dtype="int8")
