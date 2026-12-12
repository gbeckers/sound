"""Writing a stretch of a Sound to a new WAVE file."""

import datetime as dt
import struct
from dataclasses import FrozenInstanceError

import numpy as np
import pytest
import soundfile
from conftest import bext_chunk, ramp

from sound import (
    AudioFile,
    Channel,
    SegmentedSound,
    WriteResult,
    load_sidecar,
    open_sound,
)
from sound._wavewriter import write_wave


def data_bytes(path):
    """The body of the data chunk of a WAVE file."""
    with AudioFile(path) as sound:
        chunk = sound.riff.chunkindex["data"][0]
        return path.read_bytes()[chunk.bodyoffset : chunk.bodyoffset + chunk.bodysize]


def test_a_stretch_is_copied_and_says_where_it_is_from(make_wav, tmp_path):
    source = make_wav(
        "rec.wav", ramp(1000, 2), extra=bext_chunk("2025-05-03", "04:12:10")
    )
    with open_sound(source) as sound:
        out = sound.write(tmp_path / "part.wav", 100, 400)
    assert isinstance(out, WriteResult)
    assert out.source_path == out.audio_path == tmp_path / "part.wav"
    assert out.sidecar_path is None
    with pytest.raises(FrozenInstanceError):
        out.audio_path = source
    assert data_bytes(out.audio_path) == ramp(300, 2, first=100).tobytes()
    assert not (tmp_path / "part.sound.yaml").exists()  # nothing is lost
    assert sorted(
        p.name for p in tmp_path.iterdir() if not p.name.endswith(".lock")
    ) == ["part.wav", "rec.wav"]
    with (
        open_sound(out.source_path) as copy,
        open_sound(source, dtype="native") as sound,
    ):
        assert copy.encoding == "WAVE/PCM_16"
        assert (copy.nframes, copy.nchannels, copy.samplerate) == (300, 2, 48000)
        # To the sample: 100 frames after ten past four.
        assert copy.start_datetime == sound.datetime_at(100)
        assert copy.sources["start_datetime"] == "bext/timereference"
        embedded = copy.embedded_metadata
        assert embedded.software.startswith("sound ")
        assert embedded.coding_history.startswith("A=PCM,F=48000,W=16,M=stereo,T=sound")
        assert embedded.coding_history.endswith("frames 100-400 of rec.wav")
    # The source is as it was.
    assert data_bytes(source) == ramp(1000, 2).tobytes()


@pytest.mark.parametrize(
    ("bits", "floating", "dtype", "encoding"),
    [
        (8, False, "float32", "WAVE/PCM_U8"),
        (16, False, "float32", "WAVE/PCM_16"),
        (16, False, "native", "WAVE/PCM_16"),
        (24, False, "float32", "WAVE/PCM_24"),
        (24, False, "native", "WAVE/PCM_24"),
        (24, False, "auto", "WAVE/PCM_24"),
        (32, False, "float64", "WAVE/PCM_32"),
        (32, False, "native", "WAVE/PCM_32"),
        (32, True, "float32", "WAVE/FLOAT"),
        (64, True, "float64", "WAVE/DOUBLE"),
        (64, True, "native", "WAVE/DOUBLE"),
    ],
)
def test_samples_are_written_as_they_were_stored(
    make_wav, tmp_path, bits, floating, dtype, encoding
):
    rng = np.random.default_rng(bits)
    if floating:
        samples = rng.normal(0, 2, (500, 2))  # also beyond the full scale
    elif bits == 8:
        samples = rng.integers(0, 256, (500, 2))
    else:
        samples = rng.integers(-(2 ** (bits - 1)), 2 ** (bits - 1), (500, 2))
    source = make_wav("rec.wav", samples, bits=bits, floating=floating)
    with AudioFile(source, dtype=dtype) as sound:
        out = sound.write(tmp_path / "copy.wav")
    with AudioFile(out.audio_path) as copy:
        assert copy.encoding == encoding
    assert data_bytes(out.audio_path) == data_bytes(source)


def test_what_a_dtype_cannot_hold_is_written_as_it_is_given(make_wav, tmp_path):
    samples = np.array([[2**31 - 1], [-(2**31)], [12345678], [1]])
    source = make_wav("rec.wav", samples, bits=32)
    with AudioFile(source, dtype="float32") as sound:  # explicit precision reduction
        out = sound.write(tmp_path / "copy.wav")
        given = sound.read_frames()
    with AudioFile(out.audio_path) as copy:
        assert copy.encoding == "WAVE/FLOAT"
        assert (copy.read_frames() == given).all()
    # Quantization to a narrower encoding is now explicitly requested at write.
    source = make_wav("deep.wav", np.array([[0x123456], [-0x123456]]), bits=24)
    with AudioFile(source) as sound:
        out = sound.write(tmp_path / "shallow.wav", encoding="PCM_16")
    with AudioFile(out.audio_path, dtype="native") as copy:
        assert copy.encoding == "WAVE/PCM_16"
        assert copy.read_frames().ravel().tolist() == [0x1234, -0x1234]


