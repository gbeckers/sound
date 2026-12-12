"""One recorded timeline and one outer gap policy, independent of nesting."""

from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
import soundfile as sf
from conftest import wav_bytes
from test_sound_base import ArraySound

from sound import (
    Annotation,
    AudioFile,
    ChannelStackSound,
    Extent,
    SegmentedSound,
    open_sound,
    read_raven_selections,
    write_raven_selections,
    write_sidecar,
)


class RecordedArray(ArraySound):
    """Fails if a composite delegates an unrecorded interval to a child."""

    def __init__(self, values, **kwargs):
        super().__init__(values, samplerate=1000, **kwargs)
        self.reads = []

    def _read(self, start, stop, channels):
        assert any(e.start <= start < stop <= e.stop for e in self.coverage)
        self.reads.append((start, stop))
        return super()._read(start, stop, channels)


def test_common_coverage_is_canonical_and_independent_of_file_boundaries():
    first = RecordedArray(np.arange(3, dtype=np.int16)[:, None])
    second = RecordedArray(np.arange(3, 10, dtype=np.int16)[:, None])
    whole = RecordedArray(np.arange(10, dtype=np.int16)[:, None])
    split = SegmentedSound([first, second])
    stack = ChannelStackSound([split, whole])
    assert stack.coverage == (Extent(0, 10),)
    np.testing.assert_array_equal(
        stack.read_frames(), np.tile(np.arange(10)[:, None], (1, 2))
    )
    assert first.reads == [(0, 3)] and second.reads == [(0, 7)]


def test_channel_specific_gaps_are_rejected_even_when_filled():
    left = RecordedArray(
        np.zeros((10, 1)), coverage=[Extent(0, 3), Extent(6, 10)], fill=0
    )
    right = RecordedArray(
        np.zeros((10, 1)), coverage=[Extent(0, 4), Extent(7, 10)], fill=0
    )
    with pytest.raises(ValueError, match="coverage mismatch at child 1"):
        ChannelStackSound([left, right], fill=0)
    assert left.reads == right.reads == []


@pytest.mark.parametrize("outer", ["stack", "segments"])
def test_outer_policy_overrides_child_fill_and_keeps_coverage(outer):
    values = np.arange(10, dtype=np.float32)[:, None]
    child = RecordedArray(values, coverage=[Extent(0, 3), Extent(6, 10)], fill=-5)
    cls = ChannelStackSound if outer == "stack" else SegmentedSound
    strict = cls([child])
    assert strict.fill is None and strict.coverage == child.coverage
    with pytest.raises(ValueError, match=r"unrecorded frames \[3, 6\)"):
        strict.read_frames()
    assert child.reads == []  # strict failure happens before any samples are read
    np.testing.assert_array_equal(child.read_frames(3, 3), np.full((3, 1), -5))
    filled = cls([child], fill=9)
    expected = values.copy()
    expected[3:6] = 9
    np.testing.assert_array_equal(filled.read_frames(), expected)
    assert filled.coverage == child.coverage == (Extent(0, 3), Extent(6, 10))
    assert child.reads == [(0, 3), (6, 10)]


@pytest.mark.parametrize("dtype", ["native", "auto", "float64"])
@pytest.mark.parametrize("suffix", ["wav", "flac"])
@pytest.mark.parametrize("fill", [None, -7])
def test_recorder_layouts_agree_for_every_small_window(tmp_path, dtype, suffix, fill):
    # Unequal part lengths (3, 5, 2), but equal channel lengths within each part.
    # Gaps are [3, 6) and [11, 12); expected values are built independently.
    offsets = [0, 6, 12]
    cuts = [(0, 3), (3, 8), (8, 10)]
    codes = np.column_stack((np.arange(10, 20), np.arange(110, 120))).astype(np.int16)
    recorded = np.zeros(14, dtype=bool)
    with ExitStack() as context:
        channels = [[], []]
        for channel in range(2):
            for part, (first, last) in enumerate(cuts):
                path = tmp_path / f"part{part}_ch{channel}.{suffix}"
                if suffix == "wav":
                    path.write_bytes(wav_bytes(codes[first:last, channel], 1000))
                else:
                    sf.write(path, codes[first:last, channel], 1000, subtype="PCM_16")
                channels[channel].append(
                    context.enter_context(AudioFile(path, dtype=dtype))
                )
        by_part = SegmentedSound(
            [ChannelStackSound([channels[0][i], channels[1][i]]) for i in range(3)],
            offsets,
            fill=fill,
        )
        by_channel = ChannelStackSound(
            [
                SegmentedSound(parts, offsets, fill=100 + i)
                for i, parts in enumerate(channels)
            ],
            fill=fill,
        )
        expected = np.full((14, 2), 0 if fill is None else fill, dtype=by_part.dtype)
        for offset, (first, last) in zip(offsets, cuts, strict=True):
            recorded[offset : offset + last - first] = True
            data = codes[first:last] if dtype == "native" else codes[first:last] / 32768
            expected[offset : offset + last - first] = data
        for sound in (by_part, by_channel):
            assert sound.coverage == (Extent(0, 3), Extent(6, 11), Extent(12, 14))
            assert sound.nframes == 14
            for start in range(15):
                for stop in range(start, 15):
                    for selection in (None, 0, [1, 0, 1], []):
                        if (
                            selection != []
                            and fill is None
                            and not recorded[start:stop].all()
                        ):
                            with pytest.raises(ValueError, match="include unrecorded"):
                                sound.read_frames(start, stop - start, selection)
                        else:
                            actual = sound.read_frames(start, stop - start, selection)
                            wanted = (
                                expected[start:stop]
                                if selection is None
                                else expected[start:stop, selection]
                            )
                            assert actual.dtype == sound.dtype
                            np.testing.assert_array_equal(actual, wanted)


