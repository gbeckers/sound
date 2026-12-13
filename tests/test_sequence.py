"""Frame placement, silence, source reuse and sequence export."""

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from conftest import bext_chunk, ramp

from sound import (
    AudioFile,
    Channel,
    Extent,
    Segment,
    SegmentedSound,
    Sidecar,
    Silence,
    describe,
    dump_sidecar,
    load_sidecar,
    open_sound,
    write_sidecar,
)


def test_oddball_sequence(make_wav, tmp_path, monkeypatch):
    make_wav(
        "a.wav", np.arange(100, 103), 48000, extra=bext_chunk("2025-01-01", "12:00:00")
    )
    make_wav("b.wav", np.arange(-100, -96), 48000)
    presentations = [
        Segment(("b.wav" if i % 10 == 9 else "a.wav",), offset=5 + 10 * i)
        for i in range(1000)
    ]
    path = tmp_path / "oddball.sound.yaml"

    dump_sidecar(Sidecar(tuple(presentations), kind="sequence", nframes=10010), path)
    opened = []
    init = AudioFile.__init__

    def counted(self, path, **kwargs):
        opened.append(path.name)
        init(self, path, **kwargs)

    monkeypatch.setattr(AudioFile, "__init__", counted)
    expected = np.zeros(10010, dtype=np.float32)
    for i in range(1000):
        at = 5 + 10 * i
        if i % 10 == 9:
            expected[at : at + 4] = [-100, -99, -98, -97]
        else:
            expected[at : at + 3] = [100, 101, 102]
    expected /= 32768
    with open_sound(path) as sound:
        assert opened == ["a.wav", "b.wav"]
        assert sound.children[0] is sound.children[1]
        assert sound.start_datetime is None
        assert sound.children[0].start_datetime is not None
        assert sound.metadata == {}
        assert sound.coverage == (Extent(0, 10010),)
        assert sound.fill is None
        np.testing.assert_array_equal(sound.read_frames()[:, 0], expected)
        for start, count in [(0, 6), (5, 5), (8, 7), (14, 6), (95, 1), (9998, 12)]:
            np.testing.assert_array_equal(
                sound.read_frames(start, count)[:, 0], expected[start : start + count]
            )
        result = sound.write(tmp_path / "out.wav")
    with open_sound(result.audio_path) as written:
        assert written.start_datetime is None
        np.testing.assert_array_equal(written.read_frames()[:, 0], expected)


def test_specification_sequence(make_wav, tmp_path):
    for name in ["standard", "deviant"]:
        make_wav(f"{name}.wav", ramp(100), 48000)
    example = Path(__file__).parent / "sidecars/valid/sequence.sound.yaml"
    path = tmp_path / "example.sound.yaml"
    path.write_bytes(example.read_bytes())
    with open_sound(path) as snd:
        assert snd.offsets == (24000, 72000, 120000)
        assert snd.nframes == 192000
        assert snd.channel_names == ("speaker",)
        assert "sequence" in describe(snd).find("Recording").value


def test_one_source_explicit_sequence_description(make_wav, tmp_path):
    path = make_wav(
        "a.wav", np.arange(1, 4), 1000, extra=bext_chunk("2013-05-02", "10:00:00")
    )
    sidecar = write_sidecar(
        [Segment((str(path),), offset=2)],
        tmp_path / "series.sound.yaml",
        kind="sequence",
        nframes=7,
        channels=[Channel("out", -2, "Pa")],
        start="2025-01-01T00:00:00Z",
        metadata={"description": "trial"},
    )
    assert load_sidecar(sidecar).segments == (Segment(("a.wav",), offset=2),)
    with open_sound(sidecar) as snd:
        assert snd.start_datetime == datetime(2025, 1, 1, tzinfo=UTC)
        assert snd.metadata == {"description": "trial"}
        np.testing.assert_array_equal(
            snd.read_frames(calibrated=True)[:, 0],
            np.array([0, 0, -2, -4, -6, 0, 0]) / 32768,
        )


