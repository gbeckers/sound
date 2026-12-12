"""Pipelined reading of large blocks from uncompressed WAVE files."""

import subprocess
import sys
import textwrap
import threading
import tracemalloc

import numpy as np
import pytest
from conftest import wav_bytes

from sound import AudioFile, get_read_threads, set_read_threads
from sound._samples import VALID_DTYPES
from sound.audiofile import _pipeline
from sound.audiofile._audioreaderpcm import NativePCMReader
from sound.audiofile._pipeline import _threads_from_environment, read_threads


def nothing_to_decode(bits, floating, dtype):
    """Whether samples are returned as stored, so reads are not pipelined."""
    stored = {
        8: "uint8",
        16: "int16",
        32: "float32" if floating else "int32",
        64: "float64",
    }
    return bits != 24 and (
        dtype in ("native", stored[bits]) or (dtype == "auto" and floating)
    )


FORMATS = [  # (bits, floating)
    (8, False),
    (16, False),
    (24, False),
    (32, False),
    (32, True),
    (64, True),
]


def samples(nframes, nchannels, bits, floating, seed=0):
    """Random samples spanning the full range of the format."""
    rng = np.random.default_rng(seed)
    shape = (nframes, nchannels)
    if floating:
        return rng.uniform(-1.2, 1.2, shape)
    if bits == 8:
        return rng.integers(0, 256, shape)
    return rng.integers(-(2 ** (bits - 1)), 2 ** (bits - 1), shape)


@pytest.fixture
def pipeline_calls(monkeypatch):
    """Counts the reads that went through the pipeline."""
    calls = []
    original = _pipeline.pipelined_read

    def counting(*args, **kwargs):
        calls.append(args[2])  # nframes
        return original(*args, **kwargs)

    monkeypatch.setattr(_pipeline, "pipelined_read", counting)
    return calls


@pytest.fixture(autouse=True)
def restore_settings():
    before = get_read_threads()
    yield
    set_read_threads(before[0], chunk_bytes=before[1])


def write(tmp_path, nframes, nchannels, bits, floating, name="a.wav"):
    path = tmp_path / name
    path.write_bytes(
        wav_bytes(
            samples(nframes, nchannels, bits, floating), bits=bits, floating=floating
        )
    )
    return path


# --- the result does not depend on how it is read --------------------------


@pytest.mark.parametrize(("bits", "floating"), FORMATS)
@pytest.mark.parametrize("dtype", VALID_DTYPES)
@pytest.mark.parametrize("channels", [None, [2, 0], [1]])
def test_pipelined_reads_equal_serial_reads(
    tmp_path, pipeline_calls, bits, floating, dtype, channels
):
    nchannels, nframes = 3, 1000
    path = write(tmp_path, nframes, nchannels, bits, floating)
    framesize = nchannels * bits // 8
    af = AudioFile(path, dtype=dtype)
    # (start, count): whole file, to the end, odd places, just over 2 chunks.
    reads = [(0, nframes), (13, nframes - 13), (101, 577), (0, 20), (5, 17)]
    with read_threads(1):
        expected = [af.read_frames(s, n, channels) for s, n in reads]
    # Chunks of 7 frames plus 3 bytes, which are rounded down to 7 frames.
    with read_threads(3, chunk_bytes=7 * framesize + 3):
        got = [af.read_frames(s, n, channels) for s, n in reads]
    assert pipeline_calls == (
        [] if nothing_to_decode(bits, floating, dtype) else [n for _, n in reads]
    )
    for e, g in zip(expected, got, strict=True):
        assert g.dtype == e.dtype and g.shape == e.shape
        np.testing.assert_array_equal(g, e)


def test_small_reads_are_serial(tmp_path, pipeline_calls):
    path = write(tmp_path, 1000, 2, 16, False)
    af = AudioFile(path)
    set_read_threads(4, chunk_bytes=400)  # 100 frames
    af.read_frames(0, 199)  # just under two chunks
    assert pipeline_calls == []
    af.read_frames(0, 200)
    assert pipeline_calls == [200]


def test_one_thread_is_serial(tmp_path, pipeline_calls):
    af = AudioFile(write(tmp_path, 1000, 2, 16, False))
    set_read_threads(1, chunk_bytes=64)
    af.read_frames()
    assert pipeline_calls == []


def test_bytes_sources_are_read_serially(pipeline_calls):
    data = samples(1000, 2, 16, False).astype("<i2")
    reader = NativePCMReader(
        data.tobytes(),
        offset=0,
        size=data.nbytes,
        sampledtype=np.dtype("<i2"),
        is_int24=False,
        nchannels=2,
        samplerate=48000,
    )
    set_read_threads(4, chunk_bytes=64)
    np.testing.assert_array_equal(reader.read(0, 1000, None), data)
    assert pipeline_calls == []


@pytest.mark.parametrize(
    ("bits", "floating", "dtype", "pipelined"),
    [
        (32, True, "float32", False),  # float32 recorders, default dtype
        (32, True, "native", False),
        (16, False, "native", False),
        (32, False, "native", False),
        (64, True, "float64", False),
        (24, False, "native", True),  # 24-bit samples are always unpacked
        (24, False, "auto", True),
        (16, False, "float32", True),
        (64, True, "float32", True),
        (32, True, "float64", True),
    ],
)
def test_reads_without_decoding_are_not_pipelined(
    tmp_path, pipeline_calls, bits, floating, dtype, pipelined
):
    af = AudioFile(write(tmp_path, 1000, 2, bits, floating), dtype=dtype)
    set_read_threads(4, chunk_bytes=64)
    af.read_frames()
    af.read_frames(0, 500, [1])  # choosing channels is no decoding either
    assert pipeline_calls == ([1000, 500] if pipelined else [])