def test_shifted_nested_coverage_handles_leading_trailing_and_empty_children():
    empty = RecordedArray(np.empty((0, 1), dtype=np.float32))
    child = RecordedArray(
        np.arange(6, dtype=np.float32)[:, None],
        coverage=[Extent(1, 3), Extent(4, 5)],
        fill=99,
    )
    sound = SegmentedSound([empty, child, empty], offsets=[0, 2, 10], fill=-1)
    assert sound.nframes == 10
    assert sound.coverage == (Extent(3, 5), Extent(6, 7))
    expected = np.full((10, 1), -1, dtype=np.float32)
    expected[3:5] = child.array[1:3]
    expected[6:7] = child.array[4:5]
    np.testing.assert_array_equal(sound.read_frames(), expected)
    assert child.reads == [(1, 3), (4, 5)] and empty.reads == []


def test_nan_fill_does_not_replace_recorded_nan_or_zero():
    values = np.array([0, np.nan, 2, 3, 4], dtype=np.float32)[:, None]
    child = RecordedArray(values, coverage=[Extent(0, 2), Extent(4, 5)], fill=7)
    filled = ChannelStackSound([child], fill=np.nan)
    np.testing.assert_array_equal(
        filled.read_frames()[:, 0], [0, np.nan, np.nan, np.nan, 4]
    )
    zero = SegmentedSound([filled], fill=0)
    np.testing.assert_array_equal(zero.read_frames()[:, 0], [0, np.nan, 0, 0, 4])
    assert zero.coverage == child.coverage


def test_all_gap_and_zero_frame_sounds_never_read_children():
    child = RecordedArray(np.zeros((4, 1), dtype=np.float32), coverage=[], fill=5)
    strict = ChannelStackSound([child])
    with pytest.raises(ValueError, match=r"unrecorded frames \[0, 4\)"):
        strict.read_frames()
    assert strict.read_frames(channels=[]).shape == (4, 0)
    np.testing.assert_array_equal(
        SegmentedSound([child], fill=-1).read_frames(), -np.ones((4, 1))
    )
    assert child.reads == []
    empty = RecordedArray(np.empty((0, 1), dtype=np.float32))
    for sound in (ChannelStackSound([empty]), SegmentedSound([empty])):
        assert sound.coverage == () and sound.read_frames().shape == (0, 1)
    assert empty.reads == []


def test_read_at_blocks_and_strided_windows_use_outer_policy():
    values = np.arange(14, dtype=np.float32)[:, None]
    anchor = datetime(2025, 1, 1, tzinfo=UTC)
    child = RecordedArray(
        values, coverage=[Extent(0, 3), Extent(6, 11), Extent(12, 14)], fill=77
    )
    strict = ChannelStackSound([child], start_datetime=anchor)
    # Non-overlapping windows may skip a gap without reading it.
    windows = strict.read_strided_frames(0, 2, 12, 2, channels=0)
    np.testing.assert_array_equal(windows, [[0, 1], [12, 13]])
    with pytest.raises(ValueError, match="include unrecorded"):
        strict.read_strided_frames(1, 3, 1, 2)
    filled = SegmentedSound([strict], fill=-1)
    expected = values.copy()
    expected[3:6] = -1
    expected[11:12] = -1
    np.testing.assert_array_equal(np.concatenate(list(filled.iter_blocks(4))), expected)
    np.testing.assert_array_equal(
        filled.read_at(anchor + timedelta(milliseconds=2), 0.006), expected[2:8]
    )
    np.testing.assert_array_equal(
        filled.read_strided_frames(1, 3, 1, 2, channels=0),
        np.array([expected[1:4, 0], expected[2:5, 0]]),
    )


@pytest.mark.filterwarnings("error")
def test_mixed_precision_fill_uses_the_promoted_dtype():
    narrow = RecordedArray(np.zeros((3, 1), dtype=np.float32), coverage=[Extent(0, 1)])
    wide = RecordedArray(np.zeros((3, 1), dtype=np.float64), coverage=[Extent(0, 1)])
    with pytest.raises(ValueError, match="cannot be stored"):
        ChannelStackSound([narrow], fill=1e100)
    stack = ChannelStackSound([narrow, wide], fill=1e100)
    assert stack.dtype == np.dtype("float64")
    assert (stack.read_frames(1, 2) == 1e100).all()
    assert stack.read_frames(0, 1, channels=[0]).dtype == stack.dtype


