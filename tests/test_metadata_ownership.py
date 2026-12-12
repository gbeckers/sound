"""Descriptions own their data; access and serialization expose snapshots."""

from copy import deepcopy
from dataclasses import replace
from types import MappingProxyType

import numpy as np
import pytest

from sound import (
    AudioFile,
    ChannelStackSound,
    Segment,
    SegmentedSound,
    Sidecar,
    Sound,
    dump_sidecar,
    load_sidecar,
    open_sound,
    sound_from_sidecar,
)
from sound.audiofile._metadata import AudioMetadata


class MemorySound(Sound):
    def __init__(self, metadata):
        super().__init__(
            samplerate=48000, nframes=4, nchannels=1, dtype="float32", metadata=metadata
        )

    def _read(self, start, stop, channels):
        return np.zeros((stop - start, 1 if channels is None else len(channels)), "f4")


def description():
    return {
        "location": {"latitude": 52.0, "description": "pond"},
        "usermetadata": {"trials": [{"labels": ["bird"]}], "pair": (1, [2])},
    }


def change(metadata):
    metadata["location"]["latitude"] = -1
    metadata["usermetadata"]["trials"][0]["labels"].append("frog")
    metadata["usermetadata"]["pair"][1].append(3)


def test_sound_copies_input_and_returns_independent_snapshots():
    given = description()
    snd = MemorySound(given)
    change(given)
    assert snd.metadata == description()
    snapshot = snd.metadata
    with pytest.raises(TypeError):
        snapshot["notes"] = "changed"
    change(snapshot)
    assert snapshot["location"]["latitude"] == -1
    assert snd.metadata == description()
    assert isinstance(snapshot["usermetadata"]["pair"], tuple)
    assert isinstance(snapshot["usermetadata"]["trials"], list)


def test_description_replacement_copies_and_old_snapshots_remain_independent():
    snd = MemorySound(description())
    before = snd.metadata
    replacement = description()
    replacement["location"]["latitude"] = 51.0
    snd._set_description(metadata=replacement)
    change(replacement)
    change(before)
    assert snd.metadata["location"]["latitude"] == 51.0


@pytest.mark.parametrize("composite", [ChannelStackSound, SegmentedSound])
def test_composites_inherit_independent_descriptions(composite):
    first = MemorySound(description())
    second = MemorySound({"notes": "second"})
    combined = composite([first, second])
    first._set_description(metadata={"notes": "replacement"})
    change(combined.metadata)
    assert combined.metadata == description()
    assert first.metadata == {"notes": "replacement"}
    assert second.metadata == {"notes": "second"}
    override = description()
    explicit = composite([first, second], metadata=override)
    change(override)
    assert explicit.metadata == description()


def test_numpy_values_are_copied_on_input_and_access():
    array = np.arange(3)
    snd = MemorySound({"usermetadata": {"values": array}})
    array[0] = 100
    snapshot = snd.metadata
    snapshot["usermetadata"]["values"][1] = 200
    np.testing.assert_array_equal(snd.metadata["usermetadata"]["values"], [0, 1, 2])


def test_shared_values_and_cycles_follow_deepcopy_semantics():
    values = []
    values.append(values)
    snd = MemorySound({"usermetadata": {"a": values, "b": values}})
    snapshot = snd.metadata["usermetadata"]
    assert snapshot["a"] is snapshot["b"]
    assert snapshot["a"][0] is snapshot["a"]
    snapshot["a"].append("local")
    assert len(snd.metadata["usermetadata"]["a"]) == 1


def test_readonly_outer_mapping_can_be_supplied_again():
    snd = MemorySound(MappingProxyType(description()))
    other = MemorySound(snd.metadata)
    change(other.metadata)
    assert snd.metadata == other.metadata == description()


class CustomValue:
    def __init__(self):
        self.values = [1]


def test_custom_objects_use_their_copy_protocol():
    value = CustomValue()
    snd = MemorySound({"usermetadata": {"custom": value}})
    value.values.append(2)
    snd.metadata["usermetadata"]["custom"].values.append(3)
    assert snd.metadata["usermetadata"]["custom"].values == [1]


class Uncopyable:
    def __deepcopy__(self, memo):
        raise RuntimeError("cannot copy this value")


@pytest.mark.parametrize("target", ["sound", "sidecar"])
def test_copy_errors_are_clear_and_keep_the_original_cause(target):
    with pytest.raises(TypeError, match=r"metadata.*deep copying") as caught:
        if target == "sound":
            MemorySound({"usermetadata": {"bad": Uncopyable()}})
        else:
            Sidecar((Segment(("a.wav",)),), usermetadata={"bad": Uncopyable()})
    assert isinstance(caught.value.__cause__, RuntimeError)


class CopySwitch:
    fail = False

    def __deepcopy__(self, memo):
        if self.fail:
            raise RuntimeError("copying now fails")
        return CopySwitch()


