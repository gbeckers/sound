"""Integer contracts, exact text parsing, and rejection before sample I/O."""

import json
import pickle
import struct
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
import soundfile as sf
from conftest import chunk, wav_bytes

from sound import (
    Annotation,
    AudioFile,
    Box,
    Extent,
    SampleFormat,
    SegmentedSound,
    Sound,
    get_read_threads,
    read_annotations,
    read_raven_selections,
    set_read_threads,
    write_annotations,
)
from sound._annotations import _number
from sound._indices import as_index
from sound.audiofile._pipeline import read_threads


class Index:
    def __init__(self, value):
        self.value = value

    def __index__(self):
        return self.value


class IntOnly:
    def __int__(self):
        return 1


BAD = [
    0.5,
    1.0,
    True,
    np.bool_(False),
    "1",
    complex(1),
    np.nan,
    np.inf,
    -np.inf,
    IntOnly(),
]


class ProbeSound(Sound):
    def __init__(self, nframes=20, nchannels=2, dtype="float32", **kwargs):
        super().__init__(
            samplerate=1000,
            nframes=nframes,
            nchannels=nchannels,
            dtype=dtype,
            **kwargs,
        )
        self.reads = []

    def _read(self, start, stop, channels):
        assert type(start) is int and type(stop) is int
        self.reads.append((start, stop, channels))
        width = self.nchannels if channels is None else len(channels)
        return np.full((stop - start, width), 0.5, dtype=self.dtype)


@pytest.mark.parametrize(
    "value", [2, np.int32(2), np.int64(2), np.uint64(2), Index(2), np.array(2)]
)
def test_index_protocol_accepts_integers_without_coercion(value):
    assert as_index(value, "position") == 2
    assert type(as_index(value, "position")) is int
    sound = ProbeSound(nframes=Index(20), nchannels=Index(2))
    assert sound.read_frames(value, value, channels=Index(1)).shape == (2,)
    assert sound.read_frames(value, value, channels=[Index(1), np.int64(0)]).shape == (
        2,
        2,
    )


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["start", "count", "channel", "channel_entry"])
def test_read_indices_reject_invalid_types_before_reading(bad, field):
    sound = ProbeSound()
    args = {"start": 0, "count": 1, "channels": None}
    if field == "channel":
        args["channels"] = bad
    elif field == "channel_entry":
        args["channels"] = [0, bad]
    else:
        args[field] = bad
    with pytest.raises(TypeError, match="channels" if "channel" in field else field):
        sound.read_frames(**args)
    assert sound.reads == []


@pytest.mark.parametrize(
    "channels",
    ["10", b"10", {0: "left"}, {0, 1}, [[0]], np.array([[0, 1]]), np.array([True])],
)
def test_channels_must_be_ordered_integer_entries(channels):
    sound = ProbeSound()
    with pytest.raises(TypeError, match="channels"):
        sound.read_frames(channels=channels)
    assert sound.reads == []


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["nframes", "nchannels", "offset", "coverage"])
def test_constructed_frame_metadata_requires_integer_types(bad, field):
    if field in ("nframes", "nchannels"):
        with pytest.raises(TypeError, match=field):
            ProbeSound(**{field: bad})
    elif field == "offset":
        with pytest.raises(TypeError, match=r"offsets\[1\]"):
            SegmentedSound([ProbeSound(3), ProbeSound(3)], offsets=[0, bad])
    else:
        with pytest.raises(TypeError, match=r"coverage|Extent.start"):
            ProbeSound(coverage=[Extent(bad, 4)])


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["start", "window_size", "hop_size", "n_windows"])
def test_window_indices_are_validated_even_for_empty_results(bad, field):
    sound = ProbeSound()
    args = {"start": 0, "window_size": 2, "hop_size": 1, "n_windows": 0}
    args[field] = bad
    with pytest.raises(TypeError, match=field):
        sound.read_strided_frames(**args)
    assert sound.reads == []


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["start", "stop", "blocksize"])
def test_block_indices_are_validated_even_for_empty_results(bad, field):
    sound = ProbeSound()
    args = {"start": 0, "stop": 0, "blocksize": 2}
    args[field] = bad
    with pytest.raises(TypeError, match=field):
        list(sound.iter_blocks(**args))
    assert sound.reads == []


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["start", "stop", "channel"])
def test_invalid_write_indices_do_not_touch_files(tmp_path, bad, field):
    target = tmp_path / "output.wav"
    target.write_bytes(b"existing output")
    sound = ProbeSound()
    args = {"start": 0, "stop": 2, "channels": None, "overwrite": True}
    args["channels" if field == "channel" else field] = bad
    with pytest.raises(TypeError, match="channels" if field == "channel" else field):
        sound.write(target, **args)
    assert target.read_bytes() == b"existing output"
    assert set(tmp_path.iterdir()) == {target} and sound.reads == []


