"""Frame and channel identity across source edits, moves and offline reads."""

import json
import struct

import pytest
from conftest import chunk, ramp, wav_bytes

from sound import (
    Annotation,
    AnnotationFile,
    AudioFile,
    SegmentedSound,
    annotation_table,
    annotations_path,
    open_sound,
    raven_selections_path,
    read_annotation_file,
    write_annotations,
    write_raven_selections,
)


def test_matching_audio_and_corrected_sidecar_preserve_original_source(make_wav):
    wav = make_wav("night.wav", ramp(100), 1000)
    yaml = wav.with_suffix(".sound.yaml")
    yaml.write_text(
        "sound: 1\nsegments: [night.wav]\nsamplerate: 999\nchannels: [left]\n"
    )
    path = annotations_path(wav)
    assert path != annotations_path(yaml)
    assert raven_selections_path(wav) == raven_selections_path(yaml)
    with open_sound(wav) as snd:
        doc = AnnotationFile.from_sound(snd, [Annotation(50, 100, id="a")])
        assert doc.compare_source(snd).status == "match"
        doc.write(path)
    with open_sound(yaml) as snd:
        loaded = read_annotation_file(path, sound=snd)
        assert loaded.compare_source(snd).status == "compatible"
        assert annotation_table(path, snd)[0]["start_s"] == 50 / 999
        loaded.replace("a", label="call").write(path)
        assert read_annotation_file(path).source.path == wav
        rebound = loaded.bind(snd)
        assert rebound.source.path == yaml
        assert rebound.annotations == doc.annotations
        assert rebound.compare_source(snd).status == "match"
        assert rebound.source.segments[0].files[0].path == wav


def test_repeated_stimuli_no_sample_io_and_reordering(tmp_path, make_wav, monkeypatch):
    make_wav("a.wav", ramp(10))
    make_wav("b.wav", ramp(10))
    yaml = tmp_path / "stimuli.sound.yaml"
    yaml.write_text(
        "sound: 1\nkind: sequence\nsegments: [a.wav, b.wav, a.wav]\nnframes: 40\n"
    )
    path = annotations_path(yaml)

    def unexpected_read(*args):
        pytest.fail("layout comparison read audio")

    monkeypatch.setattr(AudioFile, "_read", unexpected_read)
    with open_sound(yaml) as snd:
        doc = AnnotationFile.from_sound(snd, [Annotation(20, 30)])
        doc.write(path)
    raw = json.loads(path.read_text())
    assert raw["source"] == yaml.name
    assert raw["layout"] == {
        "kind": "sequence",
        "nframes": 40,
        "files": [
            {"path": name, "nframes": 10, "nchannels": 1} for name in ("a.wav", "b.wav")
        ],
        "segments": [
            {"offset": offset, "files": [i]} for offset, i in [(0, 0), (10, 1), (20, 0)]
        ],
    }
    assert read_annotation_file(path) == doc
    yaml.write_text(
        "sound: 1\nkind: sequence\nsegments: [a.wav, a.wav, b.wav]\nnframes: 40\n"
    )
    with open_sound(yaml) as snd:
        result = doc.compare_source(snd)
        assert result.status == "changed"
        assert "segment 2" in result.detail
        with pytest.raises(ValueError, match="segment 2"):
            read_annotation_file(path, sound=snd)
        target = tmp_path / "raven.txt"
        for source in [doc, path]:
            with pytest.raises(ValueError, match="segment 2"):
                annotation_table(source, snd)
            with pytest.raises(ValueError, match="segment 2"):
                write_raven_selections(target, source, snd)
        assert not target.exists()
        assert doc.bind(snd).compare_source(snd).status == "match"


def test_resolved_timestamp_offsets_and_gap_annotations(tmp_path, make_wav):
    make_wav("a.wav", ramp(10), 1000)
    yaml = tmp_path / "timed.sound.yaml"
    text = """sound: 1
segments:
  - files: a.wav
    start: "2025-01-01T00:00:00Z"
  - files: a.wav
    start: "2025-01-01T00:00:01Z"
"""
    yaml.write_text(text)
    with open_sound(yaml) as snd:
        doc = AnnotationFile.from_sound(snd, [Annotation(5, 1005), Annotation(50)])
    yaml.write_text(text + "samplerate: 999\n")
    with open_sound(yaml) as snd:
        with pytest.raises(
            ValueError, match="segment 2 offset changed from 1000 to 999"
        ):
            doc.validate(snd)


def test_channel_order_kind_and_trailing_frames(tmp_path, make_wav):
    make_wav("left.wav", ramp(10))
    make_wav("right.wav", ramp(10))
    yaml = tmp_path / "stack.sound.yaml"
    text = "sound: 1\nsegments: [[left.wav, right.wav]]\n"
    yaml.write_text(text)
    with open_sound(yaml) as snd:
        doc = AnnotationFile.from_sound(snd, [Annotation(0, 10, channel=1)])
    other = tmp_path / "other.sound.yaml"
    for change, detail in [
        (text.replace("left.wav, right.wav", "right.wav, left.wav"), "file 1"),
        (text + "nframes: 11\n", "total frames"),
        (text + "kind: sequence\n", "kind"),
    ]:
        other.write_text(change)
        with open_sound(other) as snd:
            result = doc.compare_source(snd)
            assert result.status == "different"
            assert detail in result.detail


