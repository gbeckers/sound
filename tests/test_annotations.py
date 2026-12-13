"""Annotations: the file they are kept in, and what they are in seconds and hertz."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from conftest import bext_chunk, ramp

from sound import (
    Annotation,
    AnnotationFile,
    AudioFile,
    annotation_table,
    annotations_path,
    open_sound,
    read_annotation_file,
    read_annotations,
    write_annotations,
)


def test_annotations_are_kept_beside_the_recording(tmp_path):
    assert annotations_path(tmp_path / "night.wav") == tmp_path / "night.wav.annot.json"
    assert annotations_path("night.sound.yaml").name == "night.sound.yaml.annot.json"
    assert annotations_path("a.b.FLAC").name == "a.b.FLAC.annot.json"
    assert annotations_path("night.annot.json").name == "night.annot.json"


def test_annotations_are_written_and_read_back(tmp_path):
    path = tmp_path / "rec.annot.json"
    annotations = [
        Annotation(
            481200, 502800, 0.0417, 0.125, None, "song", 'male, "perched"', id="song"
        ),
        Annotation(10, 20, label="tick", channel=1, note="two\nlines"),
        Annotation(0, 1, id="tick"),
    ]
    assert write_annotations(path, annotations) == path
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[:4] == [
        "{",
        ' "format": "sound-annotations",',
        ' "version": 1,',
        ' "annotations": [',
    ]
    # One annotation per line, and what is empty is left out.
    assert lines[4] == (
        '  {"start_frame": 481200, "stop_frame": 502800, "low": 0.0417, '
        '"high": 0.125, "label": "song", "note": "male, \\"perched\\"", "id": "song"},'
    )
    assert lines[6] == '  {"start_frame": 0, "stop_frame": 1, "id": "tick"}'
    assert lines[7:] == [" ]", "}"]
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1
    assert read_annotations(path) == annotations
    assert not list(tmp_path.glob("*.part"))


def test_the_settings_of_the_recording_are_kept_in_its_file(tmp_path):
    path = tmp_path / "rec.annot.json"
    # By name, as the program that finds edges gives them; not looked into.
    settings = {"threshold_db": 8.0, "decay_db": 20.0, "dip_db": None}
    write_annotations(path, [], snap=settings)
    assert ' "annotations": []' in path.read_text(encoding="utf-8")
    read = read_annotation_file(path)
    assert (read.annotations, read.snap) == ((), settings)
    # Without them, the defaults are meant and none are written.
    write_annotations(path, [Annotation(0, 1)])
    assert '"snap"' not in path.read_text(encoding="utf-8")
    assert read_annotation_file(path).snap is None
    # They are kept as they are: nothing is filled in or left out.
    path.write_text(
        '{"format": "sound-annotations", "version": 1, "snap": {"hop": 32}}'
    )
    read = read_annotation_file(path)
    assert read.snap == {"hop": 32}
    write_annotations(path, read)
    assert read_annotation_file(path).snap == {"hop": 32}


def test_settings_are_names_with_values_and_a_copy():
    given = {"threshold_db": 12.0}
    annotation = Annotation(0, 10, id="a", edges="snap", snap=given)
    given["threshold_db"] = 3.0  # what was given is not what is kept
    assert annotation.snap == {"threshold_db": 12.0}
    assert annotation == Annotation(
        0, 10, id="a", edges="snap", snap={"threshold_db": 12.0}
    )
    assert annotation != Annotation(
        0, 10, id="a", edges="snap", snap={"threshold_db": 3.0}
    )
    assert hash(annotation) == hash(
        Annotation(0, 10, id="a", edges="snap", snap=dict(given))
    )
    for wrong in (3, "hop=32", [("hop", 32)], {1: 2}):
        with pytest.raises(ValueError, match="snap"):
            Annotation(0, 10, snap=wrong)


def test_settings_that_json_does_not_hold_are_not_written(tmp_path):
    path = tmp_path / "rec.annot.json"
    with pytest.raises(ValueError, match="JSON"):
        write_annotations(path, [Annotation(0, 10, snap={"window": {1, 2}})])
    with pytest.raises(ValueError, match="JSON"):
        write_annotations(path, [], snap={"window": object()})
    assert not path.exists()


def test_other_keys_are_kept(tmp_path):
    path = tmp_path / "rec.annot.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "format": "sound-annotations",
                "project": {"name": "synevo"},
                "annotations": [
                    {
                        "label": "song",
                        "stop_frame": 200,
                        "start_frame": 100,
                        "species": "Parus major",
                        "sure": True,
                    },
                    {"start_frame": 300, "stop_frame": 400, "channel": None},
                ],
            }
        ),
        encoding="utf-8",
    )
    read = read_annotation_file(path)
    first, second = read.annotations
    assert (first.start, first.stop, first.label) == (100, 200, "song")
    assert first.extra == {"species": "Parus major", "sure": True}
    assert (second.low, second.channel, second.stop) == (None, None, 400)
    assert read.extra == {"project": {"name": "synevo"}}
    write_annotations(
        path, [first, Annotation(5, 6, label="new"), second], extra=read.extra
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[3] == ' "project": {"name": "synevo"},'
    assert lines[5] == (
        '  {"start_frame": 100, "stop_frame": 200, "label": "song", '
        f'"id": "{first.id}", "species": "Parus major", "sure": true}},'
    )
    assert read_annotation_file(path).extra == read.extra
    with pytest.raises(ValueError, match="JSON"):
        write_annotations(path, [Annotation(0, 1, extra={"x": {1, 2}})])
    assert read_annotations(path)[0].extra["species"] == "Parus major"


def _file(*annotations, **top):
    return json.dumps(
        {"format": "sound-annotations", "version": 1, **top, "annotations": annotations}
    )


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("start_frame,stop_frame\n1,2\n", "not JSON"),
        ('{"annotations": []}', "not a file of annotations"),
        (_file(version=2), "later version of sound"),
        (_file({"start_frame": 1, "stop_frame": None, "id": ""}), "nonempty text"),
        (_file({"start_frame": 1, "stop_frame": None, "id": 45}), "must be text"),
        (_file({"start_frame": 1}), "annotation 1: `stop_frame`"),
        (
            _file(
                {"start_frame": 0, "stop_frame": 1}, {"start_frame": 5, "stop_frame": 5}
            ),
            "annotation 2: an annotation needs frames",
        ),
        (_file({"start_frame": 1.5, "stop_frame": 3}), "whole number of frames"),
        (_file({"start_frame": True, "stop_frame": 3}), "whole number of frames"),
        (
            _file({"start_frame": 1, "stop_frame": 3, "low": 0.1}),
            "both `low` and `high`",
        ),
        (
            _file({"start_frame": 1, "stop_frame": 3, "low": 0.1, "high": 0.7}),
            "fractions of the sample",
        ),
        (_file({"start_frame": 1, "stop_frame": 3, "channel": "left"}), "`channel`"),
        (
            _file({"start_frame": 1, "stop_frame": 3, "label": 5}),
            "`label` must be text",
        ),
        (_file({"start_frame": 1, "stop_frame": 3, "flags": "a b"}), "list of words"),
        (_file({"start_frame": 1, "stop_frame": 3, "floor_db": "-60"}), "`floor_db`"),
        (_file({"start_frame": 1, "stop_frame": 3, "rough": [0, 5]}), "`rough`"),
        (
            _file({"start_frame": 1, "stop_frame": 3, "rough": {"start_frame": 0}}),
            "`rough`: `stop_frame`",
        ),
        (
            _file(
                {
                    "start_frame": 1,
                    "stop_frame": 3,
                    "rough": {"start_frame": 5, "stop_frame": 5},
                }
            ),
            "0 <= start < stop",
        ),
        (
            _file({"start_frame": 1, "stop_frame": 3, "snap": [3]}),
            "annotation 1: `snap` must be settings by name",
        ),
        (_file(snap="hop=32"), "`snap` must be settings by name"),
        (
            '{"format": "sound-annotations", "version": 1, "annotations": {}}',
            "must be a list",
        ),
    ],
)
def test_what_is_wrong_in_a_file_is_said_with_where(tmp_path, text, said):
    path = tmp_path / "rec.annot.json"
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
        assert Annotation.of(sound, 10.2, 20.5, id="a") == Annotation(10, 21, id="a")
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
    assert song["snap"] == ""

    # Settings are words of a name and a value; one that is not used is none.
    kept = Annotation(0, 10, snap={"threshold_db": 12.0, "hop": 32, "decay_db": None})
    with open_sound(wav) as sound:
        row = annotation_table([kept], sound)[0]
    assert row["snap"] == "threshold_db=12.0 hop=32 decay_db=none"

    # The same file, of a recording that was really ten times as fast.
    sidecar = write_sidecar(wav, samplerate=480000, channels=["left", Channel("right")])
    with open_sound(sidecar) as sound:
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
    sidecar = write_sidecar([path], samplerate=47999.3)
    with open_sound(sidecar) as sound:
        assert sound.samplerate == 47999.3
        assert file_samplerate(sound) == 48000


# ---------------------------------------------------------------------------
# Structure: parts of parts
# ---------------------------------------------------------------------------


def test_annotations_of_others_are_kept_in_annotations_of_their_own(tmp_path):
    from sound import annotations_path

    assert annotations_path(tmp_path / "night.wav", "hanna") == (
        tmp_path / "night.wav.hanna.annot.json"
    )
    assert (
        annotations_path("night.sound.yaml", "a_1-b").name
        == "night.sound.yaml.a_1-b.annot.json"
    )
    for wrong in ("", "a.b", "a b", "../x"):
        with pytest.raises(ValueError, match="variant"):
            annotations_path("night.wav", wrong)


def test_structure_is_written_and_read_back(tmp_path):
    path = tmp_path / "rec.annot.json"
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
        snap={"threshold_db": 12.0, "hop": 32, "decay_db": None},
        floor_db=-61.25,
        floor_from="n1",
        rough=(5, 30, 0.04, 0.11),
    )
    write_annotations(path, [song, syllable])
    data = json.loads(path.read_text(encoding="utf-8"))
    first, second = data["annotations"]
    assert first == {
        "start_frame": 0,
        "stop_frame": 100,
        "id": "s1",
        "level": "song",
        "annotator": "hb",
        "x": "1",
    }
    assert second["flags"] == ["overlapped", "shifted"]
    assert (second["floor_db"], second["floor_from"]) == (-61.25, "n1")
    assert second["rough"] == {
        "start_frame": 5,
        "stop_frame": 30,
        "low": 0.04,
        "high": 0.11,
    }
    # The settings as they were given, also one that is not used.
    assert second["snap"] == {"threshold_db": 12.0, "hop": 32, "decay_db": None}
    back = read_annotations(path)
    assert back == [song, syllable]
    assert back[1].flags == frozenset({"shifted", "overlapped"})
    assert (back[1].floor_db, back[1].floor_from) == (-61.25, "n1")
    assert back[1].rough == (5, 30, 0.04, 0.11) and back[1].rough.low == 0.04
    # A rough box of all frequencies keeps no band.
    write_annotations(path, [Annotation(0, 10, rough=(0, 20))])
    assert json.loads(path.read_text())["annotations"][0]["rough"] == {
        "start_frame": 0,
        "stop_frame": 20,
    }
    assert read_annotations(path)[0].rough == (0, 20, None, None)
    assert back[1].snap == {"threshold_db": 12.0, "hop": 32, "decay_db": None}
    assert back[0].extra == {"x": "1"}


@pytest.mark.parametrize(
    "kwargs, said",
    [
        ({"flags": {"two words"}}, "one word"),
        ({"edges": "guessed"}, "edges"),
        ({"level": " song"}, "level"),
        ({"id": "a", "parent": "a"}, "itself"),
        ({"snap": "threshold_db=12"}, "settings by name"),
        ({"floor_db": float("nan")}, "floor_db"),
        ({"floor_from": "n1\n"}, "floor_from"),
        ({"rough": (5, 2)}, "start < stop"),
        ({"rough": (0, 2, 0.1)}, "both `low` and `high`"),
    ],
)
def test_what_structure_is_not_allowed(kwargs, said):
    with pytest.raises(ValueError, match=said):
        Annotation(0, 1, **kwargs)


def test_an_id_is_used_once_in_a_file(tmp_path):
    from sound import new_annotation_id

    path = tmp_path / "rec.annot.json"
    with pytest.raises(ValueError, match="more than once"):
        write_annotations(path, [Annotation(0, 1, id="a"), Annotation(1, 2, id="a")])
    assert not path.exists()
    path.write_text(
        _file(
            {"start_frame": 0, "stop_frame": 1, "id": "a"},
            {"start_frame": 1, "stop_frame": 2},
            {"start_frame": 2, "stop_frame": 3},
            {"start_frame": 3, "stop_frame": 4, "id": "a"},
        )
    )
    with pytest.raises(ValueError, match=r"annotation 4.*taken"):
        read_annotations(path)
    ids = {new_annotation_id() for _ in range(100)}
    assert len(ids) == 100 and all(len(i) == 32 for i in ids)
    assert new_annotation_id(taken=ids) not in ids


def test_the_part_finds_its_whole():
    from sound import find_parent

    bout = Annotation(0, 1000, id="b", level="song")
    left = Annotation(0, 400, id="s1", level="song", channel=0)
    right = Annotation(400, 900, id="s2", level="song", channel=1)
    marker = Annotation(100, level="song")
    songs = [bout, left, right, marker]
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
    # Raven has no source ID column. Each imported selection gets a new ID.
    for original, imported in zip(annotations, back, strict=True):
        assert original.id != imported.id
        assert replace(imported, id=original.id) == original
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


def test_points_roundtrip_without_implied_duration(tmp_path, make_wav):
    from sound import find_parent, write_raven_selections

    song = Annotation(0, 1000, level="song")
    onset = Annotation(0, label="onset", parent=song.id)
    end = Annotation(1000)
    assert onset.is_point and not song.is_point
    assert find_parent(onset, [song], "song") is song
    assert find_parent(end, [song], "song") is None
    with pytest.raises(ValueError):
        Annotation(-1)
    with pytest.raises(ValueError):
        Annotation(1, 1)

    path = tmp_path / "events.annot.json"
    document = AnnotationFile((onset, song, end))
    document.write(path)
    assert json.loads(path.read_text())["annotations"][0]["stop_frame"] is None
    assert read_annotation_file(path) == document
    wav = make_wav("events.wav", ramp(2000), 1000)
    with open_sound(wav) as snd:
        with pytest.raises(ValueError, match="nonnegative"):
            Annotation.of(snd, -0.1)
        assert Annotation.of(snd, 0.0016, seconds=True).start == 2
        assert Annotation.of(snd, 2.5).start == 2
        assert Annotation.of(snd, 3.5).start == 4
        row = annotation_table(document, snd)[2]
        assert row["start_s"] == 1
        assert row["duration_s"] is row["stop_s"] is row["stop_datetime"] is None
        target = tmp_path / "selections.txt"
        target.write_text("original")
        with pytest.raises(ValueError, match="point"):
            write_raven_selections(target, document, snd)
        assert target.read_text() == "original"


def test_legacy_id_assignment_and_editing(tmp_path):
    path = tmp_path / "rec.annot.json"
    row = {"start_frame": 1, "stop_frame": 2}
    path.write_text(_file(row, row, {**row, "id": "existing"}))
    original = path.read_bytes()
    doc = read_annotation_file(path)
    a, b, c = doc
    assert a.id and b.id and a.id != b.id
    assert c.id == "existing"
    assert doc == read_annotation_file(path)
    assert path.read_bytes() == original
    doc = doc.replace(a.id, start=0, label="A")
    replace(doc, annotations=tuple(reversed(doc.annotations))).write(path)
    assert [item.id for item in read_annotations(path)] == [c.id, b.id, a.id]
    assert all(item["id"] for item in json.loads(path.read_text())["annotations"])
    with pytest.raises(KeyError):
        doc.replace("unknown", label="B")
    with pytest.raises(ValueError, match="preserve"):
        doc.replace(a.id, id="replacement")


def test_parent_integrity_on_read_and_write(tmp_path):
    path = tmp_path / "rec.annot.json"
    a = Annotation(0, id="a", parent="b")
    b = Annotation(10, id="b", parent="c")
    c = Annotation(20, id="c", parent="a")
    for items, message in [([a], "unknown parent"), ([a, b, c], "cycle")]:
        with pytest.raises(ValueError, match=message):
            AnnotationFile(items)
        path.write_text(
            _file(
                *[
                    {
                        "start_frame": i.start,
                        "stop_frame": None,
                        "id": i.id,
                        "parent": i.parent,
                    }
                    for i in items
                ]
            )
        )
        with pytest.raises(ValueError, match=message):
            read_annotation_file(path)
        original = path.read_bytes()
        with pytest.raises(ValueError, match=message):
            write_annotations(path, items)
        assert path.read_bytes() == original


def test_document_edit_preserves_metadata_and_unknown_methods(tmp_path):
    path = tmp_path / "birds.annot.json"
    data = {"bird": {"rings": ["red", "blue"]}}
    methods = {"lab": {"version": 1, "settings": [None, 2.5, True]}}
    a = Annotation(10, 20, usermetadata=data, extensions=methods, extra={"legacy": 1})
    doc = AnnotationFile(
        (a,), usermetadata=data, extensions=methods, extra={"project": "birds"}
    )
    data["bird"]["rings"].clear()
    methods["lab"].clear()
    for thing in (a, doc):
        thing.usermetadata["bird"]["rings"].clear()
        thing.extensions["lab"].clear()
        assert thing.usermetadata["bird"]["rings"] == ["red", "blue"]
        assert thing.extensions["lab"]["settings"] == [None, 2.5, True]
    doc.write(path)
    expected = json.loads(path.read_text())
    expected["annotations"][0]["label"] = "changed"
    read_annotation_file(path).replace(a.id, label="changed").write(path)
    assert json.loads(path.read_text()) == expected
    assert a.label == ""


@pytest.mark.parametrize(
    "kwargs",
    [
        {"extensions": {"lab": 1}},
        {"extensions": {"": {}}},
        {"usermetadata": {"bad": float("inf")}},
        {"usermetadata": {"nested": {3: "key"}}},
        {"usermetadata": []},
    ],
)
def test_invalid_annotation_metadata(kwargs):
    with pytest.raises(ValueError):
        Annotation(0, **kwargs)
    with pytest.raises(ValueError):
        AnnotationFile(**kwargs)


def test_legacy_and_new_method_data_survive_a_label_edit(tmp_path):
    path = tmp_path / "call.annot.json"
    settings = {"method": {"thresholds": [0.1, 0.2]}}
    item = Annotation(
        0, 100, snap=settings, edges="snap", extensions={"other": settings}
    )
    document = AnnotationFile((item,), snap=settings)
    document.write(path)
    settings["method"].clear()
    item.snap["method"].clear()
    document.snap["method"].clear()
    edited = replace(item, label="A")
    write_annotations(path, [edited], snap=document.snap, extra=document.extra)
    saved = read_annotation_file(path)
    assert saved.annotations == (edited,)
    assert (
        saved.snap
        == edited.snap
        == edited.extensions["other"]
        == {"method": {"thresholds": [0.1, 0.2]}}
    )


def test_recursive_metadata_is_rejected():
    cycle = {}
    cycle["self"] = cycle
    with pytest.raises(ValueError, match="cyclic"):
        Annotation(0, usermetadata=cycle)
