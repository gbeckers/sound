"""AudioFile: decoding, embedded metadata, overrides."""

import threading
import warnings
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest
import soundfile as sf
from conftest import bext_chunk, chunk, ramp, wav_bytes

from sound import AudioFile, Sound
from sound.audiofile import _mp3 as mp3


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


# Float samples read as integers: (sample, int16, int32 from float64,
# int32 from float32). float32 cannot hold 2**31 - 1; its largest value below
# 2**31 is 2**31 - 128, and 2147483647.0 in float32 is 2**31.
TOP32 = 2**31 - 128
FLOAT_TO_INT = [
    (0.0, 0, 0, 0),
    (1.0, 32767, 2147483647, TOP32),
    (-1.0, -32767, -2147483647, -(2**31)),
    (1.5, 32767, 2147483647, TOP32),  # beyond full scale: cut off
    (-1.5, -32768, -(2**31), -(2**31)),
    (0.5, 16384, 1073741824, 2**30),  # 16383.5, 1073741823.5: ties to even
    (-0.75, -24575, -1610612735, -(3 * 2**29)),  # -24575.25 rounds up
    (0.99999994, 32767, 2147483518, TOP32),  # 32766.998: rounded, not cut
    (float("nan"), 0, 0, 0),
    (float("inf"), 32767, 2147483647, TOP32),
    (float("-inf"), -32768, -(2**31), -(2**31)),
]


