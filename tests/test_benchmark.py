"""The read-timing benchmark (``python -m sound benchmark``)."""

import itertools

import numpy as np
import pytest
from conftest import ramp

from sound import (
    AudioFile,
    ChannelStackSound,
    Extent,
    SegmentedSound,
    get_read_threads,
)
from sound.__main__ import main
from sound._benchmark import (
    Benchmark,
    ReadTiming,
    _FreshRegions,
    _RecordingTooShort,
    file_paths,
    stored_bytes_per_frame,
)


class CountingSound(SegmentedSound):
    """Records every read, to check where the benchmark reads."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reads: list[tuple[int, int]] = []
        self.settings: list[tuple[int, int]] = []

    def _read(self, start, stop, channels):
        self.reads.append((start, stop))
        self.settings.append(get_read_threads())
        return super()._read(start, stop, channels)


@pytest.fixture
def long_wav(make_wav):
    """100 s of int16 stereo at 1000 Hz."""
    return make_wav("long.wav", ramp(100_000, 2), 1000)


# --- choosing parts --------------------------------------------------------


@pytest.mark.parametrize("seed", range(20))
def test_fresh_regions_do_not_overlap_and_stay_in_coverage(seed):
    coverage = [Extent(0, 1000), Extent(1500, 1600), Extent(2000, 4000)]
    regions = _FreshRegions(coverage, gap=7, rng=np.random.default_rng(seed))
    taken = []
    with pytest.raises(_RecordingTooShort):
        for _ in range(1000):
            start = regions.take(150)
            taken.append((start, start + 150))
    assert len(taken) >= 15  # 3000 covered frames hold at least this many
    taken.sort()
    for (a, b), (c, _) in itertools.pairwise(taken):
        assert b <= c
    for a, b in taken:
        assert any(e.start <= a and b <= e.stop for e in coverage)


def test_fresh_regions_refuse_a_part_longer_than_any_extent():
    regions = _FreshRegions(
        [Extent(0, 100), Extent(200, 300)], 0, np.random.default_rng(0)
    )
    with pytest.raises(_RecordingTooShort):
        regions.take(101)


# --- planning --------------------------------------------------------------


def test_reads_are_of_separate_parts_and_skip_gaps(make_wav):
    a = AudioFile(make_wav("a.wav", ramp(3000, 1), 100), dtype="native")
    b = AudioFile(make_wav("b.wav", ramp(3000, 1), 100), dtype="native")
    snd = CountingSound([a, b], [0, 5000])  # no fill: a read in the gap raises
    bench = Benchmark(snd, [1, 3], repeats=3, gap_seconds=1, seed=1, threads=[2])
    timings = list(bench.run())
    assert [(t.method, t.seconds, t.nframes, len(t.times)) for t in timings] == [
        ("serial", 1, 100, 3),
        ("2 threads", 1, 100, 3),
        ("serial", 3, 300, 3),
        ("2 threads", 3, 300, 3),
    ]
    assert len(snd.reads) == 12
    reads = sorted(snd.reads)
    for (_, stop), (start, _) in itertools.pairwise(reads):
        assert stop + 100 <= start  # one second apart at least


def test_warm_reads_repeat_one_part_after_reading_it_first(long_wav):
    snd = CountingSound([AudioFile(long_wav)])
    bench = Benchmark(snd, [2], repeats=4, warm=True, seed=3, threads=[2])
    serial, pipelined = bench.run()
    assert len(serial.times) == len(pipelined.times) == 4
    assert len(snd.reads) == 9 and len(set(snd.reads)) == 1


def test_each_method_reads_with_its_settings_and_they_are_restored(long_wav):
    before = get_read_threads()
    snd = CountingSound([AudioFile(long_wav)])
    bench = Benchmark(snd, [1], repeats=2, seed=0, threads=[3, 5], chunk_bytes=999)
    list(bench.run())
    assert snd.settings == [(1, 999), (3, 999), (5, 999)] * 2
    assert get_read_threads() == before


def test_one_cpu_compares_nothing(long_wav, monkeypatch):
    monkeypatch.setattr("sound._benchmark.default_threads", lambda: 1)
    monkeypatch.setattr("sound._benchmark.get_read_threads", lambda: (1, 1 << 20))
    assert list(Benchmark(AudioFile(long_wav), [1]).method_threads) == ["serial"]


def test_the_seed_fixes_the_parts(long_wav):
    def starts(seed):
        snd = CountingSound([AudioFile(long_wav)])
        list(Benchmark(snd, [1], repeats=3, gap_seconds=0.5, seed=seed).run())
        return snd.reads

    assert starts(5) == starts(5)
    assert starts(5) != starts(6)


def test_a_recording_too_short_is_refused_before_reading(long_wav):
    snd = CountingSound([AudioFile(long_wav)])
    with pytest.raises(ValueError, match="too short"):
        Benchmark(snd, [40], repeats=2, gap_seconds=1)
    Benchmark(snd, [40], repeats=2, warm=True)  # warm needs only one part
    assert snd.reads == []


def test_reads_larger_than_the_limit_are_refused(long_wav):
    snd = AudioFile(long_wav)  # float32 stereo: 8 bytes per frame
    with pytest.raises(ValueError, match="more than the limit"):
        Benchmark(snd, [2], max_output_bytes=8 * 2000 - 1)
    Benchmark(snd, [2], repeats=1, max_output_bytes=8 * 2000, gap_seconds=0)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"repeats": 0}, "repeats"),
        ({"threads": [1]}, "at least 2"),
        ({"chunk_bytes": 0}, "chunk_bytes"),
        ({"seconds": [0.0001]}, "shorter than one frame"),
    ],
)
def test_bad_arguments_are_refused(long_wav, kwargs, message):
    kwargs = {"seconds": [1], **kwargs}
    with pytest.raises(ValueError, match=message):
        Benchmark(AudioFile(long_wav), **kwargs)


# --- what is reported ------------------------------------------------------


def test_files_and_stored_size_of_combinations(make_wav):
    paths = [make_wav(f"{i}.wav", ramp(1000, 1), 100) for i in range(4)]
    a, b, c, d = (AudioFile(p, dtype="native") for p in paths)
    snd = SegmentedSound(
        [ChannelStackSound([a, b]), ChannelStackSound([c, d])], [0, 2000], fill=0
    )
    assert file_paths(snd) == paths
    per_file = paths[0].stat().st_size / 1000  # 2 bytes a frame plus header
    assert stored_bytes_per_frame(a) == pytest.approx(per_file)
    assert stored_bytes_per_frame(snd) == pytest.approx(2 * per_file)
    assert file_paths(SegmentedSound([a, a])) == [paths[0]]


def test_timing_rate_uses_stored_bytes_when_known():
    t = ReadTiming("serial", 1.0, 100, 800, 300, (0.001, 0.002, 0.003))
    assert t.median == pytest.approx(0.002)
    assert t.rate == pytest.approx(300 / 1e6 / 0.002)
    unknown = ReadTiming("serial", 1.0, 100, 800, None, (0.002,))
    assert unknown.rate == pytest.approx(800 / 1e6 / 0.002)
    assert "MB/s out" in Benchmark.format_timing(unknown)


# --- command line ----------------------------------------------------------


def test_command_prints_a_row_per_length_and_writes_nothing(long_wav, capsys):
    before = sorted(long_wav.parent.iterdir())
    args = ["benchmark", str(long_wav), "--seconds", "0.5", "1", "--repeats", "2"]
    assert main([*args, "--seed", "4", "--threads", "2", "3", "--chunk-kib", "4"]) == 0
    out = capsys.readouterr().out
    assert str(long_wav) in out and "seed 4" in out
    assert "PCM_16" in out and "read as float32" in out
    words = " ".join(out.split())
    assert "chunks of 4 KiB decoded by 2, 3 threads" in words
    rows = [line for line in out.splitlines() if " s  " in line and "MB" in line]
    assert [r.split()[4] for r in rows] == ["serial", "2", "3"] * 2
    assert "0.5 s" in rows[0] and " 1 s" in rows[3]
    assert sorted(long_wav.parent.iterdir()) == before


def test_command_reports_problems_without_a_traceback(long_wav, tmp_path, capsys):
    assert main(["benchmark", str(long_wav), "--seconds", "60"]) == 1
    assert "too short" in capsys.readouterr().err
    assert main(["benchmark", str(tmp_path / "missing.wav")]) == 1
    assert "missing.wav" in capsys.readouterr().err
    args = ["benchmark", str(long_wav), "--seconds", "1", "--max-output-mb", "0.001"]
    assert main(args) == 1
    assert "limit" in capsys.readouterr().err
