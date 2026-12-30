"""Olympus import proposals from synthetic WAVE headers and small PCM arrays."""

import struct

import pytest
from conftest import chunk, ramp

from sound import AudioFile, ChannelStackSound, SegmentedSound, olympus


def header(
    number=1,
    code=0x31,
    model=b"LS_5",
    marks=(),
    start=b"251230190000",
    end=b"251230200000",
):
    body = bytearray(972)
    body[12:28] = model.ljust(16, b" ")
    struct.pack_into("<I", body, 28, number)
    body[38:62] = start + end
    body[522:676] = b"\xff" * 154
    for slot, ms in marks:
        struct.pack_into("<I", body, 522 + 10 * (slot - 1), ms)
    body[676] = code
    return chunk(b"olym", bytes(body))


@pytest.mark.parametrize(
    "rate,bits,code",
    [
        (44100, 16, 0x31),
        (48000, 16, 0x33),
        (96000, 16, 0x35),
        (44100, 24, 0xB1),
        (48000, 24, 0xB3),
        (96000, 24, 0xB5),
    ],
)
def test_observed_formats(make_wav, rate, bits, code):
    path = make_wav("f.wav", ramp(10, 2), rate, bits=bits, extra=header(code=code))
    with AudioFile(path) as audio:
        fields = audio.riff.get_metadatachunk("olym").to_dict()
        assert fields["format_code"] == code
        assert fields["ls5_format"] == (rate, bits)


@pytest.mark.parametrize(
    "extra", [header(code=0x30), header(model=b"LS-11"), chunk(b"olym", bytes(676))]
)
def test_no_extrapolation(make_wav, extra):
    with AudioFile(make_wav("f.wav", ramp(10), extra=extra)) as audio:
        c = audio.riff.get_metadatachunk("olym")
        assert c.ls5_format is None
        if c.bodysize == 676:
            assert c.format_code is None


def test_marks_use_nominal_rate_offsets_and_original_slots(make_wav):
    a = make_wav("a.wav", ramp(1000), 44100)
    b = make_wav(
        "b.wav", ramp(1000), 44100, extra=header(379, marks=[(1, 0), (3, 5), (16, 15)])
    )
    with SegmentedSound([AudioFile(a), AudioFile(b)], [0, 1500]) as sound:
        marks = olympus.index_annotations(sound)
        assert [m.start for m in marks] == [1500, 1720, 2162]
        assert all(m.is_point and m.channel is None for m in marks)
        assert marks[1].extensions["olympus"] == {
            "file": "b.wav",
            "file_number": 379,
            "model": "LS_5",
            "offset_frames": 1500,
            "slot": 3,
            "milliseconds": 5,
        }
    with ChannelStackSound([AudioFile(a), AudioFile(b)]) as stack:
        with pytest.raises(ValueError, match="stacked"):
            olympus.index_annotations(stack)


def test_mark_cannot_spill_into_next_segment(make_wav):
    path = make_wav("a.wav", ramp(100), 44100, extra=header(marks=[(1, 1000)]))
    with AudioFile(path) as audio, pytest.raises(ValueError, match="outside"):
        olympus.index_annotations(audio)


@pytest.fixture
def split(make_wav, monkeypatch):
    # Scale the split size down for tests. A full stereo file is 1000 frames.
    monkeypatch.setattr(olympus, "_SPLIT_BYTES", 4000)
    monkeypatch.setattr(olympus, "_SPLIT_TOLERANCE", 0)

    def create(name, number, length=1000, rate=44100, channels=2, **kwargs):
        return make_wav(
            name, ramp(length, channels), rate, extra=header(number, **kwargs)
        )

    return create


def test_two_takes_order_by_header_and_leave_out_singles(split, tmp_path):
    a = split("z.wav", 9)
    b = split("a.wav", 10, 500)
    c = split("x.wav", 11, start=b"251230191000")
    d = split("y.wav", 12, 400, start=b"251230191000")
    split("other.wav", 13, start=b"251230193000")
    takes = olympus.suggest_splits([tmp_path])
    assert [t.files for t in takes] == [(a, b), (c, d)]
    assert takes[0].nframes == 1500
    assert takes[0].clock_difference == pytest.approx(3600 - 1500 / 44100)
    assert olympus.suggest_splits([tmp_path], cancelled=lambda: True) == []


@pytest.mark.parametrize(
    "changes",
    [
        {"number": 1},
        {"number": 3},
        {"channels": 1},
        {"rate": 48000, "code": 0x33},
        {"code": 0xB1},
        {"end": b"251230200001"},
        {"model": b"LS-11"},
        {"length": 1001},
        {"start": b"000000000000"},
    ],
)
def test_ambiguous_pairs_are_omitted(split, changes):
    first = split("a.wav", 1)
    last = split("b.wav", **{"number": 2, **changes})
    assert olympus.suggest_splits([first, last]) == []


def test_short_middle_file_disqualifies_group(split, tmp_path):
    split("a.wav", 1)
    split("b.wav", 2, 400)
    split("c.wav", 3, 300)
    assert olympus.suggest_splits([tmp_path]) == []