def test_channels_can_be_chosen(make_wav, tmp_path):
    source = make_wav("rec.wav", ramp(100, 3))
    with AudioFile(source) as sound:
        out = sound.write(tmp_path / "two.wav", channels=[2, 0])
        one = sound.write(tmp_path / "one.wav", 10, 20, channels=1)
    assert data_bytes(out.audio_path) == ramp(100, 3)[:, [2, 0]].tobytes()
    assert data_bytes(one.audio_path) == ramp(100, 3)[10:20, 1].tobytes()
    # Channels without names of their own need no sidecar to stay so.
    assert not list(tmp_path.glob("*.yaml"))
    with AudioFile(one.audio_path) as copy:
        assert copy.channel_names == ("ch0",)
    # Names are written into the file itself.
    with AudioFile(source, channels=["left", "mid", "right"]) as sound:
        sound.write(tmp_path / "named.wav", channels=[2, 0])
    assert not list(tmp_path.glob("*.yaml"))
    with open_sound(tmp_path / "named.wav") as copy:
        assert copy.channel_names == ("right", "left")
        assert copy.sources["channels"] == "iXML/TRACK_LIST"


def test_more_than_two_channels_and_other_readers(make_wav, tmp_path):
    for bits, floating, subtype in (
        (16, False, "PCM_16"),
        (24, False, "PCM_24"),
        (32, True, "FLOAT"),
    ):
        samples = ramp(50, 4).astype(float) / 32768 if floating else ramp(50, 4)
        source = make_wav(f"rec{bits}.wav", samples, bits=bits, floating=floating)
        with AudioFile(source) as sound:
            four = sound.write(tmp_path / f"four{bits}.wav")
            two = sound.write(tmp_path / f"two{bits}.wav", channels=[0, 1])
            given = sound.read_frames()
        for out, columns in ((four, slice(None)), (two, slice(0, 2))):
            with soundfile.SoundFile(out.audio_path) as f:
                assert (f.subtype, f.channels, f.samplerate) == (
                    subtype,
                    4 if out is four else 2,
                    48000,
                )
                assert len(f) == 50
                assert (f.read(dtype="float32") == given[:, columns]).all()


def test_a_recording_of_several_files_becomes_one(make_wav, tmp_path):
    a = AudioFile(make_wav("a.wav", ramp(100)), dtype="native")
    b = AudioFile(make_wav("b.wav", ramp(100, first=100)), dtype="native")
    with SegmentedSound([a, b]) as sound:
        out = sound.write(tmp_path / "ab.wav", 50, 150)
    assert data_bytes(out.audio_path) == ramp(100, first=50).tobytes()
    with AudioFile(out.audio_path) as copy:
        assert copy.embedded_metadata.coding_history.endswith(
            "frames 50-150 of a.wav ... b.wav (2 files)"
        )


def test_gaps_are_filled_only_if_asked(make_wav, tmp_path):
    a = AudioFile(make_wav("a.wav", np.full(100, 7)), dtype="native")
    b = AudioFile(make_wav("b.wav", np.full(100, 9)), dtype="native")
    with SegmentedSound([a, b], [0, 150]) as sound:
        with pytest.raises(ValueError, match=r"unrecorded frames \[100, 150\)"):
            sound.write(tmp_path / "gap.wav")
        assert not list(tmp_path.glob("*gap*"))
        sound.write(tmp_path / "before.wav", 0, 100)  # no gap in this
        out = sound.write(tmp_path / "gap.wav", 90, 160, fill=0)
        with pytest.raises(ValueError, match=r"fill=0\.5"):
            sound.write(tmp_path / "half.wav", fill=0.5)
    with AudioFile(out.audio_path, dtype="native") as copy:
        assert copy.read_frames().ravel().tolist() == [7] * 10 + [0] * 50 + [9] * 10
    # A Sound that reads its gaps as a value writes them so.
    a = AudioFile(tmp_path / "a.wav")
    b = AudioFile(tmp_path / "b.wav")
    with SegmentedSound([a, b], [0, 150], fill=0) as sound:
        out = sound.write(tmp_path / "filled.wav")
        with AudioFile(out.audio_path) as copy:
            assert (copy.read_frames() == sound.read_frames()).all()