def test_relative_paths_survive_chdir_offline_edit_and_tree_move(
    tmp_path, make_wav, monkeypatch
):
    tree = tmp_path / "archive"
    (tree / "audio").mkdir(parents=True)
    (tree / "notes").mkdir()
    wav = make_wav("archive/audio/a.wav", ramp(10))
    yaml = tree / "audio" / "a.sound.yaml"
    yaml.write_text("sound: 1\nsegments: [a.wav]\n")
    monkeypatch.chdir(tree / "audio")
    with open_sound(yaml.name) as snd:
        monkeypatch.chdir(tmp_path)
        doc = AnnotationFile.from_sound(snd, [Annotation(3, id="x")])
    path = doc.write(tree / "notes" / "test.annot.json")
    raw = json.loads(path.read_text())
    assert raw["source"] == "../audio/a.sound.yaml"
    assert raw["layout"]["files"][0]["path"] == "../audio/a.wav"
    audio = tree / "audio"
    missing = audio.rename(tmp_path / "detached")
    offline = read_annotation_file(path)
    copy = offline.replace("x", label="peak").write(tree.parent / "copy.annot.json")
    assert read_annotation_file(copy).source == doc.source
    missing.rename(audio)
    moved = tree.rename(tmp_path / "moved")
    with open_sound(moved / "audio" / yaml.name) as snd:
        loaded = read_annotation_file(moved / "notes" / path.name, sound=snd)
        assert loaded.compare_source(snd).status == "match"
        assert loaded.source.segments[0].files[0].path == moved / "audio" / wav.name


def test_unbound_and_coordinate_checks(make_wav, tmp_path):
    wav = make_wav("a.wav", ramp(10))
    path = tmp_path / "a.annot.json"
    old = AnnotationFile((Annotation(10, id="end"),), usermetadata={"study": "birds"})
    old.write(path)
    with open_sound(wav) as snd:
        unbound = read_annotation_file(path, sound=snd)
        assert unbound.compare_source(snd).status == "unbound"
        bound = unbound.bind(snd)
        assert bound.usermetadata == old.usermetadata
        assert bound.source is not None and unbound.source is None
        for item, field in [
            (Annotation(11), "frame"),
            (Annotation(0, 11), "frame"),
            (Annotation(3, channel=1), "channel"),
        ]:
            with pytest.raises(ValueError, match=field):
                AnnotationFile.from_sound(snd, [item])
            with pytest.raises(ValueError, match=field):
                AnnotationFile((item,)).validate(snd)
        with pytest.raises(ValueError, match="frame"):
            bound.replace("end", start=11)
        with pytest.raises(ValueError, match="source path"):
            old.bind(SegmentedSound([snd]))
    assert read_annotation_file(path).source is None


def test_nondefault_wave_chunk_requires_a_different_source(tmp_path):
    path = tmp_path / "chunks.wav"
    raw = wav_bytes(ramp(2))
    extra = chunk(b"data", struct.pack("<hh", 3, 4))
    path.write_bytes(
        raw[:4] + struct.pack("<I", len(raw) + len(extra) - 8) + raw[8:] + extra
    )
    with AudioFile(path, datachunkindex=-1) as snd:
        with pytest.raises(ValueError, match="data chunk"):
            AnnotationFile.from_sound(snd)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("layout", {}),
        ("source", "/a.wav"),
        ("source", "C:/a.wav"),
        ("layout.kind", "other"),
        ("layout.nframes", 1),
        ("layout.files.0.nchannels", False),
        ("layout.segments.0.offset", -1),
        ("layout.segments.0.files", [1]),
        ("layout.segments.0.files", [True]),
        ("layout.files.0.path", "a\\b.wav"),
        ("layout.files.0.nframes", 1.5),
        ("layout.files.0.extra", 1),
    ],
)
def test_bad_layouts_are_rejected(make_wav, key, value):
    wav = make_wav("a.wav", ramp(10))
    path = annotations_path(wav)
    with open_sound(wav) as snd:
        AnnotationFile.from_sound(snd).write(path)
    data = json.loads(path.read_text())
    obj = data
    *fields, last = key.split(".")
    for name in fields:
        obj = obj[int(name) if name.isdigit() else name]
    obj[last] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=r"a\.wav\.annot\.json"):
        read_annotation_file(path)


@pytest.mark.parametrize("key", ["source", "layout"])
def test_association_keys_are_a_reserved_pair(tmp_path, key):
    path = tmp_path / "legacy.annot.json"
    data = {"format": "sound-annotations", "version": 1, key: "previous value"}
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="supplied together"):
        read_annotation_file(path)
    with pytest.raises(ValueError, match="reserved"):
        AnnotationFile(extra={key: "previous value"})
    with pytest.raises(ValueError, match="reserved"):
        write_annotations(path, [], extra={key: "previous value"})
    assert json.loads(path.read_text()) == data


def test_bad_stacked_and_segmented_layouts(tmp_path, make_wav):
    make_wav("a.wav", ramp(10))
    make_wav("b.wav", ramp(10))
    yaml = tmp_path / "paired.sound.yaml"
    yaml.write_text("sound: 1\nsegments: [[a.wav, b.wav], [a.wav, b.wav]]\n")
    with open_sound(yaml) as snd:
        path = AnnotationFile.from_sound(snd).write(annotations_path(yaml))
    data = json.loads(path.read_text())
    layout = data["layout"]
    layout["files"][1]["nframes"] = 9
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="different lengths"):
        read_annotation_file(path)
    layout["files"][1]["nframes"] = 10
    layout["segments"][1]["files"] = [0]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="channel count"):
        read_annotation_file(path)
    layout["segments"][1]["files"] = [0, 1]
    layout["segments"][1]["offset"] = 9
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="overlaps"):
        read_annotation_file(path)