@pytest.mark.parametrize("bits", [32, 64])
@pytest.mark.parametrize("dtype", ["int16", "int32"])
def test_float_samples_read_as_integers(make_wav, bits, dtype):
    values = np.array([row[0] for row in FLOAT_TO_INT])
    column = 1 if dtype == "int16" else 2 if bits == 64 else 3
    expected = np.array([row[column] for row in FLOAT_TO_INT], dtype=dtype)
    path = make_wav("f.wav", values, bits=bits, floating=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no overflow in a cast
        got = AudioFile(path, dtype=dtype).read_frames()[:, 0]
    np.testing.assert_array_equal(got, expected)


def test_full_scale_float32_never_turns_negative(make_wav):
    rng = np.random.default_rng(0)
    values = np.concatenate([rng.uniform(0.999, 4.0, 5000), [1.0, 0.99999994]])
    path = make_wav("f.wav", values, bits=32, floating=True)
    got = AudioFile(path, dtype="int32").read_frames()
    assert got.min() > 0 and got.max() == TOP32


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


def test_start_override_in_other_forms(make_wav):
    path = make_wav("a.wav", ramp(10))
    when = datetime(2025, 6, 1, 10, tzinfo=UTC)
    for start, timezone in (
        ("2025-06-01T12:00:00+02:00", None),
        ("2025-06-01T12:00:00", "Europe/Amsterdam"),
        (np.datetime64("2025-06-01T10:00:00"), None),
    ):
        af = AudioFile(path, start_datetime=start, timezone=timezone)
        assert af.start_datetime == when and type(af.start_datetime) is datetime
    with pytest.raises(ValueError, match="time of day"):
        AudioFile(path, start_datetime="2025-06-01")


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


def test_libsndfile_reads_from_many_threads(tmp_path):
    """Concurrent reads of one file each get their own frames.

    The reader shares one libsndfile handle and seeks before every read, so
    without its lock reads could return frames from another thread's
    position, or fail inside libsndfile. Passing does not prove the lock
    works: a race may also just not happen during the test.
    """
    data = ramp(20000, 2)
    path = tmp_path / "a.flac"
    sf.write(str(path), data, 44100, subtype="PCM_16")
    starts = [(i * 997) % 19000 for i in range(400)]
    wrong = []
    with AudioFile(path, dtype="native") as af:

        def read(start):
            try:
                ok = np.array_equal(
                    af.read_frames(start, 1000), data[start : start + 1000]
                )
            except Exception as e:  # an exception in a thread would go unseen
                ok = False
                wrong.append((start, repr(e)))
            if not ok:
                wrong.append(start)

        threads = [
            threading.Thread(target=lambda part=starts[k::8]: [read(s) for s in part])
            for k in range(8)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert wrong == []


def test_libsndfile_close_waits_for_a_read_in_progress(tmp_path):
    path = tmp_path / "a.flac"
    sf.write(str(path), ramp(200, 1), 44100, subtype="PCM_16")
    af = AudioFile(path, dtype="native")
    reader = af._reader
    with reader._lock:  # stand in for a read that is under way
        closer = threading.Thread(target=af.close)
        closer.start()
        closer.join(timeout=0.2)
        assert closer.is_alive(), "close() did not wait for the read"
        assert reader._sf is not None
    closer.join(timeout=5)
    assert not closer.is_alive() and reader._sf is None
    with pytest.raises(ValueError, match="is closed"):
        af.read_frames(0, 10)
    af.close()  # closing again is harmless


def headerless_mp3(path, signal, *, tagsize=0, **encoding):
    """Write ``signal`` as MP3 at 48 kHz, then take away the frame count.

    The Xing/Info frame that the encoder puts in front is removed, and an
    ID3v2 tag of ``tagsize`` bytes is put there instead. Returns how many
    frames libsndfile says the result has, and how many it gives.
    """
    try:
        sf.write(path, signal, 48000, format="MP3", **encoding)
    except (sf.LibsndfileError, TypeError, ValueError):
        pytest.skip("this libsndfile / soundfile cannot write such MP3")
    raw = path.read_bytes()
    assert mp3.scan(path).has_info_frame
    info_frame = mp3._frame(raw[:4]).size
    tag = b""
    if tagsize:
        body = tagsize - 10
        syncsafe = bytes((body >> shift) & 0x7F for shift in (21, 14, 7, 0))
        tag = b"ID3\x04\x00\x00" + syncsafe + bytes(body)
    path.write_bytes(tag + raw[info_frame:])
    with sf.SoundFile(path) as f:
        return len(f), len(f.read())


TONE = 0.1 * np.sin(2 * np.pi * 440 * np.arange(96000) / 48000)
CONSTANT = {"bitrate_mode": "CONSTANT", "compression_level": 0.0}


@pytest.mark.parametrize("tagsize", [0, 4096, 200_000])
def test_mp3_frames_are_counted(tmp_path, tagsize):
    path = tmp_path / "a.mp3"
    _, decodable = headerless_mp3(path, TONE, tagsize=tagsize, **CONSTANT)
    layout = mp3.scan(path)
    assert not layout.has_info_frame
    assert (layout.tags_end, layout.first_frame) == (tagsize, tagsize)
    assert layout.nframes * 1152 == decodable


def test_what_is_not_mp3_is_not_counted(tmp_path, make_wav):
    assert mp3.scan(make_wav("a.wav", ramp(5000, 1))) is None
    empty = tmp_path / "empty.mp3"
    empty.write_bytes(b"")
    assert mp3.scan(empty) is None


def test_spliced_file_reads_like_one_file(tmp_path):
    path = tmp_path / "a.bin"
    path.write_bytes(bytes(range(100)))
    spliced = mp3.SplicedFile(path, [(0, 10), b"xyz", (10, 10), (50, 60)])
    expected = bytes(range(10)) + b"xyz" + bytes(range(50, 60))
    assert spliced.read() == expected and spliced.read(5) == b""
    assert spliced.seek(0, 2) == spliced.tell() == len(expected)
    for start in range(len(expected)):
        spliced.seek(start)
        assert spliced.read(7) == expected[start : start + 7]
        assert spliced.tell() == min(start + 7, len(expected))
    buffer = bytearray(8)
    spliced.seek(8)
    assert spliced.readinto(buffer) == 8 and buffer == expected[8:16]
    spliced.close()
    with pytest.raises(ValueError):
        spliced.read()


@pytest.mark.parametrize("tagsize", [4096, 200_000])  # 0.1 s and 5 s too long
def test_mp3_without_frame_count_has_its_real_length(tmp_path, tagsize):
    # libsndfile estimates the length from the file size, tag included.
    path = tmp_path / "a.mp3"
    claimed, decodable = headerless_mp3(path, TONE, tagsize=tagsize, **CONSTANT)
    if claimed == decodable:
        pytest.skip("this libsndfile reports the length of such a file correctly")

    with AudioFile(path) as audio:
        # at most the decoder's own delay is left out at the start
        assert decodable - 1152 < audio.nframes <= decodable
        n = audio.nframes
        assert audio.read_frames().shape == (n, 1)
        assert audio.read_frames(n - 100, 100).shape == (100, 1)
        with pytest.raises(ValueError):
            audio.read_frames(n - 100, 101)


def test_mp3_without_frame_count_is_read_to_its_end(tmp_path):
    # Variable bitrate with a loud start: libsndfile assumes that the whole
    # file has the bitrate of its first frame and stops reading far too early.
    rng = np.random.default_rng(0)
    signal = np.concatenate([0.3 * rng.standard_normal(96000), np.zeros(96000), TONE])
    path = tmp_path / "a.mp3"
    claimed, decodable = headerless_mp3(path, signal, bitrate_mode="VARIABLE")
    if claimed != decodable or decodable >= len(signal):
        pytest.skip("this libsndfile reads such a file to its end")

    with AudioFile(path) as audio:
        assert len(signal) <= audio.nframes < len(signal) + 3 * 1152
        end = audio.read_frames(len(signal) - 48000, 40000, 0)
        assert np.std(end) == pytest.approx(np.std(TONE), rel=0.1)


@pytest.mark.parametrize("tagsize", [4096, 200_000])
def test_mp3_that_cannot_be_counted_ends_where_its_data_ends(
    tmp_path, tagsize, monkeypatch
):
    from sound.audiofile import _audioreaderlibsndfile

    monkeypatch.setattr(_audioreaderlibsndfile, "scan", lambda path: None)
    path = tmp_path / "a.mp3"
    claimed, decodable = headerless_mp3(path, TONE, tagsize=tagsize, **CONSTANT)
    if claimed == decodable:
        pytest.skip("this libsndfile reports the length of such a file correctly")

    with AudioFile(path) as audio:
        assert audio.nframes == decodable
        assert audio.read_frames().shape == (decodable, 1)


def test_mp3_with_frame_count_is_opened_as_it_is(tmp_path):
    path = tmp_path / "a.mp3"
    sf.write(path, TONE, 48000, format="MP3")
    with AudioFile(path) as audio:
        assert audio.nframes == len(TONE)
        assert audio.read_frames().shape == (len(TONE), 1)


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


@pytest.mark.parametrize(
    "content",
    [b"", b"not audio at all, just some text", b"RIFF", b"RIFF\x64\x00\x00\x00WAVE"],
    ids=["empty", "text", "riff-only", "riff-without-chunks"],
)
def test_what_is_not_audio_raises_unreadable(tmp_path, content):
    from sound import UnreadableAudioError, open_sound

    path = tmp_path / "x.wav"
    path.write_bytes(content)
    with pytest.raises(UnreadableAudioError, match="cannot read"):
        open_sound(path)
    with pytest.raises(ValueError):  # what was raised before
        AudioFile(path)


def test_missing_file_is_not_unreadable_audio(tmp_path):
    from sound import UnreadableAudioError

    with pytest.raises(FileNotFoundError) as info:
        AudioFile(tmp_path / "gone.wav")
    assert not isinstance(info.value, UnreadableAudioError)


@pytest.mark.parametrize(
    ("suffix", "fmt", "subtype"),
    [
        ("flac", "FLAC", "PCM_24"),
        ("aiff", "AIFF", "PCM_16"),
        ("w64", "W64", "PCM_16"),
        ("caf", "CAF", "PCM_16"),
        ("ogg", "OGG", "VORBIS"),
    ],
)
def test_other_formats_through_libsndfile(tmp_path, suffix, fmt, subtype):
    from sound import open_sound

    if fmt not in sf.available_formats():
        pytest.skip(f"this libsndfile has no {fmt}")
    data = ramp(4000, 2) / 2**15
    path = tmp_path / f"a.{suffix}"
    sf.write(str(path), data, 44100, format=fmt, subtype=subtype)
    with open_sound(path, dtype="float64") as snd:
        assert (snd.samplerate, snd.nchannels) == (44100, 2)
        assert snd.encoding == f"{fmt}/{subtype}"
        expected = sf.read(str(path), dtype="float64", always_2d=True)[0]
        assert snd.nframes == len(expected)
        np.testing.assert_array_equal(snd.read_frames(), expected)


@pytest.mark.parametrize("suffix", ["wav", "flac"])
def test_threads_can_read_one_recording(tmp_path, suffix):
    from concurrent.futures import ThreadPoolExecutor

    from sound import open_sound

    rng = np.random.default_rng(0)
    data = rng.integers(-(2**15), 2**15, size=(50_000, 2)).astype(np.int16)
    path = tmp_path / f"a.{suffix}"
    sf.write(str(path), data, 8000, subtype="PCM_16")
    starts = rng.integers(0, 49_000, size=400)
    with open_sound(path, dtype="int16") as snd:

        def read(start):
            return snd.read_frames(int(start), 1000, channels=int(start) % 2)

        with ThreadPoolExecutor(8) as pool:
            for start, block in zip(starts, pool.map(read, starts), strict=True):
                np.testing.assert_array_equal(
                    block, data[start : start + 1000, start % 2]
                )
