"""Annotations: the file they are kept in, and what they are in seconds and hertz."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import bext_chunk, ramp

from sound import (
    Annotation,
    AudioFile,
    annotation_table,
    annotations_path,
    open_sound,
    read_annotations,
    write_annotations,
)


def test_annotations_are_kept_beside_the_recording(tmp_path):
    assert annotations_path(tmp_path / "night.wav") == tmp_path / "night.annot.csv"
    assert annotations_path("night.sound.yaml").name == "night.annot.csv"
    assert annotations_path("a.b.FLAC").name == "a.b.annot.csv"
    assert annotations_path("night.annot.csv").name == "night.annot.csv"


def test_annotations_are_written_and_read_back(tmp_path):
    path = tmp_path / "rec.annot.csv"
    annotations = [
        Annotation(481200, 502800, 0.0417, 0.125, None, "song", 'male, "perched"'),
        Annotation(10, 20, label="tick", channel=1, note="two\nlines"),
        Annotation(0, 1),
    ]
    assert write_annotations(path, annotations) == path
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "start_frame,stop_frame,low,high,channel,label,note"
    assert lines[1] == '481200,502800,0.0417,0.125,,song,"male, ""perched"""'
    assert read_annotations(path) == annotations
    assert not list(tmp_path.glob("*.part"))


def test_other_columns_and_another_order_are_kept(tmp_path):
    path = tmp_path / "rec.annot.csv"
    path.write_text(
        "label, stop_frame,start_frame,species,sure\n"
        "song,200,100,Parus major,yes\n"
        "\n"
        "call,400.0,300,,\n",
        encoding="utf-8",
    )
    first, second = read_annotations(path)
    assert (first.start, first.stop, first.label) == (100, 200, "song")
    assert first.extra == {"species": "Parus major", "sure": "yes"}
    assert (second.low, second.channel, second.stop) == (None, None, 400)
    write_annotations(path, [first, Annotation(5, 6, label="new"), second])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("label,note,species,sure")
    assert lines[1] == "100,200,,,,song,,Parus major,yes"
    assert lines[2] == "5,6,,,,new,,,"


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("start,stop\n1,2\n", "needs the columns"),
        ("start_frame,stop_frame\n1,\n", "line 2: `start_frame` and `stop_frame`"),
        ("start_frame,stop_frame\n5,5\n", "line 2: an annotation needs frames"),
        ("start_frame,stop_frame\n1.5,3\n", "line 2, start_frame: '1.5'"),
        ("start_frame,stop_frame,low\n1,3,0.1\n", "both `low` and `high`"),
        ("start_frame,stop_frame,low,high\n1,3,0.1,0.7\n", "fractions of the sample"),
        ("start_frame,stop_frame,channel\n1,3,left\n", "channel: 'left'"),
    ],
)
def test_what_is_wrong_in_a_file_is_said_with_its_line(tmp_path, text, said):
    path = tmp_path / "rec.annot.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=said):
        read_annotations(path)


def test_an_annotation_of_a_sound_from_seconds_and_hertz(make_wav):
    wav = make_wav("rec.wav", ramp(48000, 2))
    with open_sound(wav) as sound:
        a = Annotation.of(sound, 0.25, 0.5, 3000, 6000, seconds=True, label=" song ")
        assert (a.start, a.stop, a.low, a.high, a.label) == (
            12000,
            24000,
            0.0625,
            0.125,
            "song",
        )
        assert Annotation.of(sound, 10.2, 20.5) == Annotation(10, 21)
        # All frequencies are none in particular; one side is a band.
        assert Annotation.of(sound, 0, 5, 0, 30000).low is None
        assert Annotation.of(sound, 0, 5, 1200).high == 0.5
        assert Annotation.of(sound, 0, 5, high=1200).low == 0


