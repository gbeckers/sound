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


def _file(*annotations, **top):
    return json.dumps(
        {
            "format": "sound-annotations",
            "version": 1,
            **top,
            "annotations": [{"id": str(i), **row} for i, row in enumerate(annotations)],
        }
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
    assert song["extensions"] == {}
    assert (
        not {"snap", "edges", "floor_from", "floor_db", "rough_start_s", "rough_stop_s"}
        & song.keys()
    )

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
        Annotation(
            0, 48000, extensions={"raven": {"columns": {"species": "Parus major"}}}
        ),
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
        write_raven_selections(target, annotations, sound, overwrite=True, **how)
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

    assert annotations_path(tmp_path / "night.wav", "joan") == (
        tmp_path / "night.wav.joan.annot.json"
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
    song = Annotation(
        0, 100, id="s1", level="song", annotator="hb", usermetadata={"x": "1"}
    )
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
        "usermetadata": {"x": "1"},
    }
    assert second["flags"] == ["overlapped", "shifted"]
    assert read_annotations(path) == [song, syllable]


@pytest.mark.parametrize(
    "kwargs, said",
    [
        ({"flags": {"two words"}}, "one word"),
        ({"level": " song"}, "level"),
        ({"id": "a", "parent": "a"}, "itself"),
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


def test_raven_tables_are_read_back_as_they_were_written(make_wav):
    from sound import (
        raven_selections_path,
        read_raven_selections,
        write_raven_selections,
    )

    wav = make_wav("rec.wav", ramp(48000, 2))
    annotations = [
        Annotation(
            12000,
            24000,
            0.0625,
            0.125,
            1,
            "song",
            "male",
            extensions={"raven": {"columns": {"species": "P"}}},
        ),
        Annotation(
            0, 48000, channel=0, extensions={"raven": {"columns": {"species": ""}}}
        ),
    ]
    with open_sound(wav) as sound:
        target = write_raven_selections(raven_selections_path(wav), annotations, sound)
        back = read_raven_selections(target, sound)
    # Raven has no source ID column. Each imported selection gets a new ID.
    for original, imported in zip(annotations, back, strict=True):
        assert original.id != imported.id
        assert replace(imported, id=original.id) == original
    assert back[0].extensions["raven"]["columns"] == {"species": "P"}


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
    assert two.extensions["raven"]["columns"] == {"group_id": "2"}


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
    assert (
        song.extensions["raven"]["columns"]["Scientific name"]
        == "Peucedramus taeniatus"
    )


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
    from sound import write_raven_selections

    song = Annotation(0, 1000, level="song")
    onset = Annotation(0, label="onset", parent=song.id)
    end = Annotation(1000)
    assert onset.is_point and not song.is_point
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


def test_generated_ids_survive_editing_and_reordering(tmp_path):
    path = tmp_path / "rec.annot.json"
    doc = AnnotationFile(
        (Annotation(1, 2), Annotation(1, 2), Annotation(1, 2, id="existing"))
    )
    doc.write(path)
    original = path.read_bytes()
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
    a = Annotation(10, 20, usermetadata=data, extensions=methods)
    doc = AnnotationFile((a,), usermetadata=data, extensions=methods)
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


def test_recursive_metadata_is_rejected():
    cycle = {}
    cycle["self"] = cycle
    with pytest.raises(ValueError, match="cyclic"):
        Annotation(0, usermetadata=cycle)


def test_raven_columns_survive_native_edits_without_overwriting_identity(
    tmp_path, make_wav
):
    from sound import read_raven_selections, write_raven_selections

    table = tmp_path / "input.txt"
    table.write_text(
        "Begin Time (s)\tEnd Time (s)\tid\tScientific name\tcomment\n"
        "0\t0.5\t007\tParus major\ta  b\n",
        encoding="utf-8",
    )
    with open_sound(make_wav("a.wav", ramp(1000), 1000)) as snd:
        (item,) = read_raven_selections(table, snd)
        assert item.id != "007"
        columns = {"id": "007", "Scientific name": "Parus major", "comment": "a  b"}
        assert item.extensions == {"raven": {"columns": columns}}
        doc = AnnotationFile.from_sound(snd, [item])
        path = doc.write(tmp_path / "events.annot.json")
        edited = read_annotation_file(path).replace(item.id, label="song")
        edited.write(path)
        out = write_raven_selections(tmp_path / "output.txt", path, snd)
        (back,) = read_raven_selections(out, snd)
        assert back.extensions == item.extensions
        assert back.label == "song"
        assert read_annotations(path)[0].id == item.id


@pytest.mark.parametrize(
    "columns", [[], {"Label": "A"}, {"x\ty": "a"}, {"x": 1}, {"x": "a\nb"}]
)
def test_bad_raven_columns_fail_only_at_export(columns, tmp_path, make_wav):
    from sound import write_raven_selections

    item = Annotation(0, 1, extensions={"raven": {"columns": columns}})
    path = write_annotations(tmp_path / "notes.annot.json", [item])
    assert read_annotations(path) == [item]
    out = tmp_path / "output.txt"
    with (
        open_sound(make_wav("a.wav", ramp(10))) as snd,
        pytest.raises(ValueError, match=r"(?i)raven"),
    ):
        write_raven_selections(out, path, snd)
    assert not out.exists()


def test_duplicate_raven_headers_are_ambiguous(make_wav, tmp_path):
    from sound import read_raven_selections

    path = tmp_path / "input.txt"
    path.write_text("Begin Time (s)\tEnd Time (s)\tid\tid\n0\t0.1\t1\t2\n")
    with (
        open_sound(make_wav("a.wav", ramp(10))) as snd,
        pytest.raises(ValueError, match="unique"),
    ):
        read_raven_selections(path, snd)
