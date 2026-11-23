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
        "Label",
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


# ---------------------------------------------------------------------------
# Structure: parts of parts
# ---------------------------------------------------------------------------


def test_annotations_of_others_are_kept_in_annotations_of_their_own(tmp_path):
    from sound import annotations_path

    assert annotations_path(tmp_path / "night.wav", "hanna") == (
        tmp_path / "night.hanna.annot.csv"
    )
    assert annotations_path("night.sound.yaml", "a_1-b").name == "night.a_1-b.annot.csv"
    for wrong in ("", "a.b", "a b", "../x"):
        with pytest.raises(ValueError, match="variant"):
            annotations_path("night.wav", wrong)


def test_structure_is_written_only_when_there_is_some(tmp_path):
    path = tmp_path / "rec.annot.csv"
    song = Annotation(0, 100, id="s1", level="song", annotator="hb", extra={"x": "1"})
    syllable = Annotation(
        10,
        20,
        0.05,
        0.1,
        1,
        "A",
        id="y1",
        level="syllable",
        parent="s1",
        flags="shifted overlapped",
        edges="snap",
        snap="threshold_db=12.0 hop=32",
    )
    write_annotations(path, [song, syllable])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == (
        "start_frame,stop_frame,low,high,channel,label,note,"
        "id,level,parent,flags,edges,snap,annotator,x"
    )
    assert lines[2].endswith(
        ",y1,syllable,s1,overlapped shifted,snap,threshold_db=12.0 hop=32,,"
    )
    back = read_annotations(path)
    assert back == [song, syllable]
    assert back[1].flags == frozenset({"shifted", "overlapped"})
    assert back[0].extra == {"x": "1"}
    # Without any structure the file is as it always was.
    write_annotations(path, [Annotation(0, 1, label="a")])
    assert path.read_text(encoding="utf-8").splitlines()[0].endswith("label,note")


@pytest.mark.parametrize(
    "kwargs, said",
    [
        ({"flags": {"two words"}}, "one word"),
        ({"edges": "guessed"}, "edges"),
        ({"level": " song"}, "level"),
        ({"id": "a", "parent": "a"}, "itself"),
    ],
)
def test_what_structure_is_not_allowed(kwargs, said):
    with pytest.raises(ValueError, match=said):
        Annotation(0, 1, **kwargs)


def test_an_id_is_used_once_in_a_file(tmp_path):
    from sound import new_annotation_id

    path = tmp_path / "rec.annot.csv"
    with pytest.raises(ValueError, match="more than once"):
        write_annotations(path, [Annotation(0, 1, id="a"), Annotation(1, 2, id="a")])
    assert not path.exists()
    path.write_text("start_frame,stop_frame,id\n0,1,a\n1,2,\n2,3,\n3,4,a\n")
    with pytest.raises(ValueError, match=r"line 5.*taken"):
        read_annotations(path)
    ids = {new_annotation_id() for _ in range(100)}
    assert len(ids) == 100 and all(len(i) == 8 for i in ids)
    assert new_annotation_id(taken=ids) not in ids


def test_the_part_finds_its_whole():
    from sound import find_parent

    bout = Annotation(0, 1000, id="b", level="song")
    left = Annotation(0, 400, id="s1", level="song", channel=0)
    right = Annotation(400, 900, id="s2", level="song", channel=1)
    nameless = Annotation(0, 1000, level="song")
    songs = [bout, left, right, nameless]
    # The middle decides; the shortest of those that hold it wins.
    assert find_parent(Annotation(300, 480, channel=0), songs, "song") is left
    assert find_parent(Annotation(380, 500, channel=1), songs, "song") is right
    # Another channel's song is not the whole of it; one of all channels is.
    assert find_parent(Annotation(100, 200, channel=1), songs, "song") is bout
    assert find_parent(Annotation(950, 990), songs, "song") is bout
    assert find_parent(Annotation(950, 990), songs, "bout") is None
    # Never its own whole, but one around it.
    assert find_parent(left, songs, "song") is bout


# ---------------------------------------------------------------------------
# From Raven
# ---------------------------------------------------------------------------