def test_numpy_unsigned_arithmetic_cannot_wrap_bounds():
    sound = ProbeSound()
    huge = np.uint64(2**64 - 1)
    for read in (
        lambda: sound.read_frames(huge, np.uint64(2)),
        lambda: sound.read_frames(0, 1, channels=[huge]),
        lambda: sound.read_strided_frames(0, 1, huge, 2),
        lambda: sound.read_strided_frames(0, 1, 1, huge),
        lambda: list(sound.iter_blocks(1, 0, huge)),
    ):
        with pytest.raises(ValueError, match=r"outside|out of range"):
            read()
    assert sound.reads == []
    large = ProbeSound(nframes=huge, nchannels=np.int64(1))
    assert type(large.nframes) is int and large.nframes == 2**64 - 1
    large.read_frames(np.uint64(2**63), np.uint64(2))
    assert large.reads == [(2**63, 2**63 + 2, None)]


def test_empty_operations_still_validate_ranges_and_channels():
    sound = ProbeSound()
    for read in (
        lambda: sound.read_frames(21, 0),
        lambda: sound.read_frames(0, 0, channels=[2]),
        lambda: sound.read_strided_frames(-1, 2, 1, 0),
        lambda: sound.read_strided_frames(21, 2, 1, 0),
        lambda: sound.read_strided_frames(0, 2, 1, 0, channels=[2]),
        lambda: list(sound.iter_blocks(2, 5, 4)),
        lambda: list(sound.iter_blocks(2, 21, 21)),
        lambda: list(sound.iter_blocks(2, 0, 0, channels=[2])),
    ):
        with pytest.raises(ValueError):
            read()
    assert sound.read_frames(20, 0).shape == (0, 2)
    assert sound.read_strided_frames(20, 2, 1).shape == (0, 2, 2)
    assert sound.read_strided_frames(0, 30, 2).shape == (0, 30, 2)
    assert list(sound.iter_blocks(2, 20, 20)) == []
    assert sound.reads == []


def test_window_range_rejection_happens_before_first_read():
    sound = ProbeSound()
    with pytest.raises(ValueError, match="outside"):
        sound.read_strided_frames(0, 2, 10, 3)
    assert sound.reads == []


def test_ordered_channel_iterators_are_consumed_once():
    sound = ProbeSound()
    windows = sound.read_strided_frames(0, 2, 4, 3, channels=iter([1, 0]))
    assert windows.shape == (3, 2, 2)
    blocks = list(sound.iter_blocks(5, channels=iter([1, 0])))
    assert all(block.shape == (5, 2) for block in blocks)


@pytest.mark.parametrize("bad", BAD)
def test_datetime_at_requires_integer_frames(bad):
    sound = ProbeSound(start_datetime=datetime(2025, 1, 1, tzinfo=UTC))
    with pytest.raises(TypeError, match="frame"):
        sound.datetime_at(bad)


def test_datetime_extrapolation_and_explicit_rounding_are_preserved():
    anchor = datetime(2025, 1, 1, tzinfo=UTC)
    sound = ProbeSound(start_datetime=anchor)
    assert sound.datetime_at(Index(-1)) == anchor - timedelta(milliseconds=1)
    assert sound.datetime_at(np.int64(21)) == anchor + timedelta(milliseconds=21)
    assert sound.frame_at(anchor + timedelta(microseconds=1600)) == 2
    assert Annotation.of(sound, 1.2, 2.8, id="a") == Annotation(1, 3, id="a")
    assert Annotation.of(sound, 0.0012, 0.0028, seconds=True, id="a") == Annotation(
        1, 3, id="a"
    )


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["start", "stop", "channel", "rough"])
def test_annotations_reject_noninteger_positions_at_construction(bad, field):
    args = {"start": 0, "stop": 4}
    if field == "rough":
        args["rough"] = (bad, 5)
    else:
        args[field] = bad
    with pytest.raises(TypeError, match=r"rough\.start" if field == "rough" else field):
        Annotation(**args)


