"""Segmented calibration is a description assertion, never a sample transform."""

from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from conftest import ramp

from sound import (
    AudioFile,
    Channel,
    ChannelStackSound,
    Segment,
    SegmentedSound,
    Sidecar,
    dump_sidecar,
    open_sound,
    sound_from_sidecar,
)


@pytest.fixture
def audio(make_wav):
    with ExitStack() as opened:
        count = 0

        def create(channels, *, dtype="native"):
            nonlocal count
            data = ramp(4, len(channels), first=count * 4)
            path = make_wav(f"part{count}.wav", data)
            count += 1
            return opened.enter_context(AudioFile(path, dtype=dtype, channels=channels))

        yield create


@pytest.mark.parametrize(
    "scale, unit",
    [(None, None), (0.25, "Pa"), (0.25, None), (None, "Pa"), (-0.25, "Pa"), (0, "Pa")],
)
def test_matching_calibration_and_different_names_are_accepted(audio, scale, unit):
    a = audio([Channel("early", scale, unit)])
    b = audio([Channel("later", scale, unit)])
    combined = SegmentedSound([a, b])
    assert combined.channels == a.channels
    np.testing.assert_array_equal(
        combined.read_frames(), np.concatenate([a.read_frames(), b.read_frames()])
    )


@pytest.mark.parametrize(
    "first, later",
    [
        (Channel("a", 0.1, "Pa"), Channel("b", 0.2, "Pa")),
        (Channel("a", 0.1, "Pa"), Channel("b", np.nextafter(0.1, 1), "Pa")),
        (Channel("a", 0.1, "Pa"), Channel("b", 0.1, "mPa")),
        (Channel("a", 0.1, "Pa"), Channel("b", 0.1, "pascal")),
        (Channel("a", 0.1, "Pa"), Channel("b")),
        (Channel("a"), Channel("b", 0.1, "Pa")),
        (Channel("a", 1, None), Channel("b")),
        (Channel("a", None, "Pa"), Channel("b")),
        (Channel("a", 0.1, "Pa"), Channel("b", 0.1, None)),
    ],
)
def test_mismatches_identify_child_channel_and_both_descriptions(audio, first, later):
    a = audio([Channel("ok"), first])
    b = audio([Channel("ok"), first])
    c = audio([Channel("ok"), later])
    with pytest.raises(
        ValueError, match="calibration mismatch at child 2, channel 1"
    ) as err:
        SegmentedSound([a, b, c])
    message = str(err.value)
    for channel in (first, later):
        assert f"scale={channel.scale!r}, unit={channel.unit!r}" in message
    assert "does not rescale samples" in message


@pytest.mark.parametrize("dtype", ["native", "auto"])
@pytest.mark.parametrize("override", [[Channel("result", 0.3, "Pa")], ["result"]])
def test_explicit_replacement_does_not_rescale_or_change_children(
    audio, dtype, override
):
    a = audio([Channel("a", 0.1, "Pa")], dtype=dtype)
    b = audio([Channel("b", 0.2, "mPa")], dtype=dtype)
    before = (a.channels, b.channels)
    expected = np.concatenate([a.read_frames(), b.read_frames()])
    combined = SegmentedSound([a, b], channels=override)
    assert combined.channels == tuple(
        Channel(c) if isinstance(c, str) else c for c in override
    )
    np.testing.assert_array_equal(combined.read_frames(), expected)
    assert combined.dtype == a.dtype
    assert (a.channels, b.channels) == before
    with pytest.raises(ValueError, match="calibration mismatch"):
        SegmentedSound([a, b])


@pytest.mark.parametrize("override", [[], ["one", "two"]])
def test_override_still_requires_correct_channel_count(audio, override):
    a = audio([Channel("a", 0.1, "Pa")])
    b = audio([Channel("b", 0.2, "Pa")])
    with pytest.raises(ValueError, match="channel descriptions for 1 channels"):
        SegmentedSound([a, b], channels=override)