def test_raven_tables_are_read_back_as_they_were_written(make_wav):
    from sound import (
        raven_selections_path,
        read_raven_selections,
        write_raven_selections,
    )

    wav = make_wav("rec.wav", ramp(48000, 2))
    annotations = [
        Annotation(12000, 24000, 0.0625, 0.125, 1, "song", "male", {"species": "P"}),
        Annotation(0, 48000, None, None, 0, "", ""),
    ]
    with open_sound(wav) as sound:
        target = write_raven_selections(raven_selections_path(wav), annotations, sound)
        back = read_raven_selections(target, sound)
    assert back == annotations
    assert back[0].extra == {"species": "P"}


def test_a_raven_table_with_two_views_and_gaps(make_wav, tmp_path):
    from sound import SegmentedSound, read_raven_selections

    a = make_wav("a.wav", ramp(1000), 1000)
    b = make_wav("b.wav", ramp(1000), 1000)
    table = tmp_path / "t.txt"
    table.write_text(
        "Selection\tView\tChannel\tBegin Time (s)\tEnd Time (s)\t"
        "Low Freq (Hz)\tHigh Freq (Hz)\tAnnotation\tNotes\tgroup_id\n"
        "1\tWaveform 1\t1\t0.5\t1.0\t0\t500\twave\t\t1\n"
        "1\tSpectrogram 1\t1\t0.5\t1.0\t100\t200\tA\tclear\t1\n"
        "2\tSpectrogram 1\t1\t1.0\t1.5\t0\t600\tB\t\t2\n",
        encoding="utf-8",
    )
    with AudioFile(a) as first, AudioFile(b) as second:
        gapped = SegmentedSound([first, second], offsets=[0, 2000], fill=0)
        one, two = read_raven_selections(table, gapped)
    # Raven counts no gaps: 1.0 s is the end of the first file, or the start
    # of the second.
    assert (one.start, one.stop, one.label, one.note) == (500, 1000, "A", "clear")
    assert (one.low, one.high, one.channel) == (0.1, 0.2, None)
    assert (two.start, two.stop, two.low, two.high) == (2000, 2500, None, None)
    assert two.extra == {"group_id": "2"}


def test_a_table_of_spectrolipi(make_wav, tmp_path):
    from sound import read_raven_selections

    wav = make_wav("XC1.wav", ramp(4 * 44100, 2), 44100)
    table = tmp_path / "XC1-Olive Warbler.txt"
    table.write_text(
        "File\tSelection\tView\tChannel\tBegin Time (s)\tEnd Time (s)\t"
        "Low Freq (Hz)\tHigh Freq (Hz)\tCommon name\tScientific name\tSex\t"
        "Life stage\tSound type(s)\tNotes\tgroup_id\n"
        "XC1.mp3\t1\t1\t2\t1.7791\t3.2443\t1798.3467\t6928.9256\tOlive Warbler\t"
        "Peucedramus taeniatus\t\t\t\t\t1\n",
        encoding="utf-8",
    )
    with open_sound(wav) as sound:
        (song,) = read_raven_selections(table, sound)
    assert (song.start, song.stop, song.channel) == (78458, 143074, 1)
    assert song.high * 44100 == pytest.approx(6928.9256)
    assert song.extra["Scientific name"] == "Peucedramus taeniatus"


@pytest.mark.parametrize(
    "row, said",
    [
        ("1\t3\t0\t1", "channel 3"),
        ("1\t1\t1\t0.5", "not a stretch"),
        ("1\t1\t0\t9", "not a stretch"),
        ("1\t1\tx\t1", "line 2, Begin Time"),
    ],
)
def test_what_is_wrong_in_a_raven_table_is_said(make_wav, tmp_path, row, said):
    from sound import read_raven_selections

    wav = make_wav("rec.wav", ramp(1000, 2), 1000)
    table = tmp_path / "t.txt"
    table.write_text(f"Selection\tChannel\tBegin Time (s)\tEnd Time (s)\n{row}\n")
    with open_sound(wav) as sound, pytest.raises(ValueError, match=said):
        read_raven_selections(table, sound)


def test_an_annotation_of_a_sound_with_its_structure(make_wav):
    wav = make_wav("rec.wav", ramp(48000), 48000)
    with open_sound(wav) as sound:
        a = Annotation.of(
            sound, 0.1, 0.2, seconds=True, level="syllable", flags="buzz", id="x"
        )
    assert (a.start, a.stop, a.level, a.flags, a.id) == (
        4800,
        9600,
        "syllable",
        frozenset({"buzz"}),
        "x",
    )
