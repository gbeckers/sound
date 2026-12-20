"""Frame views, borrowed readers and independent copies."""

import gc
import weakref
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from conftest import ramp

from sound import (
    AnnotationSource,
    ArraySound,
    AudioFile,
    Channel,
    ChannelStackSound,
    Extent,
    SampleFormat,
    SegmentedSound,
    Silence,
    SoundSlice,
    Spectrogram,
    file_samplerate,
    open_sound,
    write_sidecar,
)


class Probe(ArraySound):
    def __init__(self, samples, **kwargs):
        super().__init__(samples, samplerate=48000, **kwargs)
        self.calls = []
        self.closed = False

    def _read(self, start, stop, channels):
        assert not self.closed
        self.calls.append((start, stop, channels))
        return super()._read(start, stop, channels)

    def close(self):
        self.closed = True


def test_lazy_nested_and_borrowed():
    data = ramp(30, 2)
    root = Probe(data)
    parent = root.slice_frames(5, 25)
    with parent.slice_frames(np.int64(3), 9) as view:
        assert isinstance(view, SoundSlice)
        assert view.source is root and view.start_frame == 8
        assert view.nframes == 6 and view.start_datetime is None
        assert not root.calls
        np.testing.assert_array_equal(
            view.read_frames(1, 2, [1, 0, 1]), data[9:11, [1, 0, 1]]
        )
        assert root.calls == [(9, 11, [1, 0, 1])]
    with ChannelStackSound([view, parent.slice_frames(0, 6)]) as pair:
        np.testing.assert_array_equal(
            pair.read_frames(), np.hstack([data[8:14], data[5:11]])
        )
    assert not root.closed
    np.testing.assert_array_equal(parent.read_frames(), data[5:25])


@pytest.mark.parametrize("start,stop", [(-1, 2), (1, 6), (6, None), (3, 2)])
def test_bounds_are_local(start, stop):
    parent = Silence(nframes=20, samplerate=1).slice_frames(5, 10)
    with pytest.raises(ValueError, match="frames"):
        parent.slice_frames(start, stop)


@pytest.mark.parametrize("bad", [True, np.bool_(False), 1.0, "0"])
def test_indices(bad):
    snd = Silence(nframes=3, samplerate=1)
    with pytest.raises(TypeError):
        snd.slice_frames(bad)
    with pytest.raises(TypeError):
        snd.slice_frames(0, bad)


def test_timestamps_are_rounded_once():
    anchor = datetime(2026, 1, 1, tzinfo=UTC)
    snd = Probe(ramp(100), start_datetime=anchor)
    # 3 frames at 48 kHz are 62.5 microseconds. Rounding each step would drift.
    view = snd.slice_frames(1).slice_frames(2, 8)
    assert view.start_datetime == snd.datetime_at(3)
    assert view.end_datetime == snd.datetime_at(9)
    assert view.datetime_at(3) == snd.datetime_at(6)
    when = anchor + timedelta(microseconds=135)
    assert view.frame_at(when) == snd.frame_at(when) - 3
    np.testing.assert_array_equal(
        view.read_at(snd.datetime_at(4), 2 / 48000), ramp(2, first=4)
    )
    assert view.materialize().start_datetime == view.start_datetime


@pytest.mark.parametrize("fill", [None, -1.5])
def test_gaps_and_calibration(fill):
    data = np.arange(10, dtype="float32")
    root = Probe(
        data,
        channels=[Channel("mic", -2, "Pa")],
        coverage=[Extent(1, 4), Extent(6, 9)],
        fill=fill,
        metadata={"usermetadata": {"site": "pond"}},
    )
    view = root.slice_frames(2, 8)
    memory = view.materialize()
    assert root.calls == [(2, 4, None), (6, 8, None)]
    root.close()
    assert memory.coverage == view.coverage == (Extent(0, 2), Extent(4, 6))
    assert memory.fill == view.fill == fill
    assert memory.channels == view.channels == root.channels
    assert memory.metadata == view.metadata == root.metadata
    assert memory.dtype == root.dtype
    np.testing.assert_array_equal(
        memory.read_frames(0, 2, 0, calibrated=True), [-4, -6]
    )
    np.testing.assert_array_equal(memory.read_frames(4, 2, 0), [6, 7])
    if fill is None:
        with pytest.raises(ValueError, match="gap"):
            memory.read_frames()
    else:
        np.testing.assert_array_equal(
            memory.read_frames(channels=0), [2, 3, fill, fill, 6, 7]
        )
    np.testing.assert_array_equal(
        SegmentedSound([memory], fill=42).read_frames(channels=0), [2, 3, 42, 42, 6, 7]
    )