def test_from_datetimes_checks_calibration_and_accepts_explicit_override(audio):
    a = audio([Channel("a", 0.1, "Pa")])
    b = audio([Channel("b", 0.2, "Pa")])
    start = datetime(2026, 1, 1, tzinfo=UTC)
    a._set_description(start_datetime=start)
    b._set_description(start_datetime=start + timedelta(seconds=1))
    with pytest.raises(ValueError, match="calibration mismatch at child 1, channel 0"):
        SegmentedSound.from_datetimes([b, a])
    combined = SegmentedSound.from_datetimes([b, a], channels=["uncalibrated"])
    assert combined.children == (a, b)
    assert combined.channels == (Channel("uncalibrated"),)


def test_stacked_channels_may_differ_but_corresponding_segments_must_agree(audio):
    left = Channel("left", 0.1, "Pa")
    right = Channel("right", 2, "V")
    a, b = audio([left]), audio([right])
    c, d = audio([left]), audio([right])
    early, late = ChannelStackSound([a, b]), ChannelStackSound([c, d])
    combined = SegmentedSound([early, late])
    assert combined.channels == (left, right)
    expected = np.concatenate([early.read_frames(), late.read_frames()])
    np.testing.assert_array_equal(combined.read_frames(), expected)
    swapped = ChannelStackSound([d, c])
    with pytest.raises(ValueError, match="calibration mismatch at child 1, channel 0"):
        SegmentedSound([early, swapped])


def test_nested_segments_compare_advertised_calibration(audio):
    a = audio([Channel("a", 0.1, "Pa")])
    b = audio([Channel("b", 0.2, "Pa")])
    c = audio([Channel("c", 0.3, "Pa")])
    inner = SegmentedSound([a, b], channels=c.channels)
    outer = SegmentedSound([inner, c])
    assert outer.channels == c.channels
    np.testing.assert_array_equal(
        outer.read_frames(),
        np.concatenate([a.read_frames(), b.read_frames(), c.read_frames()]),
    )
    with pytest.raises(ValueError, match="calibration mismatch"):
        SegmentedSound([inner, a])


@pytest.mark.parametrize(
    "override", [None, (Channel("result", 0.3, "Pa"),), (Channel("plain"),)]
)
def test_sidecar_overrides_are_applied_before_segment_checks(
    audio, tmp_path, monkeypatch, override
):
    # AudioFile does not currently harvest calibration factors from WAVE.
    # Supply descriptions at that boundary to test sidecar orchestration.
    import sound._sidecar as implementation

    a = audio([Channel("a", 0.1, "Pa")])
    b = audio([Channel("b", 0.2, "Pa")])
    real_audiofile = implementation.AudioFile
    descriptions = {a.path: a.channels, b.path: b.channels}

    class DescribedFile(real_audiofile):
        def __init__(self, path, **kwargs):
            super().__init__(path, channels=descriptions[path], **kwargs)

    monkeypatch.setattr(implementation, "AudioFile", DescribedFile)
    sc = Sidecar((Segment((a.path.name,)), Segment((b.path.name,))), channels=override)
    if override is None:
        with pytest.raises(
            ValueError, match="calibration mismatch at segment 1, channel 0"
        ):
            sound_from_sidecar(sc, tmp_path, dtype="native")
    else:
        with sound_from_sidecar(sc, tmp_path, dtype="native") as combined:
            assert combined.channels == override
            np.testing.assert_array_equal(
                combined.read_frames(),
                np.concatenate([a.read_frames(), b.read_frames()]),
            )


def test_explicit_calibration_survives_audio_and_sidecar_save(audio, tmp_path):
    a = audio([Channel("a", 0.1, "Pa")])
    b = audio([Channel("b", 0.2, "Pa")])
    replacement = (Channel("result", 0.3, "Pa"),)
    combined = SegmentedSound([a, b], channels=replacement)
    expected = combined.read_frames()
    output = combined.write(tmp_path / "combined.wav")
    with open_sound(output.source_path, dtype="native") as reopened:
        assert reopened.channels == replacement
        np.testing.assert_array_equal(reopened.read_frames(), expected)
    sidecar_path = tmp_path / "parts.sound.yaml"
    dump_sidecar(
        Sidecar(
            (Segment((a.path.name,)), Segment((b.path.name,))), channels=replacement
        ),
        sidecar_path,
    )
    with open_sound(sidecar_path, dtype="native") as reopened:
        assert reopened.channels == replacement
        np.testing.assert_array_equal(reopened.read_frames(), expected)
