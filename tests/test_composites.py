"""ChannelStackSound and SegmentedSound."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
import soundfile as sf
from conftest import bext_chunk, ramp

from sound import AudioFile, Channel, ChannelStackSound, Extent, SegmentedSound

T0 = datetime(2025, 5, 3, 4, 0, tzinfo=UTC)


@pytest.fixture
def files(make_wav):
    """Open files of int16 ramps; `first` continues the ramp across files."""

    def _files(*specs, samplerate=48000, **kwargs):
        opened = []
        for i, (nframes, nchannels, first) in enumerate(specs):
            path = make_wav(f"f{i}.wav", ramp(nframes, nchannels, first), samplerate)
            opened.append(AudioFile(path, dtype="native", **kwargs))
        return opened

    return _files


# --- ChannelStackSound -----------------------------------------------------


def test_stack_concatenates_channels(files):
    a, b = files((100, 2, 0), (100, 1, 500))
    stack = ChannelStackSound([a, b])
    assert (stack.nframes, stack.nchannels) == (100, 3)
    expected = np.concatenate([ramp(100, 2), ramp(100, 1, 500)], axis=1)
    np.testing.assert_array_equal(stack.read_frames(), expected)
    np.testing.assert_array_equal(
        stack.read_frames(10, 20, [2, 0, 2, 1]), expected[10:30][:, [2, 0, 2, 1]]
    )
    np.testing.assert_array_equal(stack.read_frames(10, 20, 2), expected[10:30, 2])


def test_stack_names_channels(files):
    a, b = files((10, 1, 0), (10, 1, 0))
    assert ChannelStackSound([a, b]).channel_names == ("ch0", "ch1")
    a._set_description(channels=["left"])
    b._set_description(channels=[Channel("right", 2.0, "Pa")])
    stack = ChannelStackSound([a, b])
    assert stack.channel_names == ("left", "right")
    assert stack.channels[1].scale == 2.0


def test_stack_requires_matching_children(files):
    a, b = files((100, 1, 0), (99, 1, 0))
    with pytest.raises(ValueError, match="nframes mismatch at child 1"):
        ChannelStackSound([a, b])
    with pytest.raises(ValueError, match="at least one"):
        ChannelStackSound([])


def test_stack_start_comes_from_first_child_or_argument(files):
    a, b = files((10, 1, 0), (10, 1, 0))
    a._set_description(start_datetime=T0)
    b._set_description(start_datetime=T0 + timedelta(seconds=1))
    assert ChannelStackSound([a, b]).start_datetime == T0
    later = T0 + timedelta(hours=1)
    assert ChannelStackSound([a, b], start_datetime=later).start_datetime == later


def test_stack_closes_children(files):
    closed = []
    a, b = files((10, 1, 0), (10, 1, 0))
    a.close = lambda: closed.append("a")
    b.close = lambda: closed.append("b")
    with ChannelStackSound([a, b]):
        pass
    assert closed == ["a", "b"]


# --- SegmentedSound, contiguous --------------------------------------------


def test_contiguous_segments_read_as_one(files):
    parts = files((100, 2, 0), (50, 2, 100), (70, 2, 150))
    snd = SegmentedSound(parts)
    whole = ramp(220, 2)
    assert snd.nframes == 220 and snd.offsets == (0, 100, 150)
    assert snd.coverage == (Extent(0, 220),)
    np.testing.assert_array_equal(snd.read_frames(), whole)
    np.testing.assert_array_equal(snd.read_frames(95, 60), whole[95:155])
    np.testing.assert_array_equal(snd.read_frames(100, 50, 1), whole[100:150, 1])
    np.testing.assert_array_equal(snd.read_frames(149, 2, [1, 0]), whole[149:151, ::-1])


def test_strided_windows_cross_segment_boundaries(files):
    snd = SegmentedSound(files((100, 1, 0), (100, 1, 100)))
    windows = snd.read_strided_frames(90, 8, 4, channels=0)
    assert windows.shape == (26, 8)
    np.testing.assert_array_equal(windows[2], ramp(200)[98:106, 0])


def test_segments_must_match(files, make_wav):
    a, b = files((10, 1, 0), (10, 2, 0))
    with pytest.raises(ValueError, match="nchannels mismatch at child 1"):
        SegmentedSound([a, b])
    c = AudioFile(make_wav("c.wav", ramp(10), 44100), dtype="native")
    with pytest.raises(ValueError, match="samplerate mismatch"):
        SegmentedSound([a, c])


def test_start_comes_from_first_segment(files):
    a, b = files((48000, 1, 0), (48000, 1, 0))
    a._set_description(start_datetime=T0)
    snd = SegmentedSound([a, b])
    assert snd.start_datetime == T0
    assert snd.end_datetime == T0 + timedelta(seconds=2)


# --- SegmentedSound, with gaps ---------------------------------------------


def test_offsets_are_validated(files):
    a, b = files((100, 1, 0), (100, 1, 0))
    with pytest.raises(ValueError, match="first offset must be nonnegative"):
        SegmentedSound([a, b], [-1, 200])
    with pytest.raises(ValueError, match="before child 0 ends at frame 100"):
        SegmentedSound([a, b], [0, 99])
    with pytest.raises(ValueError, match="1 offsets for 2"):
        SegmentedSound([a, b], [0])


def test_gap_reads_raise_without_fill(files):
    a, b = files((100, 1, 0), (100, 1, 100))
    snd = SegmentedSound([a, b], [0, 300])
    assert snd.nframes == 400
    assert snd.coverage == (Extent(0, 100), Extent(300, 400))
    np.testing.assert_array_equal(snd.read_frames(0, 100), ramp(100))
    np.testing.assert_array_equal(snd.read_frames(300, 100), ramp(100, 1, 100))
    with pytest.raises(ValueError, match=r"unrecorded frames \[100, 110\)"):
        snd.read_frames(90, 20)
    with pytest.raises(ValueError, match=r"unrecorded frames \[150, 160\)"):
        snd.read_frames(150, 10)


def test_gap_reads_are_filled_when_asked(files):
    a, b = files((100, 2, 0), (100, 2, 100))
    snd = SegmentedSound([a, b], [0, 300], fill=-1)
    out = snd.read_frames(90, 220)
    np.testing.assert_array_equal(out[:10], ramp(100, 2)[90:])
    assert (out[10:210] == -1).all()
    np.testing.assert_array_equal(out[210:], ramp(10, 2, 100))
    assert (snd.read_frames(150, 10, 1) == -1).all()


def test_nan_fill_needs_a_float_dtype(make_wav):
    paths = [make_wav(f"{i}.wav", ramp(10)) for i in range(2)]
    ints = [AudioFile(p, dtype="native") for p in paths]
    with pytest.raises(ValueError, match="cannot be stored"):
        SegmentedSound(ints, [0, 20], fill=0.5)
    floats = [AudioFile(p) for p in paths]
    snd = SegmentedSound(floats, [0, 20], fill=float("nan"))
    assert np.isnan(snd.read_frames(10, 10)).all()


def test_from_datetimes_places_and_sorts(make_wav):
    def at(name, time):
        extra = bext_chunk("2025-05-03", time)
        return AudioFile(make_wav(name, ramp(48000), extra=extra), dtype="native")

    late, early = at("late.wav", "04:00:10"), at("early.wav", "04:00:00")
    snd = SegmentedSound.from_datetimes([late, early])
    assert snd.children == (early, late)
    assert snd.offsets == (0, 480000)
    assert snd.start_datetime == early.start_datetime
    when = early.start_datetime + timedelta(seconds=10.5)
    np.testing.assert_array_equal(snd.read_at(when, 0.001), ramp(48000)[24000:24048])
    with pytest.raises(ValueError, match="include unrecorded"):
        snd.read_at(early.start_datetime + timedelta(seconds=5), 0.001)


def test_from_datetimes_rejects_overlap_and_missing_times(make_wav, files):
    def at(name, time):
        extra = bext_chunk("2025-05-03", time)
        return AudioFile(make_wav(name, ramp(96000), extra=extra))

    with pytest.raises(ValueError, match="before child 0 ends"):
        SegmentedSound.from_datetimes(
            [at("a.wav", "04:00:00"), at("b.wav", "04:00:01")]
        )
    with pytest.raises(ValueError, match="needs a start_datetime"):
        SegmentedSound.from_datetimes(files((10, 1, 0)))


def test_nested_composition(files):
    a, b, c, d = files((100, 1, 0), (100, 1, 1000), (50, 1, 100), (50, 1, 1100))
    snd = SegmentedSound([ChannelStackSound([a, b]), ChannelStackSound([c, d])])
    expected = np.concatenate([ramp(150), ramp(150, 1, 1000)], axis=1)
    np.testing.assert_array_equal(snd.read_frames(), expected)
    np.testing.assert_array_equal(snd.read_frames(90, 20, 1), expected[90:110, 1])


# --- SegmentedSound, one child used more than once --------------------------


@pytest.mark.parametrize("suffix", [".wav", ".flac"])  # native and libsndfile
def test_child_may_appear_more_than_once(tmp_path, suffix):
    """A stimulus series: two sounds repeated in some order, with pauses."""
    standard_data, oddball_data = ramp(30, 1, 0), ramp(20, 1, 1000)
    sf.write(str(tmp_path / f"s{suffix}"), standard_data, 48000, subtype="PCM_16")
    sf.write(str(tmp_path / f"o{suffix}"), oddball_data, 48000, subtype="PCM_16")
    standard = AudioFile(tmp_path / f"s{suffix}", dtype="native")
    oddball = AudioFile(tmp_path / f"o{suffix}", dtype="native")
    order = [standard, standard, oddball, standard, oddball]
    offsets = [0, 40, 80, 110, 150]
    snd = SegmentedSound(order, offsets, fill=0)

    expected = np.zeros((170, 1), dtype=np.int16)
    for child, offset in zip(order, offsets, strict=True):
        data = standard_data if child is standard else oddball_data
        expected[offset : offset + len(data)] = data
    assert snd.nframes == 170
    np.testing.assert_array_equal(snd.read_frames(), expected)
    np.testing.assert_array_equal(snd.read_frames(25, 100), expected[25:125])

    snd.close()  # closes each repeated child more than once
    snd.close()
    if suffix == ".flac":  # the native reader holds no handle between reads
        for child in (standard, oddball):
            with pytest.raises(ValueError, match="closed"):
                child.read_frames(0, 1)