# --- failures --------------------------------------------------------------


def test_a_truncated_file_raises_the_same_error(tmp_path):
    path = write(tmp_path, 1000, 2, 24, False)
    af = AudioFile(path)
    path.write_bytes(path.read_bytes()[:-600])  # after opening: 100 frames gone
    with read_threads(1), pytest.raises(EOFError) as serial:
        af.read_frames()
    with read_threads(3, chunk_bytes=600), pytest.raises(EOFError) as pipelined:
        af.read_frames()
    assert str(pipelined.value) == str(serial.value)
    with read_threads(3, chunk_bytes=600):  # what is there still reads
        assert af.read_frames(0, 800).shape == (800, 2)


def test_a_decoding_error_is_raised_in_the_caller(tmp_path, monkeypatch):
    af = AudioFile(write(tmp_path, 1000, 2, 16, False))
    reader = af._reader
    original = reader._decode
    calls = []

    def failing(raw, nframes, channels):
        calls.append(nframes)
        if len(calls) == 3:
            raise RuntimeError("decoding failed")
        return original(raw, nframes, channels)

    monkeypatch.setattr(reader, "_decode", failing)
    set_read_threads(2, chunk_bytes=40)  # 10 frames: 100 chunks
    with pytest.raises(RuntimeError, match="decoding failed"):
        af.read_frames()
    assert len(calls) < 100  # stopped early
    monkeypatch.setattr(reader, "_decode", original)
    with read_threads(1):
        expected = af.read_frames()
    np.testing.assert_array_equal(af.read_frames(), expected)


# --- threads and processes -------------------------------------------------


def test_many_callers_share_a_small_pool(tmp_path):
    af = AudioFile(write(tmp_path, 5000, 2, 24, False))
    with read_threads(1):
        expected = af.read_frames()
    set_read_threads(2, chunk_bytes=600)
    wrong = []

    def read(k):
        try:
            start = (k * 337) % 2000
            got = af.read_frames(start, 3000)
            if not np.array_equal(got, expected[start : start + 3000]):
                wrong.append(k)
        except Exception as e:
            wrong.append((k, repr(e)))

    callers = [threading.Thread(target=read, args=(k,)) for k in range(16)]
    for t in callers:
        t.start()
    for t in callers:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in callers), "reads did not finish"
    assert wrong == []


@pytest.mark.skipif(sys.platform != "linux", reason="fork start method")
def test_a_forked_process_reads_after_the_parent_used_the_pool(tmp_path):
    path = write(tmp_path, 5000, 2, 24, False)
    script = textwrap.dedent(
        f"""
        import multiprocessing as mp
        import numpy as np
        from sound import AudioFile, set_read_threads

        def child(queue):
            af = AudioFile({str(path)!r})
            queue.put(af.read_frames().sum())

        if __name__ == "__main__":
            set_read_threads(3, chunk_bytes=600)
            expected = AudioFile({str(path)!r}).read_frames().sum()  # starts pool
            ctx = mp.get_context("fork")
            queue = ctx.Queue()
            p = ctx.Process(target=child, args=(queue,))
            p.start()
            got = queue.get(timeout=20)
            p.join(timeout=20)
            assert got == expected, (got, expected)
            print("ok")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=60
    )
    assert result.stdout.strip() == "ok", result.stderr


# --- memory ----------------------------------------------------------------


def test_pipelined_reads_need_little_memory_beyond_the_result(tmp_path):
    af = AudioFile(write(tmp_path, 200_000, 2, 24, False))  # float32 result 1.6 MB
    outbytes = 200_000 * 2 * 4

    def peak():
        tracemalloc.start()
        try:
            af.read_frames()
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    with read_threads(1):
        serial = peak()
    with read_threads(2, chunk_bytes=6 * 4096):
        pipelined = peak()
    assert serial > 2.5 * outbytes  # raw, int32 and conversion copies
    assert pipelined < 1.3 * outbytes


# --- settings --------------------------------------------------------------


def test_settings_are_validated_and_restored():
    with pytest.raises(ValueError, match="threads"):
        set_read_threads(0)
    with pytest.raises(ValueError, match="chunk_bytes"):
        set_read_threads(2, chunk_bytes=0)
    set_read_threads(3, chunk_bytes=1000)
    assert get_read_threads() == (3, 1000)
    with read_threads(5, 64):
        assert get_read_threads() == (5, 64)
    assert get_read_threads() == (3, 1000)
    set_read_threads()
    assert get_read_threads() == (_pipeline.default_threads(), 1 << 20)


def test_a_new_thread_count_gets_a_new_pool():
    set_read_threads(2, chunk_bytes=10)
    first = _pipeline.plan(100)
    set_read_threads(2, chunk_bytes=20)  # same count: same pool
    assert _pipeline.plan(100)[0] is first[0]
    set_read_threads(3, chunk_bytes=20)
    assert _pipeline.plan(100)[0] is not first[0]


@pytest.mark.parametrize(
    ("value", "threads", "warns"),
    [
        ("3", 3, False),
        ("1", 1, False),
        ("", None, False),
        ("0", None, True),
        ("x", None, True),
    ],
)
def test_environment_variable(monkeypatch, value, threads, warns):
    monkeypatch.setenv("SOUND_READ_THREADS", value)
    expected = _pipeline.default_threads() if threads is None else threads
    if warns:
        with pytest.warns(RuntimeWarning, match="SOUND_READ_THREADS"):
            assert _threads_from_environment() == expected
    else:
        assert _threads_from_environment() == expected