@pytest.mark.parametrize("target", ["sound", "sidecar"])
def test_snapshot_copy_errors_do_not_expose_owned_values(target):
    if target == "sound":
        owner = MemorySound({"custom": CopySwitch()})
    else:
        owner = Sidecar((Segment(("a.wav",)),), usermetadata={"custom": CopySwitch()})
    CopySwitch.fail = True
    try:
        with pytest.raises(TypeError, match="deep copying"):
            if target == "sound":
                _ = owner.metadata
            else:
                _ = owner.usermetadata
    finally:
        CopySwitch.fail = False


def test_failed_replacement_preserves_owned_metadata():
    snd = MemorySound(description())
    with pytest.raises(TypeError, match="deep copying"):
        snd._set_description(metadata={"bad": Uncopyable()})
    assert snd.metadata == description()


@pytest.mark.parametrize("from_dict", [False, True])
def test_sidecar_owns_metadata_and_exports_independent_data(from_dict):
    given = description()
    data = {
        "sound": 1,
        "segments": ["a.wav"],
        "metadata": {"location": given["location"]},
        "usermetadata": given["usermetadata"],
    }
    sc = (
        Sidecar.from_dict(data)
        if from_dict
        else Sidecar(
            (Segment(("a.wav",)),),
            metadata=data["metadata"],
            usermetadata=data["usermetadata"],
        )
    )
    change(given)
    snapshot = {"location": sc.metadata["location"], "usermetadata": sc.usermetadata}
    change(snapshot)
    assert snapshot["usermetadata"]["trials"][0]["labels"] == ["bird", "frog"]
    assert sc.metadata == {"location": description()["location"]}
    assert sc.usermetadata == description()["usermetadata"]
    with pytest.raises(TypeError):
        sc.metadata["notes"] = "changed"
    with pytest.raises(TypeError):
        sc.usermetadata["trial"] = 10
    exported = sc.to_dict()
    change(
        {
            "location": exported["metadata"]["location"],
            "usermetadata": exported["usermetadata"],
        }
    )
    exported["metadata"]["notes"] = "local"
    assert sc.metadata == {"location": description()["location"]}
    assert sc.usermetadata == description()["usermetadata"]
    assert replace(sc) == sc
    assert deepcopy(sc) == sc


def test_embedded_metadata_copies_and_protects_scalar_mappings():
    location = {"latitude": 52.0}
    sources = {"location": "iXML"}
    md = AudioMetadata(location=location, sources=sources)
    location["latitude"] = -1
    sources.clear()
    assert md.location == {"latitude": 52.0}
    assert md.sources == {"location": "iXML"}
    with pytest.raises(TypeError):
        md.location["latitude"] = -1
    with pytest.raises(TypeError):
        md.sources["location"] = "changed"
    assert replace(md) == md


def test_loaded_sidecar_and_opened_sound_remain_independent(make_wav, tmp_path):
    path = make_wav("a.wav", np.zeros((4, 1), "i2"))
    sc = Sidecar(
        (Segment((path.name,)),),
        metadata={"location": {"latitude": 52.0}},
        usermetadata={"trials": [{"labels": ["bird"]}]},
    )
    sidecar_path = tmp_path / "a.sound.yaml"
    dump_sidecar(sc, sidecar_path)
    loaded = load_sidecar(sidecar_path)
    loaded.usermetadata["trials"][0]["labels"].append("local")
    with sound_from_sidecar(loaded, tmp_path) as snd:
        snapshot = snd.metadata
        snapshot["location"]["latitude"] = -1
        snapshot["usermetadata"]["trials"][0]["labels"].append("local")
        assert snd.metadata["location"]["latitude"] == 52.0
        assert snd.metadata["usermetadata"] == {"trials": [{"labels": ["bird"]}]}
    assert load_sidecar(sidecar_path) == loaded == sc


def test_audiofile_override_and_save_reopen_preserve_owned_metadata(make_wav, tmp_path):
    path = make_wav("original.wav", np.zeros((4, 1), "i2"))
    given = description()
    # Lists are YAML data; tuple preservation is tested in memory above.
    given["usermetadata"].pop("pair")
    expected = deepcopy(given)
    with AudioFile(path, metadata=given) as snd:
        given["location"]["latitude"] = -1
        given["usermetadata"]["trials"].clear()
        snd.metadata["usermetadata"]["trials"].clear()
        output = snd.write(tmp_path / "export.wav")
        assert snd.metadata == expected
    with open_sound(output.source_path) as reopened:
        assert reopened.metadata["location"] == expected["location"]
        assert reopened.metadata["usermetadata"] == expected["usermetadata"]
        assert reopened.embedded_metadata is reopened.embedded_metadata
        with pytest.raises(TypeError):
            reopened.embedded_metadata.sources["location"] = "changed"
