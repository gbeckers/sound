"""Behaviour that every Sound gets from the base class."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from sound import Channel, Extent, Sound

T0 = datetime(2025, 5, 3, 4, 0, tzinfo=UTC)


class ArraySound(Sound):
    def __init__(self, array, samplerate=48000.0, **kwargs):
        super().__init__(
            samplerate=samplerate,
            nframes=array.shape[0],
            nchannels=array.shape[1],
            dtype=array.dtype,
            **kwargs,
        )
        self.array = array

    def _read(self, start, stop, channels):
        block = self.array[start:stop]
        return block.copy() if channels is None else block[:, channels]


@pytest.fixture
def data():
    return np.arange(60, dtype="int16").reshape(20, 3)


@pytest.fixture
def snd(data):
    return ArraySound(data, 47998.7, start_datetime=T0)


def test_properties(snd):
    assert snd.samplerate == 47998.7 and isinstance(snd.samplerate, float)
    assert (snd.nframes, snd.nchannels, snd.dtype) == (20, 3, np.dtype("int16"))
    assert snd.duration == pytest.approx(20 / 47998.7)
    assert snd.channel_names == ("ch0", "ch1", "ch2")
    assert snd.coverage == (Extent(0, 20),)
    assert dict(snd.metadata) == {}


def test_source_path(data, snd):
    assert snd.source_path is None
    given = ArraySound(data, source_path="recs/night.sound.yaml")
    assert given.source_path == Path("recs/night.sound.yaml")
    with pytest.raises(AttributeError):
        given.source_path = Path("other.wav")


@pytest.mark.parametrize("bad", [0, -1.0, float("nan"), float("inf")])
def test_rejects_bad_samplerate(data, bad):
    with pytest.raises(ValueError, match="samplerate"):
        ArraySound(data, bad)


def test_rejects_naive_start(data):
    with pytest.raises(ValueError, match="tz-aware"):
        ArraySound(data, start_datetime=datetime(2025, 5, 3))


def test_channel_descriptions(data):
    snd = ArraySound(data, channels=["a", Channel("b", 0.5, "Pa"), "c"])
    assert snd.channel_names == ("a", "b", "c")
    assert snd.channels[1].scale == 0.5 and snd.channels[1].unit == "Pa"
    with pytest.raises(ValueError, match="2 channel descriptions for 3"):
        ArraySound(data, channels=["a", "b"])


def test_read_frames_defaults_to_everything(snd, data):
    np.testing.assert_array_equal(snd.read_frames(), data)
    np.testing.assert_array_equal(snd.read_frames(15), data[15:])


def test_read_frames_channel_selection(snd, data):
    assert snd.read_frames(2, 5, 1).shape == (5,)
    np.testing.assert_array_equal(snd.read_frames(2, 5, 1), data[2:7, 1])
    np.testing.assert_array_equal(snd.read_frames(2, 5, [2, 0]), data[2:7][:, [2, 0]])
    np.testing.assert_array_equal(snd.read_frames(2, 5, [1]), data[2:7, 1:2])


def test_zero_length_reads_keep_their_shape(snd):
    assert snd.read_frames(20, 0).shape == (0, 3)
    assert snd.read_frames(0, 0, [1]).shape == (0, 1)
    assert snd.read_frames(0, 0, 1).shape == (0,)


@pytest.mark.parametrize("start, count", [(-1, 2), (19, 2), (21, 0), (0, -1)])
def test_out_of_range_reads_raise(snd, start, count):
    with pytest.raises(ValueError, match="outside"):
        snd.read_frames(start, count)


def test_bad_channel_raises(snd):
    with pytest.raises(ValueError, match="channel 3"):
        snd.read_frames(0, 1, 3)


def test_strided_overlapping(snd, data):
    w = snd.read_strided_frames(1, 6, 2, 4)
    assert w.shape == (4, 6, 3)
    for i in range(4):
        np.testing.assert_array_equal(w[i], data[1 + 2 * i : 7 + 2 * i])


def test_strided_sparse_and_single_channel(snd, data):
    w = snd.read_strided_frames(0, 3, 5, channels=2)
    assert w.shape == (4, 3)
    np.testing.assert_array_equal(w[3], data[15:18, 2])


def test_strided_default_count_is_what_fits(snd):
    assert snd.read_strided_frames(0, 4, 2).shape == (9, 4, 3)
    assert snd.read_strided_frames(0, 30, 2).shape == (0, 30, 3)
    assert snd.read_strided_frames(0, 30, 2, channels=0).shape == (0, 30)


def test_strided_too_many_windows_raises(snd):
    with pytest.raises(ValueError, match="outside"):
        snd.read_strided_frames(0, 4, 2, 10)


def test_iter_blocks(snd, data):
    blocks = list(snd.iter_blocks(8))
    assert [b.shape[0] for b in blocks] == [8, 8, 4]
    np.testing.assert_array_equal(np.concatenate(blocks), data)
    assert [b.shape for b in snd.iter_blocks(4, 2, 9, channels=0)] == [(4,), (3,)]


def test_time_conversion_round_trips(snd):
    assert snd.frame_at(T0) == 0
    assert snd.datetime_at(0) == T0
    assert snd.frame_at(snd.datetime_at(13)) == 13
    assert snd.end_datetime == snd.datetime_at(20)


def test_time_conversion_is_exact_far_into_a_fast_recording(data):
    snd = ArraySound(data, 500_000.0, start_datetime=T0)
    frame = 10 * 86400 * 500_000 + 1  # ten days in at 500 kHz
    assert snd.frame_at(snd.datetime_at(frame)) == frame


def test_read_at(snd, data):
    when = T0 + timedelta(seconds=5 / 47998.7)
    np.testing.assert_array_equal(snd.read_at(when, 3 / 47998.7), data[5:8])
    np.testing.assert_array_equal(
        snd.read_at(when, timedelta(seconds=3 / 47998.7), channels=0), data[5:8, 0]
    )
    with pytest.raises(ValueError, match="outside"):
        snd.read_at(T0 - timedelta(seconds=1), 0.0001)
    # A time without a zone is on the recording's clock, here UTC.
    np.testing.assert_array_equal(
        snd.read_at(when.replace(tzinfo=None), 3 / 47998.7), data[5:8]
    )


def test_time_methods_need_an_anchor(data):
    snd = ArraySound(data)
    assert snd.start_datetime is None and snd.end_datetime is None
    with pytest.raises(ValueError, match="no start_datetime"):
        snd.read_at(T0, 0.0001)


def test_context_manager_closes(data):
    closed = []

    class Closing(ArraySound):
        def close(self):
            closed.append(True)

    with Closing(data) as snd:
        assert isinstance(snd, Closing)
    assert closed == [True]


def test_browse_says_what_is_missing_without_the_programs(monkeypatch):
    import sys

    # A ``None`` entry makes the import fail as if the package were absent.
    monkeypatch.setitem(sys.modules, "soundexplorer", None)
    with pytest.raises(ImportError, match="needs the soundexplorer package"):
        ArraySound(np.zeros((4, 1)), 48000.0).browse()
