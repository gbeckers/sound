"""Conformance cases for the version 1 sidecar specification."""

from pathlib import Path

import pytest

from sound import Segment, Sidecar, dump_sidecar, load_sidecar, open_sound

EXAMPLES = Path(__file__).parent / "sidecars"


@pytest.mark.parametrize(
    "path", sorted((EXAMPLES / "valid").glob("*.yaml")), ids=lambda p: p.name
)
def test_specification_example_round_trip(path, tmp_path):
    description = load_sidecar(path)
    output = tmp_path / path.name
    dump_sidecar(description, output)
    assert load_sidecar(output) == description


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("duplicate", "duplicate key 'samplerate'"),
        ("version", "unsupported sidecar version"),
        ("key", "unknown key"),
        ("scale", "scale.*must be a number"),
    ],
)
def test_invalid_example(name, message):
    with pytest.raises(ValueError, match=message):
        load_sidecar(EXAMPLES / "invalid" / f"{name}.sound.yaml")


def test_documented_gap(tmp_path):
    from conftest import ramp, wav_bytes

    for name in ("first.wav", "second.wav"):
        (tmp_path / name).write_bytes(wav_bytes(ramp(2000), 1000))
    path = tmp_path / "example.sound.yaml"
    path.write_bytes((EXAMPLES / "valid" / "segmented.sound.yaml").read_bytes())
    with open_sound(path) as recording:
        assert recording.nframes == 5000
        assert [(r.start, r.stop) for r in recording.coverage] == [
            (0, 2000),
            (3000, 5000),
        ]
        assert (recording.read_frames(2000, 1000) == 0).all()


@pytest.mark.parametrize("version", ["true", "1.0", '"1"', "1.1.2", "0", "-1", "2"])
def test_only_integer_one_is_supported(version, tmp_path):
    path = tmp_path / "version.yaml"
    path.write_text(f"sound: {version}\nsegments: [a.wav]", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported sidecar version"):
        load_sidecar(path)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('"sound": 2', "duplicate key"),
        ('usermetadata: {nested: [{x: 1, "x": 2}]}', "duplicate key"),
        ("channels: [{name: a, scale: 1, scale: 2}]", "duplicate key"),
        ("usermetadata: {1: abc}", "string key"),
        ("usermetadata: {flag: !!str true}", "explicit tags"),
        ("usermetadata: {item: !example foo}", "explicit tags"),
        ("usermetadata: &label {}", "anchors"),
        ("usermetadata: *label", "aliases"),
        ("usermetadata: {<<: {key: value}}", "merge keys"),
        ("---\nsound: 1", "single document"),
        ("metadata: []", "must be a mapping"),
        ("usermetadata: false", "must be a mapping"),
        ("metadata: null", "must be a mapping"),
        ("metadata: {microphones: mic}", "list of strings"),
        ("metadata: {microphones: [1]}", "list of strings"),
        ('channels: [""]', "needs a .*name"),
    ],
)
def test_invalid_entries(entry, message, tmp_path):
    path = tmp_path / "invalid.yaml"
    path.write_text(f"sound: 1\nsegments: [a.wav]\n{entry}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_sidecar(path)


def test_encoding_and_line_endings(tmp_path):
    path = tmp_path / "encoding.yaml"
    text = "sound: 1\r\nsegments: [été.wav]\r\nchannels: [{name: mic, unit: µPa}]\r\n"
    path.write_bytes(text.encode("utf-8-sig"))
    description = load_sidecar(path)
    assert description.segments[0].files == ("été.wav",)
    dump_sidecar(description, path)
    written = path.read_bytes()
    assert written.startswith(b"sound: 1\n")
    assert "µPa" in written.decode("utf-8")
    for encoding in ("utf-16", "latin-1"):
        path.write_bytes(text.encode(encoding))
        with pytest.raises(ValueError, match="UTF-8"):
            load_sidecar(path)


def test_writer_avoids_aliases_and_quotes_numeric_text(tmp_path):
    shared = ["1e3", "007", "true", ".nan", "14:12:10", "2025-05-03"]
    sc = Sidecar((Segment(("a.wav",)),), usermetadata={"1e2": shared, "other": shared})
    path = tmp_path / "example.yaml"
    dump_sidecar(sc, path)
    assert load_sidecar(path) == sc


def test_writer_rejects_non_string_keys_before_replacing_file(tmp_path):
    path = tmp_path / "example.yaml"
    original = (EXAMPLES / "valid" / "minimal.sound.yaml").read_bytes()
    path.write_bytes(original)
    sc = Sidecar((Segment(("a.wav",)),), usermetadata={"nested": {1: "site"}})
    with pytest.raises(ValueError, match="string key"):
        dump_sidecar(sc, path)
    assert path.read_bytes() == original
