"""Conformance cases shared with the version 1 annotation specification."""

import json
from pathlib import Path

import pytest
from conftest import ramp

from sound import annotation_table, open_sound, read_annotation_file

EXAMPLES = Path(__file__).parent / "annotations"


@pytest.mark.parametrize("name", ["minimal", "night.wav", "sequence.sound.yaml"])
def test_documented_round_trip(name, tmp_path):
    path = tmp_path / f"{name}.annot.json"
    path.write_bytes((EXAMPLES / "valid" / path.name).read_bytes())
    document = read_annotation_file(path)
    output = document.write(tmp_path / "copy.annot.json")
    assert read_annotation_file(output) == document
    assert not output.read_bytes().startswith(b"\xef\xbb\xbf")
    if name == "minimal":
        assert document.source is None
        assert document.annotations[0].is_point


def test_documented_song(make_wav):
    example = EXAMPLES / "valid" / "night.wav.annot.json"
    wav = make_wav("night.wav", ramp(96000, 2))
    path = wav.parent / example.name
    path.write_bytes(example.read_bytes())
    with open_sound(wav) as snd:
        doc = read_annotation_file(path, sound=snd)
        assert doc.compare_source(snd).status == "match"
        song, syllable = doc
        assert syllable.parent == song.id
        assert syllable.channel == 1
        assert syllable.usermetadata["individual"] == "bird_03"
        assert syllable.extensions["example"]["method"] == "manual"
        row = annotation_table(doc, snd)[1]
        assert row["start_s"] == 1
        assert row["duration_s"] == pytest.approx(0.1)
        assert (row["low_hz"], row["high_hz"]) == (3000, 6000)


def test_documented_sequence(make_wav, tmp_path):
    for name in ("standard.wav", "deviant.wav"):
        make_wav(name, ramp(12000))
    sidecar = tmp_path / "sequence.sound.yaml"
    example = EXAMPLES.parent / "sidecars" / "valid" / sidecar.name
    sidecar.write_bytes(example.read_bytes())
    path = tmp_path / "sequence.sound.yaml.annot.json"
    path.write_bytes((EXAMPLES / "valid" / path.name).read_bytes())
    doc = read_annotation_file(path)
    with open_sound(doc.source.path) as snd:
        assert doc.compare_source(snd).status == "match"
        standard, onset = annotation_table(doc, snd)
        assert standard["start_s"] == 1.5
        assert standard["stop_s"] == 1.75
        assert onset["start_s"] == 2.5
        assert onset["duration_s"] is None


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("duplicate", "duplicate key 'stop_frame'"),
        ("cycle", "parent cycle"),
        ("overlap", "overlaps the preceding segment"),
    ],
)
def test_documented_errors(name, message):
    with pytest.raises(ValueError, match=message):
        read_annotation_file(EXAMPLES / "invalid" / f"{name}.annot.json")


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('"version": 1', "duplicate key"),
        (r'"extensions": {"tool": {"x": 1, "\u0078": 2}}', "duplicate key"),
        ('"snap": {"level": NaN}', "finite number"),
        ('"other": [Infinity]', "finite number"),
        ('"other": -Infinity', "finite number"),
        ('"other": 1e500', "finite number"),
        (
            '"annotations": [{"id":"a\\rb","start_frame":0,"stop_frame":null}]',
            "line breaks",
        ),
    ],
)
def test_invalid_json_values(tmp_path, entry, message):
    path = tmp_path / "bad.annot.json"
    path.write_text('{"format":"sound-annotations","version":1,' + entry + "}")
    with pytest.raises(ValueError, match=message) as error:
        read_annotation_file(path)
    assert path.name in str(error.value)


@pytest.mark.parametrize("version", ['"1"', '"1.1.2"', "1.0", "true", "0", "-1", "2"])
def test_only_integer_one_is_supported(tmp_path, version):
    path = tmp_path / "version.annot.json"
    path.write_text('{"format":"sound-annotations","version":' + version + "}")
    with pytest.raises(ValueError, match="version"):
        read_annotation_file(path)


def test_encoding_and_custom_fields(tmp_path):
    path = tmp_path / "night.annot.json"
    data = {
        "format": "sound-annotations",
        "version": 1,
        "usermetadata": {"project": "café"},
        "annotations": [
            {
                "id": "a",
                "start_frame": 2**53 + 1,
                "stop_frame": None,
                "extensions": {"custom": {"value": True}},
            }
        ],
    }
    text = json.dumps(data, ensure_ascii=False, indent=2).replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8-sig"))
    doc = read_annotation_file(path)
    doc.replace("a", label="été").write(path)
    data["annotations"][0]["label"] = "été"
    assert json.loads(path.read_text(encoding="utf-8")) == data
    path.write_bytes(text.encode("latin-1"))
    with pytest.raises(ValueError, match="utf-8"):
        read_annotation_file(path)


@pytest.mark.parametrize(
    "key", ["extra", "snap", "edges", "floor_db", "floor_from", "rough", "lable"]
)
@pytest.mark.parametrize("on_document", [True, False])
def test_unknown_fields_are_rejected(tmp_path, key, on_document):
    path = tmp_path / "invalid.annot.json"
    item = {"id": "a", "start_frame": 0, "stop_frame": 1}
    data = {"format": "sound-annotations", "version": 1, "annotations": [item]}
    target = data if on_document else item
    target[key] = None
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=f"unknown key '{key}'") as error:
        read_annotation_file(path)
    if not on_document:
        assert "annotation 1" in str(error.value)


@pytest.mark.parametrize("field", ["usermetadata", "extensions"])
def test_keys_that_would_collide_in_json_are_rejected(field):
    from sound import Annotation, AnnotationFile

    metadata = {field: {"nested": {1: "first", "1": "second"}}}
    with pytest.raises(ValueError, match="string keys"):
        AnnotationFile(**metadata)
    with pytest.raises(ValueError, match="string keys"):
        Annotation(0, **metadata)


@pytest.mark.parametrize(
    "fields", [{}, {"id": ""}, {"id": None}, {"id": "  "}, {"id": False}]
)
def test_id_is_mandatory_on_disk(tmp_path, fields):
    path = tmp_path / "missing.annot.json"
    item = {"start_frame": 0, "stop_frame": None, **fields}
    path.write_text(
        json.dumps({"format": "sound-annotations", "version": 1, "annotations": [item]})
    )
    with pytest.raises(ValueError, match=r"annotation 1: .*id"):
        read_annotation_file(path)