def test_the_table_follows_the_sample_rate_of_the_recording(make_wav, tmp_path):
    from sound import Channel, write_sidecar

    wav = make_wav(
        "rec.wav", ramp(48000, 2), extra=bext_chunk("2025-05-03", "04:12:10")
    )
    annotations = [
        Annotation(12000, 24000, 0.0625, 0.125, 1, "song", "a note"),
        Annotation(0, 48000),
    ]
    path = write_annotations(annotations_path(wav), annotations)
    with open_sound(wav) as sound:
        song, everything = annotation_table(path, sound)
    assert (song["start_s"], song["stop_s"], song["duration_s"]) == (0.25, 0.5, 0.25)
    assert (song["low_hz"], song["high_hz"]) == (3000, 6000)
    assert song["start_datetime"] == datetime(2025, 5, 3, 4, 12, 10, 250000, tzinfo=UTC)
    assert song["stop_datetime"] - song["start_datetime"] == timedelta(seconds=0.25)
    assert (song["channel"], song["label"], song["note"]) == ("ch1", "song", "a note")
    assert (everything["low_hz"], everything["high_hz"]) == (0, 24000)
    assert everything["channel"] is None

    # The same file, of a recording that was really ten times as fast.
    write_sidecar(wav, samplerate=480000, channels=["left", Channel("right")])
    with open_sound(wav) as sound:
        song = annotation_table(annotations, sound)[0]
    assert (song["start_s"], song["stop_s"]) == (0.025, 0.05)
    assert (song["low_hz"], song["high_hz"]) == (30000, 60000)
    assert song["channel"] == "right"


def test_a_selection_table_for_raven(make_wav):
    from sound import raven_selections_path, write_raven_selections

    wav = make_wav("rec.wav", ramp(48000, 2))
    annotations = [
        Annotation(12000, 24000, 0.0625, 0.125, 1, "song", "male,\tperched\nhigh"),
        Annotation(0, 48000, extra={"species": "Parus major"}),
    ]
    target = raven_selections_path(wav)
    assert target == wav.with_name("rec.Table.1.selections.txt")
    with open_sound(wav) as sound:
        assert write_raven_selections(target, annotations, sound) == target
    rows = [line.split("\t") for line in target.read_text("utf-8").splitlines()]
    assert rows[0] == [
        "Selection",
        "View",
        "Channel",
        "Begin Time (s)",
        "End Time (s)",
        "Low Freq (Hz)",
        "High Freq (Hz)",
        "Annotation",
        "Note",
        "species",
    ]
    assert rows[1] == [
        "1",
        "Spectrogram 1",
        "2",
        "0.250000000",
        "0.500000000",
        "3000.000",
        "6000.000",
        "song",
        "male, perched high",
        "",
    ]
    assert rows[2][2:7] == ["1", "0.000000000", "1.000000000", "0.000", "24000.000"]
    assert rows[2][-1] == "Parus major"
    assert all(len(row) == 10 for row in rows)


def test_raven_gets_the_rate_of_the_files_and_time_without_gaps(make_wav, tmp_path):
    from sound import (
        SegmentedSound,
        file_samplerate,
        write_raven_selections,
        write_sidecar,
    )

    a = make_wav("a.wav", ramp(1000), 1000)
    b = make_wav("b.wav", ramp(1000), 1000)
    annotations = [Annotation(500, 2500, 0.1, 0.2)]
    target = tmp_path / "out.txt"

    def cells(sound, **how):
        write_raven_selections(target, annotations, sound, **how)
        return target.read_text("utf-8").splitlines()[1].split("\t")[3:7]

    # A sidecar that says the recording was really ten times as fast: Raven
    # reads the files, so it is told what they say; or else what is asked.
    sidecar = write_sidecar([a, b], samplerate=10000)
    with open_sound(sidecar) as sound:
        assert (sound.samplerate, file_samplerate(sound)) == (10000, 1000)
        assert cells(sound) == ["0.500000000", "2.000000000", "100.000", "200.000"]
        assert cells(sound, samplerate=sound.samplerate) == [
            "0.050000000",
            "0.200000000",
            "1000.000",
            "2000.000",
        ]
    # A second of nothing between the files is not counted, as in Raven.
    with AudioFile(a) as first, AudioFile(b) as second:
        gapped = SegmentedSound([first, second], offsets=[0, 2000], fill=0)
        assert gapped.nframes == 3000
        assert cells(gapped)[:2] == ["0.500000000", "1.500000000"]


def test_file_samplerate_of_a_file_with_its_own_sidecar(make_wav):
    from sound import file_samplerate, write_sidecar

    path = make_wav("night.wav", ramp(1000), 48000)
    with open_sound(path) as sound:
        assert file_samplerate(sound) == sound.samplerate == 48000
    write_sidecar([path], samplerate=47999.3)
    with open_sound(path) as sound:
        assert sound.samplerate == 47999.3
        assert file_samplerate(sound) == 48000
