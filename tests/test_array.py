"""Public in-memory audio source and its interaction with other sounds."""

import numpy as np
import pytest

from sound import (
    ArraySound,
    AudioFile,
    Channel,
    ChannelStackSound,
    Extent,
    SampleFormat,
    SegmentedSound,
    Spectrogram,
)


@pytest.mark.parametrize(
    "dtype", ["int8", "uint8", "int16", "int32", "float32", "float64"]
)
def test_mono_preserves_values_and_dtype(dtype):
    samples = np.array([0, 1, 2], dtype=dtype)
    snd = ArraySound(samples, samplerate=47998.7)
    assert (snd.nframes, snd.nchannels, snd.samplerate) == (3, 1, 47998.7)
    assert snd.dtype == samples.dtype
    assert snd.sample_format == SampleFormat(
        "float" if dtype.startswith("float") else "pcm",
        samples.itemsize * 8,
        dtype == "uint8",
    )
    np.testing.assert_array_equal(snd.read_frames(), samples[:, None])
    np.testing.assert_array_equal(snd.read_frames(channels=0), samples)


def test_independent_storage_and_calibration():
    samples = np.arange(24, dtype="float32").reshape(4, 6)[::-1, ::3]
    original = samples.copy()
    metadata = {"usermetadata": {"label": "test"}}
    snd = ArraySound(
        samples,
        samplerate=8000,
        channels=[Channel("a", -2, "Pa"), Channel("b", 0.5, "Pa")],
        metadata=metadata,
        start_datetime="2026-01-01T00:00:00Z",
    )
    samples[:] = -1
    metadata["usermetadata"]["label"] = "changed"
    snd.read_frames()[:] = 0
    snd.read_frames(channels=[1, 0])[:] = 0
    assert snd.metadata["usermetadata"]["label"] == "test"
    assert snd.start_datetime.year == 2026
    np.testing.assert_array_equal(
        snd.read_frames(channels=[1, 0, 1], calibrated=True),
        original[:, [1, 0, 1]] * [0.5, -2, 0.5],
    )
    np.testing.assert_array_equal(snd.read_frames(), original)
    np.testing.assert_array_equal(
        snd.read_strided_frames(0, 3, 1, channels=0),
        original[[[0, 1, 2], [1, 2, 3]], 0],
    )


@pytest.mark.parametrize("shape", [(0,), (0, 1), (0, 3)])
def test_empty(shape):
    snd = ArraySound(
        np.empty(shape, dtype="int32"),
        samplerate=1,
        sample_format=SampleFormat("pcm", 24),
    )
    assert snd.read_frames().shape == (0, 3 if shape == (0, 3) else 1)


@pytest.mark.parametrize("shape", [(), (2, 0), (1, 2, 3)])
def test_invalid_shape(shape):
    with pytest.raises(ValueError, match="shape"):
        ArraySound(np.empty(shape), samplerate=1)


@pytest.mark.parametrize(
    "dtype", ["bool", "float16", "int64", "uint16", "complex64", "object"]
)
def test_unsupported_dtype(dtype):
    with pytest.raises(ValueError):
        ArraySound(np.zeros(4, dtype=dtype), samplerate=1)


def test_no_implicit_conversion():
    for samples in ([1.0, 2.0], np.ma.array([1.0, 2.0], mask=[False, True])):
        with pytest.raises(TypeError, match="unmasked NumPy array"):
            ArraySound(samples, samplerate=1)
    with pytest.raises(ValueError, match="sample_format"):
        ArraySound(
            np.zeros(4, dtype="int16"),
            samplerate=1,
            sample_format=SampleFormat("pcm", 24),
        )


@pytest.mark.parametrize("code", [-8388609, 8388608])
def test_pcm24_range(code):
    with pytest.raises(ValueError, match="PCM24"):
        ArraySound(
            np.array([code], dtype="int32"),
            samplerate=1,
            sample_format=SampleFormat("pcm", 24),
        )


@pytest.mark.parametrize("pcm", [True, False])
def test_wave_round_trip(tmp_path, pcm):
    codes = np.array([-8388608, -1, 0, 1, 8388607], dtype="int32")
    samples = codes if pcm else np.array([-1.5, 0.1, 2.25])
    fmt = SampleFormat("pcm", 24) if pcm else SampleFormat("float", 64)
    snd = ArraySound(samples, samplerate=48000, sample_format=fmt)
    path = tmp_path / "out.wav"
    snd.write(path)
    with AudioFile(path, dtype="native") as audio:
        assert audio.sample_format == fmt
        np.testing.assert_array_equal(audio.read_frames(channels=0), samples)


def test_gap_in_composite():
    mono = ArraySound(
        np.array([1.0, 99.0, 2.0]), samplerate=1, coverage=[Extent(0, 1), Extent(2, 3)]
    )
    with pytest.raises(ValueError, match="gap"):
        mono.read_frames()
    pair = ChannelStackSound([mono, mono])
    snd = SegmentedSound([pair, pair], fill=-1)
    assert snd.coverage == (Extent(0, 1), Extent(2, 4), Extent(5, 6))
    np.testing.assert_array_equal(snd.read_frames(channels=1), [1, -1, 2, 1, -1, 2])


def test_synthetic_tone():
    samples = 0.5 * np.cos(2 * np.pi * 1000 * np.arange(64) / 8000)
    snd = ArraySound(samples, samplerate=8000)
    row = Spectrogram(snd, window_frames=64).read_frames(32, 1, channels=0)
    peak = row.power[0].argmax()
    assert row.frequencies[peak] == 1000
    assert row.power[0, peak] == pytest.approx(0.25)