def test_what_the_file_cannot_say_goes_into_a_sidecar(make_wav, tmp_path):
    from sound import write_sidecar

    source = make_wav("rec.wav", ramp(48000, 2))
    metadata = {
        "recordist": "Gabriël Beckers",
        "description": "Dawn chorus, reed bed",
        "location": {"description": "Reed bed", "latitude": 52.45, "longitude": 5.36},
        "microphones": ["MKH 8020", "MKH 8020"],
        "notes": "Wind after six.",
        "copyright": "CC BY 4.0",
    }
    description = write_sidecar(
        source,
        samplerate=47998.7,
        start=dt.datetime.fromisoformat("2025-05-03T04:12:10.250+02:00"),
        channels=[Channel("left", 0.0012, "Pa"), "right"],
        metadata=metadata,
        usermetadata={"experiment": "playback-07"},
    )
    with open_sound(description) as sound:
        out = sound.write(tmp_path / "part.wav", 24000, 36000)
        assert out.source_path == out.sidecar_path == tmp_path / "part.sound.yaml"
        assert out.audio_path == tmp_path / "part.wav"
        with open_sound(out.source_path) as copy:
            assert copy.samplerate == sound.samplerate == 47998.7
            assert copy.start_datetime == sound.datetime_at(24000)
            assert copy.start_datetime.utcoffset() == dt.timedelta(hours=2)
            assert copy.channels == sound.channels
            assert copy.metadata == sound.metadata
            assert (copy.read_frames() == sound.read_frames(24000, 12000)).all()
    written = load_sidecar(tmp_path / "part.sound.yaml")
    assert written.segments[0].files == ("part.wav",)
    assert written.metadata == metadata
    # And the file by itself says what it can: the time on the clock there,
    # and the texts as far as their characters go.
    with AudioFile(out.audio_path) as alone:
        assert f"{alone.start_datetime:%H:%M:%S}" == "04:12:10"
        embedded = alone.embedded_metadata
        assert embedded.description == "Dawn chorus, reed bed"
        assert embedded.artist == "Gabriël Beckers" and embedded.originator is None
        assert embedded.comment == "Wind after six."
        assert embedded.copyright == "CC BY 4.0"
        assert alone.channel_names == ("left", "right")
        assert alone.channels[0].unit is None  # that is in the sidecar
        assert alone.metadata["location"] == metadata["location"]

    # Asked for or declined, whatever there is to say.
    with open_sound(description) as sound:
        bare = sound.write(tmp_path / "bare.wav", sidecar=False)
    assert bare.sidecar_path is None
    assert bare.source_path == bare.audio_path
    assert not (tmp_path / "bare.sound.yaml").exists()
    with AudioFile(make_wav("plain.wav", ramp(10))) as sound:
        forced = sound.write(tmp_path / "described.wav", sidecar=True)
    assert (
        forced.source_path == forced.sidecar_path == tmp_path / "described.sound.yaml"
    )
    assert load_sidecar(tmp_path / "described.sound.yaml").to_dict() == {
        "sound": 1,
        "segments": ["described.wav"],
    }
    with open_sound(bare.source_path) as copy:
        assert copy.samplerate == 47999 and copy.channels[0].scale is None


def test_names_place_and_notes_are_in_the_file_in_any_script(make_wav, tmp_path):
    source = make_wav("rec.wav", ramp(10, 2))
    metadata = {
        "recordist": "Gabriël Beckers",
        "notes": "Ветер после шести; <wind> & rain",
        "location": {
            "description": "Rietveld",
            "latitude": 52.45,
            "longitude": -5.36,
            "elevation": -4.0,
        },
    }
    with AudioFile(
        source, channels=["hydrofoon ①", "lucht"], metadata=metadata
    ) as sound:
        out = sound.write(tmp_path / "copy.wav")
        assert not list(tmp_path.glob("*.yaml"))  # the file says it all
        with AudioFile(out.audio_path) as copy:
            assert copy.channel_names == sound.channel_names
            assert copy.metadata == sound.metadata
            assert copy.embedded_metadata.sources["comment"] == "iXML/NOTE"
            xml = copy.riff.get_metadatachunk("iXML")
            assert xml.get("TRACK_LIST/TRACK_COUNT") == "2"
            assert xml.get("LOCATION/LOCATION_GPS") == "52.45, -5.36"
    assert soundfile.info(str(out.audio_path)).frames == 10
    # A recordist in a script that the file has no place for: a sidecar.
    with AudioFile(source, metadata={"recordist": "Χρήστος"}) as sound:
        out = sound.write(tmp_path / "greek.wav")
    assert (tmp_path / "greek.sound.yaml").exists()
    with open_sound(out.source_path) as copy:
        assert copy.metadata["recordist"] == "Χρήστος"


