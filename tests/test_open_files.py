"""At most a fixed number of libsndfile readers keep their file open at once."""

import gc
import os
import subprocess
import sys
import textwrap
import threading

import numpy as np
import pytest
import soundfile as sf
from test_audiofile import CONSTANT, TONE, headerless_mp3

from sound import AudioFile, SegmentedSound
from sound.audiofile import _audioreaderlibsndfile as lsf


@pytest.fixture
def limit(monkeypatch):
    """Lower the limit on open files for one test."""

    def _limit(n):
        monkeypatch.setattr(lsf, "MAX_OPEN_FILES", n)

    return _limit


@pytest.fixture
def opens(monkeypatch):
    """Counts how often readers open their file again."""
    calls = []
    original = lsf.SoundFileReader._open

    def counting(self):
        calls.append(self.path.name)
        return original(self)

    monkeypatch.setattr(lsf.SoundFileReader, "_open", counting)
    return calls


def flacs(tmp_path, n, nframes=100):
    """``n`` FLAC files; file ``i`` holds the value ``i`` (as int16)."""
    paths = []
    for i in range(n):
        path = tmp_path / f"f{i:04d}.flac"
        sf.write(path, np.full((nframes, 1), i, dtype=np.int16), 8000, subtype="PCM_16")
        paths.append(path)
    return paths


def is_open(audio):
    return audio._reader._sf is not None


def test_least_recently_used_files_are_closed(tmp_path, limit, opens):
    limit(3)
    files = [AudioFile(p, dtype="native") for p in flacs(tmp_path, 6)]
    assert [is_open(f) for f in files] == [False] * 3 + [True] * 3
    assert len(lsf._open_files) == 3
    assert files[0].read_frames(0, 5)[0, 0] == 0  # reopens, closes files[3]
    assert opens == ["f0000.flac"]
    assert [is_open(f) for f in files] == [True, False, False, False, True, True]
    for _ in range(3):  # a file in use stays open
        files[0].read_frames(0, 5)
    assert opens == ["f0000.flac"]


def test_reads_are_right_after_reopening(tmp_path, limit):
    limit(2)
    files = [AudioFile(p, dtype="native") for p in flacs(tmp_path, 5)]
    for _ in range(3):
        for i, f in enumerate(files):
            np.testing.assert_array_equal(f.read_frames(), np.full((100, 1), i))
    assert len(lsf._open_files) == 2


def test_a_segmented_recording_of_many_files_reads_in_order(tmp_path, limit):
    limit(4)
    snd = SegmentedSound([AudioFile(p, dtype="native") for p in flacs(tmp_path, 50)])
    expected = np.repeat(np.arange(50, dtype=np.int16), 100)[:, None]
    np.testing.assert_array_equal(snd.read_frames(), expected)
    np.testing.assert_array_equal(snd.read_frames(4850, 150), expected[4850:5000])
    assert len(lsf._open_files) <= 4


def test_close_is_for_good_also_when_the_file_was_closed_to_make_room(tmp_path, limit):
    limit(1)
    a, b = (AudioFile(p) for p in flacs(tmp_path, 2))
    assert not is_open(a)
    a.close()
    with pytest.raises(ValueError, match="is closed"):
        a.read_frames(0, 1)
    b.close()
    assert len(lsf._open_files) == 0


def test_readers_that_are_collected_leave_the_list(tmp_path):
    before = len(lsf._open_files)
    files = [AudioFile(p) for p in flacs(tmp_path, 5)]
    assert len(lsf._open_files) == before + 5
    del files
    gc.collect()
    assert len(lsf._open_files) == before


def test_a_changed_file_is_not_read(tmp_path, limit):
    limit(1)
    path, other = flacs(tmp_path, 2)
    audio = AudioFile(path)
    AudioFile(other)  # closes the file of `audio`
    assert not is_open(audio)
    sf.write(path, np.zeros((150, 1), dtype=np.int16), 8000, subtype="PCM_16")
    with pytest.raises(ValueError, match="has changed since it was opened"):
        audio.read_frames(0, 10)


def test_mp3_with_added_frame_count_reads_the_same_after_reopening(
    tmp_path, limit, opens
):
    path = tmp_path / "a.mp3"
    claimed, decodable = headerless_mp3(path, TONE, **CONSTANT)
    audio = AudioFile(path)
    if audio._reader._layout is None:
        pytest.skip("this libsndfile needed no frame count for this file")
    first = audio.read_frames()
    limit(1)
    AudioFile(flacs(tmp_path, 1)[0])  # closes the file of `audio`
    assert not is_open(audio)
    again = audio.read_frames()
    assert opens == ["a.mp3"]
    np.testing.assert_array_equal(again, first)
    assert audio._reader._spliced is not None  # reopened with the frame count


def test_many_threads_reading_many_files_through_a_small_list(tmp_path, limit):
    limit(2)
    files = [AudioFile(p, dtype="native") for p in flacs(tmp_path, 8, nframes=2000)]
    wrong = []

    def read(k):
        rng = np.random.default_rng(k)
        try:
            for _ in range(50):
                i = int(rng.integers(8))
                start = int(rng.integers(1900))
                got = files[i].read_frames(start, 100)
                if not (got == i).all():
                    wrong.append((k, i, start))
        except Exception as e:
            wrong.append((k, repr(e)))

    threads = [threading.Thread(target=read, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), "reads did not finish"
    assert wrong == []
    assert len(lsf._open_files) <= 2


@pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
def test_thousands_of_flac_files_under_a_low_limit_on_open_files(tmp_path):
    flacs(tmp_path, 2000, nframes=10)
    script = textwrap.dedent(
        f"""
        import os, resource, sys
        from pathlib import Path
        import numpy as np
        from sound import AudioFile, SegmentedSound

        resource.setrlimit(resource.RLIMIT_NOFILE, (256, resource.getrlimit(
            resource.RLIMIT_NOFILE)[1]))
        paths = sorted(Path({str(tmp_path)!r}).glob("*.flac"))
        snd = SegmentedSound([AudioFile(p, dtype="native") for p in paths])
        values = snd.read_frames()[::10, 0]
        assert (values == np.arange(2000)).all(), values
        print(len(os.listdir("/dev/fd")))
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert int(result.stdout) <= lsf.MAX_OPEN_FILES + 16


def test_slice_reopens_relative_flac_from_original_directory(
    tmp_path, limit, monkeypatch
):
    limit(1)
    other, path = flacs(tmp_path, 2)
    monkeypatch.chdir(tmp_path)
    with AudioFile(path.name, dtype="native") as audio:
        view = audio.slice_frames(2, 6)
        with AudioFile(other):
            assert not is_open(audio)
            monkeypatch.chdir(tmp_path.parent)
            assert audio.path == audio.source_path == path.relative_to(tmp_path)
            copy = view.materialize()
    np.testing.assert_array_equal(copy.read_frames(), np.ones((4, 1), dtype="int16"))