def test_recording_placement_and_gaps(make_wav, tmp_path):
    path = make_wav("a.wav", ramp(3), 1000, extra=bext_chunk("2025-01-01", "00:00:01"))
    sidecar = write_sidecar(
        [Segment((str(path),), offset=10), Segment((str(path),), offset=20)],
        tmp_path / "spaced.sound.yaml",
        nframes=30,
    )
    with open_sound(sidecar) as snd:
        assert snd.coverage == (Extent(10, 13), Extent(20, 23))
        assert (
            snd.children[0].start_datetime
            == snd.datetime_at(10)
            == datetime(2025, 1, 1, 0, 0, 1, tzinfo=UTC)
        )
        assert snd.children[1].start_datetime == snd.datetime_at(20)
        with pytest.raises(ValueError, match="gap"):
            snd.read_frames()


def test_stacked_repeated_sources_and_contiguous_default(make_wav, tmp_path):
    a, b = [make_wav(f"{i}.wav", np.arange(i, i + 3), 1000) for i in [3, 7]]
    sidecar = write_sidecar(
        [[a, b], [b, a]], tmp_path / "stack.yaml", kind="sequence", nframes=7
    )
    with open_sound(sidecar, dtype="native") as snd:
        assert snd.offsets == (0, 3)
        np.testing.assert_array_equal(
            snd.read_frames(), [[3, 7], [4, 8], [5, 9], [7, 3], [8, 4], [9, 5], [0, 0]]
        )


def test_sequence_does_not_inherit_source_description():
    child = Silence(
        samplerate=1000,
        nframes=4,
        nchannels=2,
        channels=[Channel("mic", 1, "Pa"), "other"],
        metadata={"recordist": "a"},
        start_datetime="2013-01-01T00:00:00Z",
    )
    assert child.coverage == (Extent(0, 4),)
    seq = SegmentedSound([child], kind="sequence")
    assert seq.channels == (Channel("ch0"), Channel("ch1"))
    assert seq.metadata == {} and seq.start_datetime is None
    assert seq.read_frames(channels=[1, 0, 1]).shape == (4, 3)
    assert not seq.read_frames().any()


@pytest.mark.parametrize("value", [-1, 1.0, False, "3", None])
@pytest.mark.parametrize("field", ["offset", "nframes"])
def test_frame_fields_are_nonnegative_integers(field, value):
    data = {"sound": 1, "segments": [{"files": "x.wav"}]}
    if field == "offset":
        data["segments"][0][field] = value
    else:
        data[field] = value
    with pytest.raises(ValueError, match=field):
        Sidecar.from_dict(data)


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "other"},
        {"kind": "sequence", "fill": 0},
        {"kind": "sequence", "timing": "embedded"},
    ],
)
def test_invalid_kind_or_policy(fields):
    with pytest.raises(ValueError):
        Sidecar((Segment(("x.wav",)),), **fields)


def test_conflicting_positions():
    with pytest.raises(ValueError, match="both"):
        Segment(("x.wav",), start=datetime(2020, 1, 1), offset=1)
    tone = Silence(samplerate=48000, nframes=50)
    with pytest.raises(ValueError, match="before"):
        SegmentedSound([tone, tone], [5, 54], kind="sequence")
    with pytest.raises(ValueError, match="nframes"):
        SegmentedSound([tone], [5], kind="sequence", nframes=54)
    with pytest.raises(ValueError, match="coverage"):
        SegmentedSound([SegmentedSound([tone], [5])], kind="sequence")


def test_export_protects_the_sequence_description(make_wav, tmp_path):
    source = make_wav("call.wav", ramp(10), 1000)
    path = write_sidecar(source, tmp_path / "series.sound.yaml", kind="sequence")
    before = path.read_bytes()
    with open_sound(path) as sequence:
        with pytest.raises(ValueError, match="source sidecar"):
            sequence.write(tmp_path / "series.wav", overwrite=True)
    assert path.read_bytes() == before
    assert not (tmp_path / "series.wav").exists()