@pytest.mark.parametrize("cls", [SegmentedSound, ChannelStackSound])
@pytest.mark.parametrize("fill", [0.5, 40000, np.nan, np.inf, -np.inf])
def test_integer_gap_fill_must_be_representable(cls, fill):
    child = RecordedArray(np.zeros((3, 1), dtype=np.int16), coverage=[Extent(0, 1)])
    with pytest.raises(ValueError, match="cannot be stored"):
        cls([child], fill=fill)


def test_writing_uses_shared_coverage_and_outer_fill(tmp_path):
    values = np.array([100, 200, 300, 400, 500, 600], dtype=np.int16)[:, None]
    child = RecordedArray(values, coverage=[Extent(0, 2), Extent(4, 6)], fill=77)
    stack = ChannelStackSound([child, child])
    with pytest.raises(ValueError, match="include unrecorded"):
        stack.write(tmp_path / "strict.wav")
    assert child.reads == []
    output = stack.write(tmp_path / "explicit.wav", fill=0).audio_path
    outer = SegmentedSound([stack], fill=-1)
    overridden = outer.write(tmp_path / "override.wav", fill=0).audio_path
    default = outer.write(tmp_path / "default.wav").audio_path
    for path, fill in ((output, 0), (overridden, 0), (default, -1)):
        with AudioFile(path, dtype="native") as written:
            expected = np.tile(values, (1, 2))
            expected[2:4] = fill
            np.testing.assert_array_equal(written.read_frames(), expected)
            # Export materializes fill values as stored samples in a new file.
            assert written.coverage == (Extent(0, 6),)
    assert stack.coverage == outer.coverage == child.coverage


def test_raven_timeline_skips_nested_gaps_regardless_of_fill(tmp_path):
    child = RecordedArray(
        np.zeros((10, 1)), coverage=[Extent(0, 3), Extent(6, 10)], fill=77
    )
    stack = ChannelStackSound([child, child], fill=9)
    sound = SegmentedSound([stack], fill=np.nan)
    annotations = [
        Annotation(1, 8, label="across gap"),
        Annotation(6, 8, channel=1, label="after gap"),
    ]
    target = tmp_path / "raven.txt"
    write_raven_selections(target, annotations, sound)
    rows = target.read_text().splitlines()
    assert rows[1].split("\t")[3:5] == ["0.001000000", "0.005000000"]
    assert rows[2].split("\t")[3:5] == ["0.003000000", "0.005000000"]
    back = read_raven_selections(target, sound)
    assert [(a.start, a.stop) for a in back] == [(1, 8), (6, 8)]


def test_custom_coverage_is_normalized_and_validated():
    values = np.zeros((10, 1))
    sound = RecordedArray(
        values, coverage=[Extent(np.int64(0), 2), Extent(2, 4), Extent(7, 10)]
    )
    assert sound.coverage == (Extent(0, 4), Extent(7, 10))
    for coverage in (
        [Extent(0, 0)],
        [Extent(-1, 2)],
        [Extent(0, 11)],
        [Extent(3, 5), Extent(1, 2)],
        [Extent(0, 4), Extent(3, 5)],
    ):
        with pytest.raises(ValueError, match="coverage"):
            RecordedArray(values, coverage=coverage)
    for start in (0.5, False, np.bool_(False)):
        with pytest.raises(TypeError, match=r"Extent\.start"):
            RecordedArray(values, coverage=[Extent(start, 3)])


@pytest.mark.parametrize("files", [1, 2])
def test_single_segment_sidecar_keeps_root_fill(tmp_path, files):
    paths = []
    for channel in range(files):
        path = tmp_path / f"ch{channel}.wav"
        path.write_bytes(wav_bytes(np.arange(3, dtype=np.int16), 1000))
        paths.append(path)
    sidecar = write_sidecar([paths], path=tmp_path / "recording.sound.yaml", fill=9)
    with open_sound(sidecar) as sound:
        assert sound.fill == 9
        assert sound.coverage == (Extent(0, 3),)


@pytest.mark.parametrize("fill", [0.5, 40000, np.nan, np.inf, -np.inf])
def test_explicit_writer_fill_obeys_the_same_dtype_rules(tmp_path, fill):
    child = RecordedArray(np.zeros((3, 1), dtype=np.int16), coverage=[Extent(0, 1)])
    stack = ChannelStackSound([child])
    with pytest.raises(ValueError, match="cannot be stored"):
        stack.write(tmp_path / "invalid.wav", fill=fill)
    assert not (tmp_path / "invalid.wav").exists()


@pytest.mark.filterwarnings("error")
def test_numpy_fill_scalars_do_not_round_integer_bounds_during_validation():
    child = RecordedArray(np.zeros((3, 1), dtype=np.int32), coverage=[Extent(0, 1)])
    # float32 rounds this positive maximum up to 2**31, which must be rejected.
    with pytest.raises(ValueError, match="cannot be stored"):
        SegmentedSound([child], fill=np.float32(2**31 - 1))
    sound = ChannelStackSound([child], fill=np.float64(2**31 - 1))
    np.testing.assert_array_equal(
        sound.read_frames(1, 2), np.full((2, 1), 2**31 - 1, dtype=np.int32)
    )