def test_annotation_integer_protocol_and_large_json_values_roundtrip(tmp_path):
    annotation = Annotation(
        Index(2**53 + 1),
        np.uint64(2**53 + 4),
        channel=Index(1),
        rough=(Index(2**53), Index(2**53 + 5)),
    )
    assert (
        type(annotation.start)
        is type(annotation.stop)
        is type(annotation.channel)
        is int
    )
    path = tmp_path / "annotations.json"
    write_annotations(path, [annotation])
    assert read_annotations(path) == [annotation]
    record = json.loads(path.read_text())["annotations"][0]
    assert record["start_frame"] == 2**53 + 1
    assert record["rough"]["stop_frame"] == 2**53 + 5


def test_box_keeps_named_tuple_behavior():
    box = Annotation(0, 4, rough=Box(np.int64(1), Index(3), 0.1, 0.2)).rough
    assert box == (1, 3, 0.1, 0.2)
    assert box._asdict() == {"start": 1, "stop": 3, "low": 0.1, "high": 0.2}
    assert box._replace(high=0.3).high == 0.3
    assert pickle.loads(pickle.dumps(box)) == box
    assert type(box.start) is type(box.stop) is int


@pytest.mark.parametrize(
    "text", ["9007199254740993", "9007199254740993.0", "9.007199254740993e15"]
)
def test_integer_table_cells_are_parsed_exactly(text):
    assert _number("Channel", text, int) == 2**53 + 1


@pytest.mark.parametrize(
    "text",
    [
        "1.5",
        "1.00000000000000000001",
        "9007199254740993.1",
        "NaN",
        "Infinity",
        "-Infinity",
    ],
)
def test_integer_table_cells_do_not_round_into_valid_indices(text):
    with pytest.raises(ValueError, match="Channel"):
        _number("Channel", text, int)


@pytest.mark.parametrize(
    "text", ["1", "1.0", "1e0", "1.5", "1.00000000000000000001", "NaN", "1e1000000000"]
)
def test_raven_integer_errors_keep_file_and_line_context(tmp_path, text):
    path = tmp_path / "raven.txt"
    path.write_text(
        f"Selection\tChannel\tBegin Time (s)\tEnd Time (s)\n1\t{text}\t0\t0.002\n"
    )
    sound = ProbeSound()
    if text in ("1", "1.0", "1e0"):
        assert read_raven_selections(path, sound)[0].channel == 0
    else:
        with pytest.raises(ValueError, match=r"raven.txt, line 2, Channel"):
            read_raven_selections(path, sound)


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("field", ["threads", "chunk_bytes", "bits", "datachunkindex"])
def test_other_public_integer_parameters_reject_wrong_types(tmp_path, bad, field):
    if field == "bits":
        with pytest.raises(TypeError, match="bits"):
            SampleFormat("pcm", bad)
    elif field == "datachunkindex":
        with pytest.raises(TypeError, match=field):
            AudioFile(tmp_path / "missing.wav", datachunkindex=bad)
    else:
        before = get_read_threads()
        args = {"threads": 2, "chunk_bytes": 64, field: bad}
        with pytest.raises(TypeError, match=field):
            set_read_threads(**args)
        assert get_read_threads() == before


def test_integer_settings_are_canonical_and_restore_cleanly():
    before = get_read_threads()
    with read_threads(Index(2), np.int64(64)):
        assert get_read_threads() == (2, 64)
        assert all(type(value) is int for value in get_read_threads())
    assert get_read_threads() == before
    assert SampleFormat("pcm", Index(24)).bits == 24


def test_data_chunk_indices_retain_negative_index_semantics(tmp_path):
    path = tmp_path / "chunks.wav"
    raw = wav_bytes(np.array([1, 2], dtype=np.int16))
    extra = chunk(b"data", struct.pack("<hh", 3, 4))
    path.write_bytes(
        raw[:4] + struct.pack("<I", len(raw) + len(extra) - 8) + raw[8:] + extra
    )
    for index in (Index(-1), np.int64(1)):
        with AudioFile(path, dtype="native", datachunkindex=index) as sound:
            np.testing.assert_array_equal(sound.read_frames()[:, 0], [3, 4])
    for index in (-3, 2):
        with pytest.raises(ValueError, match="datachunkindex"):
            AudioFile(path, datachunkindex=index)


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize(
    "fill", [True, np.bool_(False), "0", complex(1), np.array([1]), np.array(1)]
)
@pytest.mark.parametrize("operation", ["construct", "write"])
def test_fill_requires_a_real_numeric_scalar(tmp_path, fill, operation):
    with pytest.raises(ValueError, match="fill"):
        if operation == "construct":
            ProbeSound(fill=fill)
        else:
            ProbeSound(coverage=[Extent(0, 1)]).write(
                tmp_path / "invalid.wav", fill=fill
            )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("dtype", ["uint8", "int16", "int32"])
