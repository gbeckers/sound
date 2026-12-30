"""Sidecar schema, YAML handling, and opening recordings from sidecars."""

import dataclasses
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
import yaml
from conftest import bext_chunk, ramp

from sound import (
    AudioFile,
    Channel,
    ChannelStackSound,
    Extent,
    Segment,
    SegmentedSound,
    Sidecar,
    dump_sidecar,
    load_sidecar,
    open_sound,
    save_sidecar,
    sound_from_sidecar,
    write_sidecar,
)
from sound.audiofile._audioreader import as_tzinfo

CEST = timezone(timedelta(hours=2))


def write(tmp_path, text, name="rec.sound.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- schema -----------------------------------------------------------------


def test_minimal():
    sc = Sidecar.from_dict({"sound": 1, "segments": ["a.wav"]})
    assert sc.segments == (Segment(("a.wav",)),)
    assert sc.timing == "contiguous" and sc.samplerate is None


@pytest.mark.parametrize("files", ["a.wav", Path("a.wav"), ["a.wav"], (Path("a.wav"),)])
def test_segment_single_file(files):
    segment = Segment(files)
    assert segment.files == ("a.wav",)
    assert segment == Segment(("a.wav",))
    assert hash(segment) == hash(Segment(("a.wav",)))


def test_segment_copies_file_sequence():
    files = [Path("../left.wav"), "right.wav"]
    segment = Segment(files)
    files.clear()
    assert segment.files == ("../left.wav", "right.wav")


@pytest.mark.parametrize(
    "files", ["", [], ["a.wav", ""], [1], b"a.wav", {"a.wav"}, None]
)
def test_segment_invalid_files(files):
    with pytest.raises(ValueError, match="files"):
        Segment(files)


def test_segment_forms():
    sc = Sidecar.from_dict(
        {
            "sound": 1,
            "segments": [
                "a.wav",
                ["b1.wav", "b2.wav"],
                {"files": ["c1.wav", "c2.wav"], "start": "2025-05-04T04:10:00+02:00"},
                {"files": "d.wav"},
            ],
        }
    )
    assert [s.files for s in sc.segments] == [
        ("a.wav",),
        ("b1.wav", "b2.wav"),
        ("c1.wav", "c2.wav"),
        ("d.wav",),
    ]
    assert sc.segments[2].start == datetime(2025, 5, 4, 4, 10, tzinfo=CEST)
    assert sc.segments[0].start is None


@pytest.mark.parametrize(
    "data, message",
    [
        ({"segments": ["a.wav"]}, "missing the required key `sound`"),
        ({"sound": 1}, "missing the required key `segments`"),
        ({"sound": 2, "segments": ["a.wav"]}, "unsupported sidecar version"),
        ({"sound": 1, "segments": ["a.wav"], "samplerates": 1}, "unknown key"),
        ({"sound": 1, "segments": []}, "at least one segment"),
        ({"sound": 1, "segments": "a.wav"}, "must be a list"),
        ({"sound": 1, "segments": [[]]}, r"segments\[0\]"),
        ({"sound": 1, "segments": [{"file": "a.wav"}]}, "unknown key"),
        (
            {"sound": 1, "segments": [{"start": "2025-05-04T04:10:00"}]},
            "needs a `files`",
        ),
        ({"sound": 1, "segments": [{"files": "a.wav", "start": "noon"}]}, "ISO 8601"),
        ({"sound": 1, "segments": ["a.wav"], "timing": "guess"}, "`timing`"),
        ({"sound": 1, "segments": ["a.wav"], "samplerate": 0}, "`samplerate`"),
        ({"sound": 1, "segments": ["a.wav"], "samplerate": "48k"}, "`samplerate`"),
        ({"sound": 1, "segments": ["a.wav"], "fill": "zero"}, "`fill`"),
        ({"sound": 1, "segments": ["a.wav"], "timezone": "Mars/Olympus"}, "timezone"),
        ({"sound": 1, "segments": ["a.wav"], "channels": [{"scale": 2}]}, "`name`"),
        (
            {"sound": 1, "segments": ["a.wav"], "metadata": {"recordst": "x"}},
            "unknown key",
        ),
        (
            {
                "sound": 1,
                "segments": ["a.wav"],
                "metadata": {"location": {"latitude": "N52"}},
            },
            "location.latitude",
        ),
        (
            {
                "sound": 1,
                "start": "2025-05-04T04:10:00",
                "segments": [{"files": "a.wav", "start": "2025-05-04T04:10:00"}],
            },
            "keep one",
        ),
    ],
)
def test_invalid(data, message):
    with pytest.raises(ValueError, match=message):
        Sidecar.from_dict(data)


def test_round_trip_through_yaml(tmp_path):
    sc = Sidecar(
        segments=(
            Segment(("a.wav",)),
            Segment(("b1.wav", "b2.wav"), datetime(2025, 5, 4, 4, 10, tzinfo=CEST)),
        ),
        timing="embedded",
        fill=0,
        samplerate=47998.7,
        timezone="Europe/Amsterdam",
        channels=(Channel("left", 0.0012, "Pa"), Channel("right")),
        metadata={"recordist": "Gabriël", "location": {"latitude": 52.45}},
        usermetadata={"experiment": "playback-07", "trial": 3},
    )
    path = tmp_path / "x.sound.yaml"
    dump_sidecar(sc, path)
    assert load_sidecar(path) == sc


# --- YAML handling ----------------------------------------------------------


def test_yaml_values_are_not_mangled(tmp_path):
    path = write(
        tmp_path,
        """
sound: 1
segments:
  - files: a.wav
    start: 2025-05-03 04:12:10.250+02:00
samplerate: 47998.7
fill: .nan
usermetadata:
  time_of_day: 14:12:10
  answer: no
  tag: 007
  count: 12
  ratio: 1e-3
  flag: true
""",
    )
    sc = load_sidecar(path)
    assert sc.segments[0].start == datetime(2025, 5, 3, 4, 12, 10, 250000, tzinfo=CEST)
    assert sc.samplerate == 47998.7 and np.isnan(sc.fill)
    assert sc.usermetadata == {
        "time_of_day": "14:12:10",
        "answer": "no",
        "tag": "007",
        "count": 12,
        "ratio": 0.001,
        "flag": True,
    }


def test_bad_yaml_and_empty_file(tmp_path):
    with pytest.raises(ValueError, match="not valid YAML"):
        load_sidecar(write(tmp_path, "sound: [1"))
    with pytest.raises(ValueError, match="is empty"):
        load_sidecar(write(tmp_path, ""))
    with pytest.raises(ValueError, match=r"rec\.sound\.yaml: unknown key"):
        load_sidecar(write(tmp_path, "sound: 1\nsegments: [a.wav]\nsamplerates: 2\n"))


# --- opening ----------------------------------------------------------------


def test_plain_audio_file_without_sidecar(make_wav):
    snd = open_sound(make_wav("a.wav", ramp(10)))
    assert isinstance(snd, AudioFile) and snd.nframes == 10


def test_single_file_with_overrides(make_wav, tmp_path):
    wav = make_wav(
        "rec.wav", ramp(48000, 2), extra=bext_chunk("2025-05-03", "04:12:10")
    )
    write(
        tmp_path,
        """
sound: 1
segments: [rec.wav]
samplerate: 47998.7
start: 2025-06-01T12:00:00
timezone: Europe/Amsterdam
channels:
  - {name: left, scale: 0.0012, unit: Pa}
  - right
metadata:
  recordist: Gabriël Beckers
  location: {description: reed bed, latitude: 52.45, longitude: 5.36}
usermetadata:
  experiment: playback-07
""",
    )
    with open_sound(wav, dtype="native") as raw:
        assert raw.samplerate == 48000
        assert raw.start_datetime == datetime(2025, 5, 3, 4, 12, 10, tzinfo=UTC)
        assert not raw.is_calibrated
        assert "usermetadata" not in raw.metadata
    with open_sound(tmp_path / "rec.sound.yaml", dtype="native") as snd:
        assert isinstance(snd, AudioFile)
        assert snd.samplerate == 47998.7 and snd.nominal_samplerate == 48000.0
        assert snd.start_datetime == datetime(2025, 6, 1, 10, tzinfo=UTC)
        assert snd.channels == (Channel("left", 0.0012, "Pa"), Channel("right"))
        assert snd.metadata["recordist"] == "Gabriël Beckers"
        assert snd.metadata["location"]["latitude"] == 52.45
        assert snd.metadata["usermetadata"] == {"experiment": "playback-07"}
        np.testing.assert_array_equal(snd.read_frames(5, 3), ramp(48000, 2)[5:8])


def test_embedded_start_is_kept_when_not_overridden(make_wav, tmp_path):
    make_wav("rec.wav", ramp(10), extra=bext_chunk("2025-05-03", "04:12:10"))
    path = write(
        tmp_path, "sound: 1\nsegments: [rec.wav]\ntimezone: Europe/Amsterdam\n"
    )
    assert open_sound(path).start_datetime == datetime(
        2025, 5, 3, 2, 12, 10, tzinfo=UTC
    )


def test_time_split(make_wav, tmp_path):
    make_wav("r1.wav", ramp(100), extra=bext_chunk("2025-05-03", "04:00:00"))
    make_wav("r2.wav", ramp(50, 1, 100), extra=bext_chunk("2025-05-03", "04:00:07"))
    snd = open_sound(
        write(tmp_path, "sound: 1\nsegments: [r1.wav, r2.wav]\n"), dtype="native"
    )
    assert isinstance(snd, SegmentedSound)
    assert snd.offsets == (0, 100)  # contiguous: r2's own timestamp is not used
    assert snd.start_datetime == datetime(2025, 5, 3, 4, tzinfo=UTC)
    assert snd.children[1].start_datetime == snd.datetime_at(100)
    np.testing.assert_array_equal(snd.read_frames(), ramp(150))


def test_channel_split(make_wav, tmp_path):
    make_wav("a.wav", ramp(100))
    make_wav("b.wav", ramp(100, 1, 500))
    path = write(
        tmp_path, "sound: 1\nsegments:\n  - [a.wav, b.wav]\nchannels: [A, B]\n"
    )
    snd = open_sound(path, dtype="native")
    assert isinstance(snd, ChannelStackSound) and snd.channel_names == ("A", "B")
    np.testing.assert_array_equal(snd.read_frames(0, 100, 1), ramp(100, 1, 500)[:, 0])


def test_time_and_channel_split_with_a_gap(make_wav, tmp_path):
    for name, first in (("1a", 0), ("1b", 1000), ("2a", 100), ("2b", 1100)):
        make_wav(f"{name}.wav", ramp(100, 1, first), 1000)
    path = write(
        tmp_path,
        """
sound: 1
start: 2025-05-03T04:00:00+02:00
fill: 0
segments:
  - [1a.wav, 1b.wav]
  - files: [2a.wav, 2b.wav]
    start: 2025-05-03T04:00:02+02:00
""",
    )
    snd = open_sound(path, dtype="native")
    assert snd.nchannels == 2 and snd.offsets == (0, 2000)
    assert snd.coverage == (Extent(0, 100), Extent(2000, 2100))
    out = snd.read_frames(90, 1920)
    assert out[:10, 1].tolist() == ramp(10, 1, 1090)[:, 0].tolist()
    assert (out[10:1910] == 0).all()
    assert out[1910:, 0].tolist() == ramp(10, 1, 100)[:, 0].tolist()


def test_embedded_timing(make_wav, tmp_path):
    for i, time in enumerate(["04:00:00", "04:00:30", "04:05:00"]):
        make_wav(f"e{i}.wav", ramp(1000), 1000, extra=bext_chunk("2025-05-03", time))
    path = write(
        tmp_path, "sound: 1\ntiming: embedded\nsegments: [e0.wav, e1.wav, e2.wav]\n"
    )
    snd = open_sound(path)
    assert snd.offsets == (0, 30_000, 300_000)
    assert snd.duration == 301.0
    with pytest.raises(ValueError, match="unrecorded"):
        snd.read_frames(500, 1000)


def test_embedded_timing_uses_the_overriding_samplerate(make_wav, tmp_path):
    for i, time in enumerate(["04:00:00", "04:00:10"]):
        make_wav(f"e{i}.wav", ramp(1000), 1000, extra=bext_chunk("2025-05-03", time))
    path = write(
        tmp_path,
        "sound: 1\ntiming: embedded\nsamplerate: 1000.5\nsegments: [e0.wav, e1.wav]\n",
    )
    assert open_sound(path).offsets == (0, 10_005)


def test_explicit_start_wins_over_embedded(make_wav, tmp_path):
    for i, time in enumerate(["04:00:00", "04:00:30"]):
        make_wav(f"e{i}.wav", ramp(1000), 1000, extra=bext_chunk("2025-05-03", time))
    path = write(
        tmp_path,
        """
sound: 1
timing: embedded
segments:
  - e0.wav
  - {files: e1.wav, start: 2025-05-03T04:00:40}
""",
    )
    assert open_sound(path).offsets == (0, 40_000)


@pytest.mark.parametrize(
    "body, error, message",
    [
        ("segments: [a.wav, missing.wav]", FileNotFoundError, "missing.wav"),
        ("segments:\n  - [a.wav, short.wav]", ValueError, r"segments\[0\]: nframes"),
        ("segments: [a.wav, stereo.wav]", ValueError, "nchannels mismatch"),
        ("segments: [a.wav]\nchannels: [x, y]", ValueError, "describes 2 channels"),
        (
            "timing: embedded\nsegments: [a.wav]",
            ValueError,
            "needs a timestamp in a.wav",
        ),
        (
            "segments:\n  - a.wav\n  - {files: a.wav, start: 2025-05-03T04:00:00}",
            ValueError,
            "add a top-level `start`",
        ),
        (
            "start: 2025-05-03T04:00:00\nsegments:\n  - a.wav\n"
            "  - {files: a.wav, start: 2025-05-03T04:00:00.05}",
            ValueError,
            "starts 50 frames before",
        ),
    ],
)
def test_files_that_do_not_fit(make_wav, tmp_path, body, error, message):
    make_wav("a.wav", ramp(100), 1000)
    make_wav("short.wav", ramp(90), 1000)
    make_wav("stereo.wav", ramp(100, 2), 1000)
    with pytest.raises(error, match=message):
        open_sound(write(tmp_path, f"sound: 1\n{body}\n"))


# --- write_sidecar ----------------------------------------------------------


def test_write_sidecar_overrides_samplerate(make_wav):
    wav = make_wav("rec.wav", ramp(100))
    path = write_sidecar(wav, samplerate=47998.7)
    assert path == wav.with_name("rec.sound.yaml")
    assert load_sidecar(path) == Sidecar(
        segments=(Segment(("rec.wav",)),), samplerate=47998.7
    )
    snd = open_sound(path)
    assert snd.samplerate == 47998.7 and snd.nominal_samplerate == 48000.0


@pytest.mark.parametrize(
    "start",
    [
        datetime(2026, 12, 10, 19, 49),
        "2026-12-10T19:49:00",
        "2026-12-10 19:49",
        np.datetime64("2026-12-10T19:49:00"),
        np.datetime64("2026-12-10T19:49:00.000000000", "ns"),
    ],
)
def test_write_sidecar_takes_start_in_every_form(make_wav, start):
    wav = make_wav("rec.wav", ramp(100))
    path = write_sidecar(wav, start=start, timezone="Europe/Amsterdam")
    assert "start: '2026-12-10T19:49:00'" in path.read_text()
    assert load_sidecar(path).start == datetime(2026, 12, 10, 19, 49)
    # Without an offset it is in the sidecar's timezone, CET in December.
    snd = open_sound(path)
    assert snd.start_datetime == datetime(2026, 12, 10, 18, 49, tzinfo=UTC)


def test_write_sidecar_keeps_the_offset_of_a_start_text(make_wav):
    wav = make_wav("rec.wav", ramp(100))
    path = write_sidecar(wav, start="2026-12-10T19:49:00.250+01:00")
    assert "start: '2026-12-10T19:49:00.250000+01:00'" in path.read_text()
    assert open_sound(path).start_datetime == datetime(
        2026, 12, 10, 18, 49, 0, 250000, tzinfo=UTC
    )


def test_segment_and_sidecar_turn_start_into_a_datetime():
    segment = Segment(("a.wav",), "2026-12-10T19:49:00+01:00")
    assert segment.start == datetime(2026, 12, 10, 18, 49, tzinfo=UTC)
    assert type(segment.start) is datetime
    sidecar = Sidecar((Segment(("a.wav",)),), start=np.datetime64("2026-12-10T19:49"))
    assert sidecar.start == datetime(2026, 12, 10, 19, 49)


@pytest.mark.parametrize("start", ["2026-12-10", np.datetime64("2026-12-10")])
def test_write_sidecar_refuses_a_date_without_a_time(make_wav, start):
    wav = make_wav("rec.wav", ramp(100))
    with pytest.raises(ValueError, match="time of day"):
        write_sidecar(wav, start=start)
    assert not wav.with_name("rec.sound.yaml").exists()


@pytest.mark.parametrize(
    "text",
    [
        "sound: 1\nsegments: [rec.wav]\nstart: 2026-12-10\n",
        "sound: 1\nsegments: [{files: rec.wav, start: '2026-12-10'}]\n",
    ],
)
def test_a_sidecar_with_a_date_alone_as_start_is_refused(tmp_path, text):
    with pytest.raises(ValueError, match="time of day"):
        load_sidecar(write(tmp_path, text))


def test_a_sidecar_with_a_start_that_is_no_time_is_refused(tmp_path):
    with pytest.raises(ValueError, match="ISO 8601"):
        load_sidecar(write(tmp_path, "sound: 1\nsegments: [rec.wav]\nstart: 12\n"))


def test_embedded_times_across_a_change_of_the_clocks_count_elapsed_time(
    make_wav, tmp_path
):
    # Amsterdam, 2025-10-26: the clocks go back from 03:00 CEST to 02:00 CET.
    # 01:30 CEST is 23:30 UTC and 03:30 CET is 02:30 UTC: three hours apart,
    # though the clocks say two.
    make_wav("a.wav", ramp(1000), 1000, extra=bext_chunk("2025-10-26", "01:30:00"))
    make_wav("b.wav", ramp(1000), 1000, extra=bext_chunk("2025-10-26", "03:30:00"))
    path = write(
        tmp_path,
        "sound: 1\nsegments: [a.wav, b.wav]\ntiming: embedded\nfill: 0\n"
        "timezone: Europe/Amsterdam\n",
    )
    with open_sound(path) as snd:
        assert snd.offsets == (0, 3 * 3600 * 1000)
        b = snd.children[1]
        assert b.start_datetime.astimezone(UTC) == datetime(
            2025, 10, 26, 2, 30, tzinfo=UTC
        )
        assert b.sources["start_datetime"] == "bext"  # placed where it says


@pytest.mark.parametrize(
    ("text", "offset"),
    [
        ("+01:00", timedelta(hours=1)),
        ("-05:30", -timedelta(hours=5, minutes=30)),
        ("+05:45", timedelta(hours=5, minutes=45)),
        ("+00:00", timedelta(0)),
        ("-00:00", timedelta(0)),
        ("+23:59", timedelta(hours=23, minutes=59)),
    ],
)
def test_a_fixed_offset_is_a_timezone(text, offset):
    tz = as_tzinfo(text)
    assert tz.utcoffset(datetime(2025, 1, 1)) == offset
    assert tz.utcoffset(datetime(2025, 7, 1)) == offset  # the same all year


@pytest.mark.parametrize(
    "text", ["UTC+1", "GMT+01:00", "+0100", "+01", "+1:00", "01:00", "+24:00", "+01:60"]
)
def test_other_forms_of_offset_are_refused(text):
    with pytest.raises(ValueError, match=r"IANA name .* fixed offset"):
        as_tzinfo(text)
    with pytest.raises(ValueError, match="unknown timezone"):
        Sidecar((Segment(("a.wav",)),), timezone=text)


def test_a_fixed_offset_places_files_by_the_recorders_clock(make_wav, tmp_path):
    # The same files as across the change of 2025-10-26, from a recorder that
    # keeps CET all year: 01:30 and 03:30 on its clock are two hours apart.
    make_wav("a.wav", ramp(1000), 1000, extra=bext_chunk("2025-10-26", "01:30:00"))
    make_wav("b.wav", ramp(1000), 1000, extra=bext_chunk("2025-10-26", "03:30:00"))
    path = write(
        tmp_path,
        "sound: 1\nsegments: [a.wav, b.wav]\ntiming: embedded\nfill: 0\n"
        "timezone: +01:00\n",  # unquoted, as people will write it
    )
    with open_sound(path) as snd:
        assert snd.offsets == (0, 2 * 3600 * 1000)
        assert snd.start_datetime == datetime(2025, 10, 26, 0, 30, tzinfo=UTC)
        # A time without an offset is read at the fixed offset too.
        assert snd.frame_at("2025-10-26T03:30:00") == 2 * 3600 * 1000


@pytest.mark.parametrize("offset", ["+01:00", "+10:00", "-12:00"])
def test_a_fixed_offset_survives_writing_and_reading(make_wav, offset):
    wav = make_wav("rec.wav", ramp(100))
    path = write_sidecar(wav, start="2025-06-01T12:00:00", timezone=offset)
    assert load_sidecar(path).timezone == offset
    assert yaml.safe_load(path.read_text())["timezone"] == offset  # quoted if need be
    assert open_sound(path).start_datetime.utcoffset() == as_tzinfo(offset).utcoffset(
        None
    )


def test_write_sidecar_does_not_overwrite_unless_asked(make_wav):
    wav = make_wav("rec.wav", ramp(100))
    path = write_sidecar(wav, samplerate=47998.7)
    with pytest.raises(FileExistsError, match="overwrite=True"):
        write_sidecar(wav, samplerate=48001.2)
    assert load_sidecar(path).samplerate == 47998.7
    write_sidecar(wav, samplerate=48001.2, overwrite=True)
    assert load_sidecar(path).samplerate == 48001.2


def test_write_sidecar_with_segments_and_all_fields(make_wav, tmp_path):
    for name, first in (("1a", 0), ("1b", 1000), ("2a", 100), ("2b", 1100)):
        make_wav(f"{name}.wav", ramp(100, 1, first), 1000)
    path = write_sidecar(
        [
            [tmp_path / "1a.wav", tmp_path / "1b.wav"],
            Segment(
                (str(tmp_path / "2a.wav"), str(tmp_path / "2b.wav")),
                datetime(2025, 5, 3, 4, 0, 2),
            ),
        ],
        start=datetime(2025, 5, 3, 4, 0, 0),
        timezone="Europe/Amsterdam",
        fill=0,
        channels=["A", Channel("B", 0.5, "Pa")],
        metadata={"recordist": "Gabriël"},
        usermetadata={"trial": 3},
    )
    assert path == tmp_path / "1a-2b.sound.yaml"
    snd = open_sound(path, dtype="native")
    assert snd.offsets == (0, 2000) and snd.fill == 0
    assert snd.start_datetime == datetime(2025, 5, 3, 2, tzinfo=UTC)
    assert snd.channels == (Channel("A"), Channel("B", 0.5, "Pa"))
    assert snd.metadata["recordist"] == "Gabriël"
    assert snd.metadata["usermetadata"] == {"trial": 3}


def test_write_sidecar_single_segment(make_wav, tmp_path):
    left = make_wav("left.wav", ramp(100))
    right = make_wav("right.wav", ramp(100))
    start = datetime(2025, 5, 4, tzinfo=UTC)
    segment = Segment([left, str(right)], start=start)
    path = write_sidecar(segment, tmp_path / "stack.sound.yaml")
    assert load_sidecar(path).segments == (Segment(("left.wav", "right.wav"), start),)
    with open_sound(path) as sound:
        assert sound.nframes == 100
        assert sound.nchannels == 2


def test_write_sidecar_elsewhere_keeps_paths_relative(make_wav, tmp_path):
    wav = make_wav("rec.wav", ramp(100))
    (tmp_path / "meta").mkdir()
    path = write_sidecar(wav, tmp_path / "meta" / "session.yaml")
    assert load_sidecar(path).segments == (Segment(("../rec.wav",)),)
    assert open_sound(path).nframes == 100


def test_write_sidecar_rejects_bad_input(make_wav, tmp_path):
    wav = make_wav("rec.wav", ramp(100))
    with pytest.raises(ValueError, match="`samplerate`"):
        write_sidecar(wav, samplerate=-1)
    with pytest.raises(ValueError, match="at least one audio file"):
        write_sidecar([])
    assert not (tmp_path / "rec.sound.yaml").exists()


def test_write_sidecar_names_a_multi_file_sidecar_after_first_and_last(make_wav):
    first = make_wav("LS_50331.WAV", ramp(100))
    second = make_wav("LS_50332.WAV", ramp(50, 1, 100))
    path = write_sidecar([first, second])
    assert path.name == "LS_50331-LS_50332.sound.yaml"
    assert open_sound(path).nframes == 150
    # neither member file is taken over by the recording's sidecar
    assert open_sound(first).nframes == 100
    assert open_sound(second).nframes == 50


def test_write_sidecar_names_a_channel_split_sidecar_as_a_range(make_wav):
    left, right = make_wav("L.wav", ramp(100)), make_wav("R.wav", ramp(100))
    assert write_sidecar([[left, right]]).name == "L-R.sound.yaml"


# --- pairing an audio file with its sidecar ---------------------------------


def test_audio_file_does_not_open_a_sidecar_that_describes_more(make_wav, tmp_path):
    first = make_wav("r1.wav", ramp(100))
    make_wav("r2.wav", ramp(50, 1, 100))
    sidecar = write(tmp_path, "sound: 1\nsegments: [r1.wav, r2.wav]\n", "r1.sound.yaml")
    with open_sound(first) as raw, open_sound(sidecar) as combined:
        assert raw.nframes == 100
        assert combined.nframes == 150


def test_audio_ignores_unrelated_and_malformed_sidecars(make_wav, tmp_path):
    wav = make_wav("rec.wav", ramp(100))
    other = make_wav("other.wav", ramp(50))
    sidecar = write_sidecar(other, path=tmp_path / "rec.sound.yaml")
    with open_sound(wav) as raw, open_sound(sidecar) as described:
        assert raw.nframes == 100
        assert described.nframes == 50
    sidecar.write_text("invalid: [", encoding="utf-8")
    with open_sound(wav) as raw:
        assert raw.nframes == 100
    with pytest.raises(ValueError, match="YAML"):
        open_sound(sidecar)


def test_select_alternative_descriptions_explicitly(make_wav, tmp_path):
    wav = make_wav("rec.wav", ramp(10))
    default = write_sidecar(wav, samplerate=47998.7)
    alternative = write_sidecar(wav, path=tmp_path / "other.yml", samplerate=48001.5)
    for path, rate in [(wav, 48000), (default, 47998.7), (alternative, 48001.5)]:
        with open_sound(path) as snd:
            assert (snd.source_path, snd.path, snd.samplerate) == (path, wav, rate)


# --- save_sidecar -----------------------------------------------------------

HAND_WRITTEN = """\
# Dawn chorus session, reed bed
sound: 1

segments:
  - r1.wav   # first card
  - files: r2.wav
    start: 2025-05-03 04:13:00+02:00   # from my notebook

# measured against GPS
samplerate: 47998.7
timezone: Europe/Amsterdam

metadata:
  recordist: Gabriël Beckers   # that's me
  notes: "windy"
usermetadata:
  comment: |
    Site #7
    Light rain.
  time_of_day: 14:12:10
  tag: 007
"""


def test_save_sidecar_writes_a_new_file(tmp_path):
    sc = Sidecar(segments=(Segment(("a.wav",)),), samplerate=47998.7)
    save_sidecar(sc, tmp_path / "a.sound.yaml")
    assert load_sidecar(tmp_path / "a.sound.yaml") == sc


def test_save_sidecar_rewrites_yaml_and_keeps_user_comments(tmp_path):
    path = write(tmp_path, HAND_WRITTEN)
    old = load_sidecar(path)
    new = dataclasses.replace(
        old,
        samplerate=48001.2,
        fill=0,
        timezone=None,
        metadata={**old.metadata, "notes": "calm", "technique": "AB"},
    )
    save_sidecar(new, path)
    assert load_sidecar(path) == new
    assert "# measured against GPS" not in path.read_text(encoding="utf-8")
    assert load_sidecar(path).usermetadata["comment"] == "Site #7\nLight rain.\n"
    other = tmp_path / "dump.yaml"
    dump_sidecar(new, other)
    assert path.read_bytes() == other.read_bytes()


def test_save_sidecar_unchanged_leaves_the_file_alone(tmp_path, monkeypatch):
    from sound import _sidecar

    path = tmp_path / "session.yaml"
    original = (HAND_WRITTEN + "fill: .nan\n").replace("\n", "\r\n").encode("utf-8-sig")
    path.write_bytes(original)
    monkeypatch.setattr(
        _sidecar, "_write_text", lambda *args: pytest.fail("unexpected write")
    )
    save_sidecar(load_sidecar(path), path)
    assert path.read_bytes() == original


def test_save_sidecar_preserves_numeric_looking_text(tmp_path):
    """Text that looks like a number or a time must still come back as text."""
    path = write(tmp_path, HAND_WRITTEN)
    tricky = {"a": "007", "b": "14:12:10", "c": "no", "d": "1e3", "e": "2025-05-03"}
    new = dataclasses.replace(
        load_sidecar(path),
        usermetadata=tricky,
        segments=(Segment(("r1.wav",), datetime(2025, 5, 3, 4, 0, tzinfo=CEST)),),
    )
    save_sidecar(new, path)
    assert load_sidecar(path) == new


@pytest.mark.parametrize(
    "text",
    [
        "just: some other yaml",
        "sound: 2\nsegments: [b.wav]",
        "sound: 1\nsound: 1\nsegments: [b.wav]",
    ],
)
def test_save_sidecar_preserves_unreadable_existing_file(tmp_path, text):
    path = write(tmp_path, text)
    sc = Sidecar(segments=(Segment(("a.wav",)),))
    with pytest.raises(ValueError):
        save_sidecar(sc, path)
    assert path.read_text(encoding="utf-8") == text
    dump_sidecar(sc, path)
    assert load_sidecar(path) == sc


def test_save_sidecar_changes_scalar_types_inside_user_metadata(tmp_path):
    path = write(
        tmp_path, "sound: 1\nsegments: [a.wav]\nusermetadata: {items: [1, true, 1.0]}\n"
    )
    updated = dataclasses.replace(
        load_sidecar(path), usermetadata={"items": [True, 1.0, 1]}
    )
    save_sidecar(updated, path)
    items = load_sidecar(path).usermetadata["items"]
    assert [type(item) for item in items] == [bool, float, int]


# --- arranging files and folders into one recording ------------------------


@pytest.fixture
def takes(tmp_path):
    """Three takes of a recorder that writes each channel to a file of its own."""
    from conftest import wav_bytes

    root = tmp_path / "card"
    for take, clock in ((9, "04:00:00"), (10, "04:00:01"), (11, "04:00:02")):
        folder = root / f"rec_{take:03d}.TAKE"
        folder.mkdir(parents=True)
        for track in (1, 2, 10):
            (folder / f"rec_{take:03d}_Tr{track}.WAV").write_bytes(
                wav_bytes(
                    ramp(1000, 1, 1000 * take + track),
                    1000,
                    extra=bext_chunk("2025-05-03", clock),
                )
            )
    (root / "rec_009.TAKE" / ".hidden.wav").write_bytes(b"")
    (root / "rec_009.TAKE" / "notes.txt").write_text("not audio")
    (root / "old.sound.yaml").write_text("sound: 1\nsegments: [x.wav]\n")
    return root


def names(segments):
    return [[f.name for f in files] for files in segments]


def test_arrange_files_stacks_what_is_simultaneous_folder_by_folder(takes):
    from sound import arrange_files

    segments = arrange_files([takes])
    assert names(segments) == [
        [f"rec_{take:03d}_Tr{track}.WAV" for track in (1, 2, 10)]
        for take in (9, 10, 11)
    ]
    # The same from the folders, or from the files in any order, each once.
    folders = sorted(takes.glob("*.TAKE"), reverse=True)
    assert arrange_files(folders) == segments
    files = [
        f
        for folder in folders
        for f in folder.iterdir()
        if f.is_file() and not f.name.startswith(".") and f.suffix.lower() == ".wav"
    ]
    assert arrange_files([*files, takes]) == segments

    path = write_sidecar(segments)
    assert path == takes / "rec_009-rec_011.sound.yaml"
    assert load_sidecar(path).segments[0].files[0] == "rec_009.TAKE/rec_009_Tr1.WAV"
    with open_sound(path) as sound:
        assert (sound.nframes, sound.nchannels) == (3000, 3)
        assert sound.read_frames(1000, 1)[0, 2] == pytest.approx(
            ((10000 + 10) * 10 % 65536 - 65536) / 32768
        )


@pytest.mark.parametrize("last_frames", [1000, 900])
def test_arrange_files_keeps_stereo_splits_sequential(make_wav, last_frames):
    from sound import arrange_files

    same = bext_chunk("2015-06-11", "15:43:42")
    files = [
        make_wav(f"part{i}.wav", ramp(frames, 2), 1000, extra=same)
        for i, frames in ((1, 1000), (2, 1000), (10, last_frames))
    ]
    assert arrange_files(files[::-1]) == [[path] for path in files]


def test_arrange_files_checks_each_mono_take_independently(make_wav, tmp_path):
    from sound import arrange_files

    for i, frames in enumerate((1000, 900, 800)):
        start = bext_chunk("2025-05-03", f"04:00:0{i}")
        for channel in ("a", "b"):
            make_wav(f"{channel}{i}.wav", ramp(frames), 1000, extra=start)
    # A third file at a different rate makes only the first take ambiguous.
    make_wav("c0.wav", ramp(1000), 2000, extra=bext_chunk("2025-05-03", "04:00:00"))
    assert names(arrange_files([tmp_path])) == [
        ["a0.wav"],
        ["a1.wav", "b1.wav"],
        ["a2.wav", "b2.wav"],
        ["b0.wav"],
        ["c0.wav"],
    ]


def test_arrange_files_keeps_apart_what_is_not_simultaneous(make_wav, tmp_path):
    from sound import arrange_files

    same = bext_chunk("2025-05-03", "04:00:00")
    a = make_wav("a.wav", ramp(1000), 1000, extra=same)
    make_wav("b.wav", ramp(1000), 1000, extra=same)
    make_wav("c.wav", ramp(900), 1000, extra=same)  # another length
    make_wav("d.wav", ramp(1000), 1000, extra=bext_chunk("2025-05-03", "04:00:01"))
    make_wav("e.wav", ramp(1000), 1000)  # do not say when they start
    make_wav("f.wav", ramp(1000), 1000)
    (tmp_path / "g.wav").write_bytes(b"not audio at all")
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.wav").write_bytes(a.read_bytes())  # the same, in another folder
    assert names(arrange_files([tmp_path])) == [
        ["a.wav"],
        ["b.wav"],
        ["c.wav"],
        ["d.wav"],
        ["e.wav"],
        ["f.wav"],
        ["g.wav"],
        ["a.wav"],
    ]
    assert arrange_files([]) == []


def test_default_sidecar_path_is_where_all_files_are(tmp_path):
    from sound import default_sidecar_path

    a, b = tmp_path / "a" / "x.wav", tmp_path / "b" / "y.wav"
    assert default_sidecar_path([[a]]) == tmp_path / "a" / "x.sound.yaml"
    assert default_sidecar_path([[a, a.with_name("z.wav")]]) == (
        tmp_path / "a" / "x-z.sound.yaml"
    )
    assert default_sidecar_path([[a], [b]]) == tmp_path / "a-b.sound.yaml"
    # A file beside a folder, and files that are all below one folder.
    assert default_sidecar_path([[tmp_path / "w.wav"], [b]]) == (
        tmp_path / "w-b.sound.yaml"
    )
    deep = tmp_path / "a" / "t1" / "x.wav"
    assert default_sidecar_path([[deep], [a]]) == tmp_path / "a" / "t1-x.sound.yaml"


# --- source_path --------------------------------------------------------------


def _same_recording(a, b):
    assert (a.nframes, a.samplerate, a.start_datetime, a.channels) == (
        b.nframes,
        b.samplerate,
        b.start_datetime,
        b.channels,
    )


def test_source_path_of_an_audio_file_is_the_path_as_given(make_wav, monkeypatch):
    make_wav("a.wav", ramp(100))
    monkeypatch.chdir(make_wav("b.wav", ramp(100)).parent)
    with AudioFile("a.wav") as af:
        assert af.source_path == af.path == Path("a.wav")
    with open_sound("a.wav") as snd:
        assert snd.source_path == Path("a.wav")


def test_source_path_of_a_paired_sidecar(make_wav):
    wav = make_wav("rec.wav", ramp(100))
    sidecar = write_sidecar(wav, samplerate=47998.7, channels=["mic"])
    with open_sound(wav) as raw:
        assert raw.source_path == raw.path == wav
    with open_sound(sidecar) as snd:
        assert isinstance(snd, AudioFile)
        assert snd.source_path == sidecar
        assert snd.path == wav
        with open_sound(snd.source_path) as again:
            _same_recording(snd, again)
    with AudioFile(wav) as af:  # opened directly, the sidecar is not applied
        assert af.source_path == wav


def test_source_path_of_a_one_segment_sidecar(make_wav, tmp_path):
    wav = make_wav("rec.wav", ramp(100))
    sidecar = write_sidecar(wav, path=tmp_path / "other.sound.yaml", samplerate=47000)
    with open_sound(sidecar) as snd:
        assert isinstance(snd, AudioFile)
        assert (snd.source_path, snd.path) == (sidecar, wav)
        with open_sound(snd.source_path) as again:
            _same_recording(snd, again)


def test_source_path_belongs_to_the_whole_not_its_parts(make_wav):
    left, right = make_wav("L.wav", ramp(100)), make_wav("R.wav", ramp(100))
    both = make_wav("LR.wav", ramp(100, 2))
    sidecar = write_sidecar([[left, right], both])
    with open_sound(sidecar) as snd:
        assert isinstance(snd, SegmentedSound)
        assert snd.source_path == sidecar
        stack, second = snd.children
        assert isinstance(stack, ChannelStackSound)
        assert stack.source_path is None
        assert [c.source_path for c in stack.children] == [left, right]
        assert second.source_path == both
        with open_sound(snd.source_path) as again:
            _same_recording(snd, again)


def test_sidecar_in_memory_has_no_source_path(make_wav, tmp_path):
    make_wav("a.wav", ramp(100))
    make_wav("b.wav", ramp(100))
    one = Sidecar(segments=(Segment(("a.wav",)),), samplerate=47000)
    with sound_from_sidecar(one, tmp_path) as snd:
        assert isinstance(snd, AudioFile)
        assert snd.source_path is None
    two = Sidecar(segments=(Segment(("a.wav",)), Segment(("b.wav",))))
    with sound_from_sidecar(two, tmp_path) as snd:
        assert snd.source_path is None


def test_sounds_combined_in_code_have_no_source_path(make_wav):
    start = "2025-05-03T04:00:00"
    a = AudioFile(make_wav("a.wav", ramp(100), 1000), start_datetime=start)
    b = AudioFile(make_wav("b.wav", ramp(100), 1000), start_datetime=start)
    assert SegmentedSound([a, b]).source_path is None
    assert ChannelStackSound([a, b]).source_path is None
    b2 = AudioFile(b.path, start_datetime="2025-05-03T04:00:01")
    assert SegmentedSound.from_datetimes([a, b2]).source_path is None
