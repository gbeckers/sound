"""Physical values from known amplitudes and declared channel scales."""

from datetime import UTC, datetime

import numpy as np
import pytest
from test_sound_base import ArraySound

from sound import (
    AudioFile,
    Channel,
    ChannelStackSound,
    SampleFormat,
    SegmentedSound,
    open_sound,
    write_sidecar,
)


@pytest.mark.parametrize("dtype", ["float32", "float64"])
def test_physical_values_across_read_methods(dtype):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    values = np.array([[0, -1], [0.5, 0.25], [-0.5, 1.5], [2, -2]], dtype=dtype)
    snd = ArraySound(
        values,
        samplerate=4,
        start_datetime=start,
        channels=[Channel("mic", 2.5, "Pa"), Channel("sensor", -4, "V")],
    )
    expected = np.array([[0, 4], [1.25, -1], [-1.25, -6], [5, 8]], dtype=dtype)
    assert snd.is_calibrated
    assert snd.read_frames(calibrated=True).dtype == values.dtype
    np.testing.assert_array_equal(snd.read_frames(calibrated=True), expected)
    np.testing.assert_array_equal(
        snd.read_at(start, 0.5, 1, calibrated=True), expected[:2, 1]
    )
    blocks = list(snd.iter_blocks(3, channels=iter([1, 0, 1]), calibrated=True))
    np.testing.assert_array_equal(np.concatenate(blocks), expected[:, [1, 0, 1]])
    for hop in (1, 2):
        windows = snd.read_strided_frames(0, 2, hop, channels=[1, 0], calibrated=True)
        np.testing.assert_array_equal(
            windows, [expected[i : i + 2, ::-1] for i in range(0, 3, hop)]
        )
        if hop == 1:
            assert not windows.flags.writeable
    np.testing.assert_array_equal(snd.read_frames(), values)


@pytest.mark.parametrize(
    "scale,unit",
    [
        (None, None),
        (None, "Pa"),
        (1, None),
        (1, ""),
        (1, "  "),
        (1, 42),
        (0, "Pa"),
        (-0.0, "Pa"),
        (np.nan, "Pa"),
        (np.inf, "Pa"),
        (-np.inf, "Pa"),
        (True, "Pa"),
        ("1", "Pa"),
        (1j, "Pa"),
    ],
)
def test_only_selected_channels_need_complete_calibration(scale, unit):
    bad = Channel("sync", scale, unit)
    good = Channel("mic", np.float32(-2), "Pa")
    snd = ArraySound(np.ones((3, 2)), channels=[bad, good])
    assert not snd.is_calibrated and not bad.is_calibrated
    assert good.is_calibrated is True
    np.testing.assert_array_equal(
        snd.read_frames(channels=1, calibrated=True), [-2] * 3
    )
    np.testing.assert_array_equal(snd.read_frames(channels=0), [1] * 3)
    assert snd.read_frames(channels=[], calibrated=True).shape == (3, 0)
    with pytest.raises(ValueError, match=r"channel 0 .*sync"):
        snd.read_frames(channels=[1, 0], calibrated=True)


def test_validate_before_io_including_empty_requests(monkeypatch):
    snd = ArraySound(np.ones((3, 1)))
    monkeypatch.setattr(snd, "_read", lambda *args: pytest.fail("unexpected read"))
    with pytest.raises(TypeError, match="calibrated"):
        snd.read_frames(calibrated="False")
    with pytest.raises(ValueError, match="channel 0"):
        snd.read_frames(calibrated=True)
    with pytest.raises(ValueError, match="channel 0"):
        snd.read_frames(count=0, calibrated=True)
    with pytest.raises(ValueError, match="channel 0"):
        snd.read_strided_frames(0, 5, 1, calibrated=True)
    with pytest.raises(ValueError, match="channel 0"):
        list(snd.iter_blocks(1, stop=0, calibrated=True))


@pytest.mark.parametrize("scale", [1e-60, -1e45])
def test_scale_must_be_usable_in_read_dtype(scale):
    channels = [Channel("mic", scale, "Pa")]
    narrow = ArraySound(np.ones((1, 1), dtype="float32"), channels=channels)
    wide = ArraySound(np.ones((1, 1)), channels=channels)
    assert narrow.is_calibrated and wide.is_calibrated
    with pytest.raises(ValueError, match="float32"):
        narrow.read_frames(calibrated=True)
    assert wide.read_frames(calibrated=True)[0, 0] == scale


def test_decoded_float_and_nonfinite_samples():
    values = np.array([0.0, -0.0, np.inf, -np.inf, np.nan])[:, None]
    snd = ArraySound(
        values,
        channels=[Channel("mic", -2, "Pa")],
        sample_format=SampleFormat("decoded", 64),
    )
    out = snd.read_frames(channels=0, calibrated=True)
    np.testing.assert_array_equal(out, [-0.0, 0.0, -np.inf, np.inf, np.nan])
    assert np.signbit(out[0]) and not np.signbit(out[1])


def test_nested_overrides_and_fill_are_scaled_once():
    leaf = ArraySound(np.array([[0.5]]), channels=[Channel("mic", 3, "Pa")])
    pair = ChannelStackSound([leaf, leaf])
    snd = SegmentedSound(
        [pair, pair],
        [0, 2],
        fill=0.25,
        channels=[Channel("left", 2, "Pa"), Channel("right", -4, "Pa")],
    )
    np.testing.assert_array_equal(
        snd.read_frames(calibrated=True), [[1, -2], [0.5, -1], [1, -2]]
    )
    np.testing.assert_array_equal(pair.read_frames(calibrated=True), [[1.5, 1.5]])
    np.testing.assert_array_equal(
        snd.read_frames(), [[0.5, 0.5], [0.25, 0.25], [0.5, 0.5]]
    )
    assert snd.coverage == SegmentedSound([pair, pair], [0, 2]).coverage
    with pytest.raises(ValueError, match="unrecorded"):
        SegmentedSound([pair, pair], [0, 2]).read_frames(calibrated=True)


def test_pcm_sidecar_and_export_preserve_amplitudes(make_wav, tmp_path):
    path = make_wav("mic.wav", np.array([-16384, 0, 8192], dtype="int16"))
    sidecar = write_sidecar(path, channels=[Channel("mic", 4, "Pa")])
    with open_sound(sidecar, dtype="native") as snd:
        assert snd.is_calibrated
        with pytest.raises(ValueError, match="floating"):
            snd.read_frames(calibrated=True)
    with open_sound(path) as raw:
        assert not raw.is_calibrated
    with open_sound(sidecar) as snd:
        np.testing.assert_array_equal(
            snd.read_frames(calibrated=True), [[-2], [0], [1]]
        )
        export = snd.write(tmp_path / "out.wav")
    with open_sound(export.source_path) as reopened:
        np.testing.assert_array_equal(reopened.read_frames(), [[-0.5], [0], [0.25]])
        np.testing.assert_array_equal(
            reopened.read_frames(calibrated=True), [[-2], [0], [1]]
        )


def test_native_float_is_already_amplitude(make_wav):
    path = make_wav("float.wav", np.array([1.5, -0.5]), floating=True, bits=32)
    with AudioFile(path, dtype="native", channels=[Channel("mic", 2, "Pa")]) as snd:
        np.testing.assert_array_equal(snd.read_frames(calibrated=True), [[3], [-1]])
        np.testing.assert_array_equal(snd.read_frames(), [[1.5], [-0.5]])