def test_track_names_of_a_recorder_are_channel_names(make_wav):
    from conftest import chunk

    def ixml(*names):
        tracks = "".join(
            f"<TRACK><CHANNEL_INDEX>{i}</CHANNEL_INDEX><INTERLEAVE_INDEX>{i}"
            f"</INTERLEAVE_INDEX><NAME>{name}</NAME></TRACK>"
            for i, name in names
        )
        return chunk(
            b"iXML", f"<BWFXML><TRACK_LIST>{tracks}</TRACK_LIST></BWFXML>".encode()
        )

    # In the order in which they are interleaved, however they are listed.
    with AudioFile(
        make_wav("a.wav", ramp(5, 2), extra=ixml((2, "R"), (1, "L")))
    ) as sound:
        assert sound.channel_names == ("L", "R")
        assert sound.sources["channels"] == "iXML/TRACK_LIST"
    # Not if they are not the channels of this file, or have no names.
    for i, extra in enumerate(
        (ixml((1, "L")), ixml((1, "L"), (2, "")), ixml((1, "X"), (2, "X")))
    ):
        with AudioFile(make_wav(f"b{i}.wav", ramp(5, 2), extra=extra)) as sound:
            assert sound.channel_names == ("ch0", "ch1")
            assert "channels" not in sound.sources
    with AudioFile(
        make_wav("c.wav", ramp(5, 2), extra=ixml((1, "L"), (2, "R"))),
        channels=["a", "b"],
    ) as sound:
        assert (
            sound.channel_names == ("a", "b")
            and sound.sources["channels"] == "override"
        )


def test_nothing_is_replaced_unasked_and_no_source_ever(make_wav, tmp_path):
    source = make_wav("rec.wav", ramp(100))
    other = make_wav("other.wav", ramp(5))
    with AudioFile(source, channels=[Channel("hydrophone", 0.5, "Pa")]) as sound:
        with pytest.raises(FileExistsError):
            sound.write(other)
        with pytest.raises(ValueError, match="of the recording itself"):
            sound.write(source, overwrite=True)
        with pytest.raises(ValueError, match="only WAVE"):
            sound.write(tmp_path / "rec.flac")
        with pytest.raises(ValueError, match="not a stretch"):
            sound.write(tmp_path / "none.wav", 50, 50)
        assert other.read_bytes() == make_wav("again.wav", ramp(5)).read_bytes()
        sound.write(other, overwrite=True)  # with a sidecar for the name
        assert (tmp_path / "other.sound.yaml").exists()
        # The companion path is protected even when the audio is absent.
        other.unlink()
        with pytest.raises(FileExistsError, match=r"other\.sound\.yaml"):
            sound.write(other)
    with AudioFile(source) as sound:  # nothing to say: the old one goes
        result = sound.write(other, overwrite=True)
        assert result.sidecar_path is None and result.source_path == other
    assert not (tmp_path / "other.sound.yaml").exists()
    with open_sound(other) as copy:
        assert copy.nframes == 100 and copy.channel_names == ("ch0",)


def test_progress_is_told_and_stopping_leaves_nothing(make_wav, tmp_path, monkeypatch):
    monkeypatch.setattr("sound._wavewriter._BLOCK_BYTES", 2000)  # 1000 frames
    source = make_wav("rec.wav", ramp(2500))
    told = []
    with AudioFile(source) as sound:
        sound.write(tmp_path / "all.wav", progress=lambda *a: told.append(a))
        assert told == [(1000, 2500), (2000, 2500), (2500, 2500)]

        def stop(done, total):
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            sound.write(tmp_path / "stopped.wav", progress=stop)
    assert sorted(
        p.name for p in tmp_path.iterdir() if not p.name.endswith(".lock")
    ) == ["all.wav", "rec.wav"]
    assert data_bytes(tmp_path / "all.wav") == ramp(2500).tobytes()


def test_what_does_not_fit_in_4_gb_is_rf64(make_wav, tmp_path):
    source = make_wav(
        "rec.wav", ramp(1001, 3)[:, :1], extra=bext_chunk("2025-05-03", "04:12:10")
    )
    with AudioFile(source) as sound:
        out = write_wave(sound, tmp_path / "big.wav", _riff_limit=1000)
        floats = write_wave(
            AudioFile(make_wav("f.wav", ramp(11) / 32768, bits=32, floating=True)),
            tmp_path / "bigfloat.wav",
            _riff_limit=10,
        )
    raw = out.audio_path.read_bytes()
    assert raw[:4] == b"RF64" and raw[8:16] == b"WAVEds64"
    riffsize, datasize, nframes = struct.unpack("<QQQ", raw[20:44])
    assert (riffsize, datasize, nframes) == (len(raw) - 8, 2002, 1001)
    with AudioFile(out.audio_path, dtype="native") as copy:
        assert (copy.read_frames() == ramp(1001, 3)[:, :1]).all()
        assert f"{copy.start_datetime:%H:%M:%S}" == "04:12:10"
    for path, count in ((out.audio_path, 1001), (floats.audio_path, 11)):
        with soundfile.SoundFile(path) as f:
            assert f.format == "RF64" and len(f) == count
            heard = f.read(dtype="float32").ravel() * 32768
            assert (heard == ramp(count).ravel()).all()