def test_fill_integer_boundaries_remain_exact(dtype):
    limits = np.iinfo(dtype)
    for value in (limits.min, limits.max):
        sound = ProbeSound(dtype=dtype, coverage=[], fill=value)
        np.testing.assert_array_equal(
            sound.read_frames(0, 2), np.full((2, 2), value, dtype=dtype)
        )
    for value in (limits.min - 1, limits.max + 1, np.nan, np.inf, -np.inf, 0.5):
        with pytest.raises(ValueError, match="fill"):
            ProbeSound(dtype=dtype, fill=value)


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("dtype", ["float32", "float64"])
def test_float_fill_preserves_valid_nonfinite_values_and_rejects_overflow(dtype):
    for value in (np.nan, np.inf, -np.inf, -0.0):
        sound = ProbeSound(dtype=dtype, coverage=[], fill=value)
        out = sound.read_frames(0, 2)
        np.testing.assert_array_equal(out, np.full((2, 2), value, dtype=dtype))
        if value == 0:
            assert np.signbit(out).all()
    if dtype == "float32":
        for value in (1e100, np.float64(1e100), np.longdouble(1e100)):
            with pytest.raises(ValueError, match="fill"):
                ProbeSound(dtype=dtype, fill=value)
    if np.finfo(np.longdouble).max > np.longdouble(np.finfo(dtype).max):
        with pytest.raises(ValueError, match="fill"):
            ProbeSound(dtype=dtype, fill=np.finfo(np.longdouble).max)
    with pytest.raises(ValueError, match="fill"):
        ProbeSound(dtype=dtype, fill=10**400)


@pytest.mark.parametrize("field", ["start", "stop", "channel"])
def test_annotation_json_keeps_format_level_value_errors(tmp_path, field):
    path = tmp_path / "invalid.annot.json"
    keys = {"start": "start_frame", "stop": "stop_frame", "channel": "channel"}
    for invalid in (True, 1.0, "1"):
        item = {"start_frame": 0, "stop_frame": 3, keys[field]: invalid}
        path.write_text(
            json.dumps(
                {"format": "sound-annotations", "version": 1, "annotations": [item]}
            )
        )
        with pytest.raises(ValueError, match=r"invalid\.annot\.json"):
            read_annotations(path)


def test_nonwave_chunk_selection_is_not_silently_ignored(tmp_path):
    path = tmp_path / "input.aiff"
    sf.write(
        path, np.array([1, 2], dtype=np.int16), 1000, format="AIFF", subtype="PCM_16"
    )
    with AudioFile(path, dtype="native") as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], [1, 2])
    with pytest.raises(ValueError, match="datachunkindex"):
        AudioFile(path, datachunkindex=1)


@pytest.mark.parametrize("field", ["start", "stop", "channel"])
def test_annotation_serialization_never_truncates_malformed_values(tmp_path, field):
    path = tmp_path / "original.annot.json"
    path.write_bytes(b"keep existing research notes")
    annotation = Annotation(0, 3)
    # Defensive serialization also protects against state supplied by code
    # that bypasses the frozen dataclass constructor.
    object.__setattr__(annotation, field, 1.5)
    with pytest.raises(TypeError, match=field):
        write_annotations(path, [annotation])
    assert path.read_bytes() == b"keep existing research notes"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("bad", BAD)
def test_extent_endpoints_follow_the_integer_protocol(bad):
    with pytest.raises(TypeError, match=r"Extent\.start"):
        Extent(bad, 4)
    with pytest.raises(TypeError, match=r"Extent\.stop"):
        Extent(0, bad)
    extent = Extent(Index(0), np.uint64(4))
    assert type(extent.start) is type(extent.stop) is int


def test_box_factories_do_not_bypass_index_validation():
    box = Box(1, 3)
    with pytest.raises(TypeError, match=r"rough\.start"):
        Annotation(0, 4, rough=box._replace(start=1.5))
    with pytest.raises(TypeError, match=r"rough\.stop"):
        Annotation(0, 4, rough=Box._make([1, 3.0, None, None]))
    with pytest.raises(TypeError, match="Expected 4"):
        Box._make([1, 3])
    assert (
        Annotation(0, 4, rough=Box._make([Index(1), np.int64(3), None, None])).rough
        == box
    )


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_table_coordinates_have_contextual_errors(text):
    with pytest.raises(ValueError, match="Begin Time"):
        _number("raven.txt, line 2, Begin Time (s)", text, float)