def test_empty_and_all_gap_views():
    root = Probe(ramp(10, 2), coverage=[Extent(0, 3), Extent(7, 10)])
    for view in (
        root.slice_frames(10),
        root.slice_frames(1, 1),
        root.slice_frames(3, 7),
    ):
        copy = view.materialize()
        assert copy.coverage == ()
        assert copy.nframes == view.nframes
        assert copy.read_frames(channels=[]).shape == (view.nframes, 0)
    assert not root.calls


def test_sequence_silence_is_covered():
    call = ArraySound(np.array([2, 4], dtype="int16"), samplerate=1000)
    sequence = SegmentedSound([call, call], [0, 5], kind="sequence")
    view = sequence.slice_frames(1, 6)
    assert view.source is sequence
    copy = view.materialize()
    assert copy.coverage == (Extent(0, 5),)
    np.testing.assert_array_equal(copy.read_frames(channels=0), [4, 0, 0, 0, 2])


def test_copy_is_independent_and_reads_in_blocks():
    root = Probe(np.arange(500000, dtype="float64"))
    memory = root.materialize()
    assert isinstance(memory, ArraySound) and memory is not root
    assert len(root.calls) > 1
    ref = weakref.ref(root)
    del root
    gc.collect()
    assert ref() is None
    np.testing.assert_array_equal(memory.read_frames(channels=0), np.arange(500000))


def test_file_clock_native_codes_and_detachment(make_wav):
    codes = np.array([0, -8388608, -1, 8388607, 2], dtype="int32")
    path = make_wav("call.wav", codes, bits=24)
    sidecar = write_sidecar(path, samplerate=47998.7)
    with open_sound(sidecar, dtype="native") as snd:
        view = snd.slice_frames(1, 4)
        assert file_samplerate(view) == 48000
        assert view.source_path is None
        with pytest.raises(ValueError, match="persistent source"):
            AnnotationSource.from_sound(view)
        copy = view.materialize()
    assert copy.samplerate == file_samplerate(copy) == 47998.7
    assert copy.source_path is None and not hasattr(copy, "source")
    assert copy.sample_format == SampleFormat("pcm", 24)
    np.testing.assert_array_equal(copy.read_frames(channels=0), codes[1:4])


def test_spectrogram_uses_local_grid():
    samples = np.sin(np.arange(100) * 0.1)
    view = ArraySound(samples, samplerate=48000).slice_frames(11, 76)
    expected = ArraySound(samples[11:76], samplerate=48000)

    def transform(sound):
        return Spectrogram(sound, window_frames=16).read_frames().coefficients

    for part in (view, view.materialize()):
        np.testing.assert_array_equal(transform(part), transform(expected))


def test_export_tracks_original_frames_and_protects_files(
    make_wav, tmp_path, monkeypatch
):
    path = make_wav("rec.wav", ramp(100))
    sidecar = write_sidecar(path, tmp_path / "description.sound.yaml")
    monkeypatch.chdir(tmp_path)
    with open_sound(sidecar.name) as root:
        view = root.slice_frames(10, 80).slice_frames(5)
        monkeypatch.chdir(tmp_path.parent)
        with pytest.raises(ValueError, match="recording itself"):
            view.write(path, overwrite=True)
        with pytest.raises(ValueError, match="source sidecar"):
            SegmentedSound([view]).write(tmp_path / "description.wav", overwrite=True)
        result = view.write(tmp_path / "excerpt.wav", 2, 10)
    with AudioFile(result.audio_path, dtype="native") as exported:
        np.testing.assert_array_equal(exported.read_frames(), ramp(8, first=17))
        assert exported.embedded_metadata.coding_history.endswith(
            "frames 17-25 of rec.wav"
        )
