"""Fixed-grid spectra compared to direct sums and known signals."""

import cmath
import math

import numpy as np
import pytest
from test_sound_base import ArraySound

from sound import (
    AudioFile,
    Channel,
    Extent,
    SegmentedSound,
    Silence,
    Spectrogram,
    SpectrogramBlock,
    SpectrogramGrid,
)


def direct_dft(samples, m):
    """Literal unscaled Fourier sum, with a periodic Hann of physical length L."""
    length = len(samples)
    return np.array(
        [
            sum(
                x
                * (0.5 - 0.5 * math.cos(2 * math.pi * n / length))
                * cmath.exp(-2j * math.pi * n * k / m)
                for n, x in enumerate(samples)
            )
            for k in range(m // 2 + 1)
        ]
    )


@pytest.mark.parametrize("length", [7, 8])
@pytest.mark.parametrize("padding", [1, 2, 3])
@pytest.mark.parametrize("remove_mean", [False, True])
def test_direct_sums_with_gaps_and_boundaries(length, padding, remove_mean):
    samples = np.linspace(-1.5, 1.5, 24) ** 3
    extents = [Extent(0, 5), Extent(6, 12), Extent(18, 24)]
    snd = ArraySound(samples[:, None], coverage=extents, fill=91)
    spec = Spectrogram(
        snd,
        window_frames=length,
        hop_frames=2,
        padding=padding,
        remove_mean=remove_mean,
    )
    block = spec.read_frames(channels=0)
    m = length * padding
    assert isinstance(block, SpectrogramBlock)
    assert block.coefficients.shape == (12, m // 2 + 1)
    assert block.coefficients.dtype == np.complex128
    power = block.power
    assert power.dtype == np.float64
    np.testing.assert_allclose(block.frequencies, np.arange(m // 2 + 1) * 48000 / m)
    for i, centre in enumerate(np.arange(0, 24, 2) + (length % 2) / 2):
        start = int(centre - length / 2)
        assert block.centres[i] == centre and block.starts[i] == start
        extent = next((e for e in extents if e.start <= centre < e.stop), None)
        if extent is None:
            assert not block.valid[i] and not block.partial[i]
            assert np.isnan(block.coefficients[i]).all() and np.isnan(power[i]).all()
            continue
        lo, hi = max(start, extent.start), min(start + length, extent.stop)
        assert block.valid[i] and block.partial[i] == (hi - lo < length)
        y = np.zeros(length)
        values = samples[lo:hi]
        y[lo - start : hi - start] = values - (values.mean() if remove_mean else 0)
        expected = direct_dft(y, m)
        np.testing.assert_allclose(block.coefficients[i], expected, atol=1e-13)
        factors = np.array(
            [1 if k == 0 or 2 * k == m else 2 for k in range(len(expected))]
        )
        np.testing.assert_allclose(
            power[i], (factors * abs(expected) / (length / 2)) ** 2, atol=1e-13
        )


def test_tones_dc_nyquist_and_impulse_phase():
    n = np.arange(16)
    values = np.column_stack(
        (
            np.full(16, 2.0),
            0.75 * np.cos(2 * np.pi * 3 * n / 16),
            (-1.0) ** n,
            (n == 3).astype(float),
        )
    )
    snd = ArraySound(values)

    def spectrum(padding):
        return Spectrogram(snd, window_frames=16, padding=padding).read_frames(8, 1)

    plain, padded = spectrum(1), spectrum(4)
    assert plain.power[0, 0, 0] == pytest.approx(4.0)
    assert plain.power[0, 3, 1] == pytest.approx(0.75**2)
    assert plain.power[0, 8, 2] == pytest.approx(1.0)
    assert plain.coefficients[0, 2, 3] == pytest.approx(
        math.sin(3 * math.pi / 16) ** 2 * cmath.exp(-2j * math.pi * 2 * 3 / 16)
    )
    np.testing.assert_allclose(
        plain.coefficients, padded.coefficients[:, ::4], atol=1e-14
    )
    np.testing.assert_allclose(plain.power, padded.power[:, ::4], atol=1e-14)
    assert not padded.partial.any()


def test_defaults_and_half_frames():
    spec = Spectrogram(Silence(nframes=96000, samplerate=48000))
    assert spec.grid == SpectrogramGrid(48000, 480, 120, 480, "hann", False)
    block = spec.read_frames(48000, 48000, 0)
    assert block.power.shape == (400, 241)
    assert block.starts[0] == 47760
    assert block.centres[1] == 48120
    assert spec.read_frames(48000, 1).centres.tolist() == [48000]
    odd = Spectrogram(Silence(nframes=221, samplerate=44100))
    assert odd.read_frames().centres.tolist() == [0.5, 110.5, 220.5]
    assert odd.read_frames(110, 1).starts.tolist() == [-110]
    assert odd.read_frames(1, 109).coefficients.shape == (0, 221, 1)
    corrected = Spectrogram(Silence(nframes=1, samplerate=47998.7))
    assert corrected.read_frames().frequencies[-1] == pytest.approx(47998.7 / 2)
    # Halfway cases round to even for both duration and hop.
    grid = Spectrogram(Silence(nframes=0, samplerate=1000), window_ms=10.5).grid
    assert (grid.window_frames, grid.hop_frames) == (10, 2)


@pytest.mark.parametrize("size", [1, 3, 200])
def test_splits_and_iteration_preserve_grid_and_values(size):
    snd = ArraySound(
        np.arange(150).reshape(75, 2).astype(float),
        coverage=[Extent(1, 15), Extent(16, 17), Extent(32, 75)],
    )
    spec = Spectrogram(snd, window_frames=11, hop_frames=3, remove_mean=True)
    whole = spec.read_frames(2, 70, [1, 0, 1])
    blocks = list(spec.iter_blocks(size, 2, 72, [1, 0, 1]))
    assert all(0 < len(b.starts) <= size for b in blocks)
    split = [spec.read_frames(2, 17, [1, 0, 1]), spec.read_frames(19, 53, [1, 0, 1])]
    for parts in (blocks, split):
        for name in ("starts", "centres", "valid", "partial", "coefficients", "power"):
            combined = np.concatenate([getattr(b, name) for b in parts])
            np.testing.assert_allclose(combined, getattr(whole, name), atol=1e-13)
    assert not spec.read_frames(16, 1).centres.size


def test_segments_sequence_and_gap_isolation():
    data = np.arange(32, dtype=float)[:, None]

    def transform(source):
        return Spectrogram(source, window_frames=8, hop_frames=1).read_frames()

    a, b = ArraySound(data[:11]), ArraySound(data[11:])
    joined = transform(SegmentedSound([a, b]))
    np.testing.assert_array_equal(
        joined.coefficients, transform(ArraySound(data)).coefficients
    )
    recording = transform(SegmentedSound([a, b], [0, 12], fill=0))
    other = transform(SegmentedSound([a, ArraySound(-data[11:])], [0, 12]))
    np.testing.assert_array_equal(recording.coefficients[:11], other.coefficients[:11])
    assert not recording.valid[11]
    sequence = transform(SegmentedSound([a, b], [0, 25], kind="sequence"))
    assert sequence.valid.all() and not sequence.partial[17]
    assert (sequence.power[17] == 0).all()
    gap = transform(ArraySound(data, coverage=[]))
    assert not gap.valid.any() and not gap.partial.any() and np.isnan(gap.power).all()


@pytest.mark.parametrize("bits", [8, 16, 24, 32])
def test_native_pcm_matches_known_amplitudes_after_close(make_wav, bits):
    half = 2 ** (bits - 1)
    codes = np.array([-half, -1, 0, half // 2, half - 1, 0, -half // 2, 1])
    path = make_wav("pcm.wav", codes + (128 if bits == 8 else 0), bits=bits)
    for dtype in ("native", "auto"):
        with AudioFile(path, dtype=dtype) as snd:
            spec = Spectrogram(snd, window_frames=8)
            block = spec.read_frames(4, 1, 0)
            sparse = spec.read_rows([2], 0, return_samples=True)
        np.testing.assert_array_equal(sparse.samples[0], codes / half)
        np.testing.assert_array_equal(sparse.coefficients, block.coefficients)
        expected = direct_dft(codes / half, 8)
        np.testing.assert_allclose(block.coefficients[0], expected, atol=1e-14)
        assert np.isfinite(block.power).all()


def test_signed_calibration_units_and_selection():
    snd = ArraySound(
        np.arange(60, dtype=np.float32).reshape(20, 3),
        channels=[Channel("a", -2, "Pa"), "b", Channel("c", 0.5, "V")],
    )
    spec = Spectrogram(snd, window_frames=8)
    ordinary = spec.read_frames(channels=[2, 0, 2])
    physical = spec.read_frames(channels=[2, 0, 2], calibrated=True)
    assert ordinary.units == (None, None, None) and not ordinary.calibrated
    assert physical.channels == (2, 0, 2) and physical.calibrated
    assert physical.units == ("V", "Pa", "V")
    np.testing.assert_allclose(
        physical.coefficients, ordinary.coefficients * [0.5, -2, 0.5]
    )
    np.testing.assert_allclose(physical.power, ordinary.power * [0.25, 4, 0.25])
    single = next(spec.iter_blocks(3, channels=0, calibrated=True))
    assert single.channels == (0,) and single.units == ("Pa",)
    np.testing.assert_array_equal(single.coefficients, physical.coefficients[:3, :, 1])
    assert spec.read_frames(channels=[]).power.shape == (10, 5, 0)
    with pytest.raises(ValueError, match="channel 1"):
        spec.read_frames(0, 0, calibrated=True)
    with pytest.raises(ValueError, match="floating"):
        Spectrogram(ArraySound(np.ones((5, 1), dtype=np.int16))).read_frames(
            calibrated=True
        )


def test_block_reads_are_bounded_and_lazy():
    class Probe(Silence):
        def _read(self, start, stop, channels):
            reads.append((start, stop))
            return super()._read(start, stop, channels)

    reads = []
    spec = Spectrogram(Probe(nframes=10**12, samplerate=48000))
    blocks = spec.iter_blocks(3, start=120000)
    assert reads == []
    first = next(blocks)
    assert reads == [(119760, 120480)]
    assert first.centres.tolist() == [120000, 120120, 120240]
    assert next(blocks).centres[0] == 120360
    assert len(reads) == 2


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_samples_report_original_channel_and_window(value):
    samples = np.zeros((30, 3))
    samples[12, 2] = value
    spec = Spectrogram(ArraySound(samples), window_frames=8, hop_frames=2)
    assert np.isfinite(spec.read_frames(channels=1).power).all()
    with pytest.raises(ValueError, match="frame 12, channel 2, window starting at 6"):
        spec.read_frames(channels=[2, 1])


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"window_frames": 8, "window_ms": 1}, ValueError),
        ({"hop_frames": 1, "hop_fraction": 1}, ValueError),
        ({"window_ms": np.nan}, ValueError),
        ({"window_ms": True}, TypeError),
        ({"window_frames": 3}, ValueError),
        ({"window_frames": 4.0}, TypeError),
        ({"hop_fraction": 1.01}, ValueError),
        ({"hop_fraction": 0.00001}, ValueError),
        ({"hop_frames": 0}, ValueError),
        ({"hop_frames": 481}, ValueError),
        ({"padding": False}, TypeError),
        ({"padding": 0}, ValueError),
        ({"window": "hamming"}, ValueError),
        ({"remove_mean": 1}, TypeError),
    ],
)
def test_invalid_settings(kwargs, error):
    with pytest.raises(error):
        Spectrogram(Silence(nframes=0, samplerate=48000), **kwargs)


def test_empty_and_invalid_ranges():
    spec = Spectrogram(Silence(nframes=5, samplerate=48000))
    assert spec.read_frames(5, 0, 0).power.shape == (0, 241)
    assert list(spec.iter_blocks(4, 2, 2)) == []
    for start, count in [(-1, 1), (3, 3), (3, -1)]:
        with pytest.raises(ValueError):
            spec.read_frames(start, count)
        with pytest.raises(ValueError):
            list(spec.iter_blocks(1, start, start + count))
    with pytest.raises(ValueError):
        list(spec.iter_blocks(0, 5, 5))
    with pytest.raises(ValueError):
        list(spec.iter_blocks(1, 5, 5, channels=1))
    with pytest.raises(TypeError):
        spec.read_frames(count=True)
    with pytest.raises(TypeError):
        list(spec.iter_blocks(1.0))
    with pytest.raises(TypeError):
        spec.read_frames(calibrated=1)


@pytest.mark.parametrize("length", [7, 8])
@pytest.mark.parametrize("remove_mean", [False, True])
@pytest.mark.parametrize("channels", [None, 1, [1, 0, 1], []])
def test_sparse_rows_match_dense_and_preserve_samples(length, remove_mean, channels):
    data = np.arange(54, dtype=float).reshape(27, 2) + 1
    extents = [Extent(0, 6), Extent(7, 17), Extent(25, 27)]
    snd = ArraySound(data, coverage=extents, fill=91)
    spec = Spectrogram(
        snd, window_frames=length, hop_frames=2, padding=3, remove_mean=remove_mean
    )
    rows = np.array([13, 0, 5, 3, 5, 4, 8, 11], dtype=np.int32)
    dense = spec.read_frames(channels=channels)
    block = spec.read_rows(rows, channels, return_samples=True)
    assert dense.samples is None
    assert block.grid == dense.grid
    assert block.channels == dense.channels
    np.testing.assert_array_equal(block.frequencies, dense.frequencies)
    for name in ("starts", "centres", "valid", "partial"):
        np.testing.assert_array_equal(getattr(block, name), getattr(dense, name)[rows])
    np.testing.assert_allclose(block.coefficients, dense.coefficients[rows], atol=1e-12)
    np.testing.assert_allclose(block.power, dense.power[rows], atol=1e-12)
    expected = np.full((len(rows), length, 2), np.nan)
    for i, row in enumerate(rows):
        anchor = 2 * row
        for e in extents:
            if e.start <= anchor < e.stop:
                start = anchor - length // 2
                lo, hi = max(start, e.start), min(start + length, e.stop)
                expected[i, lo - start : hi - start] = data[lo:hi]
    if channels is not None:
        expected = expected[:, :, channels]
    assert block.samples.dtype == np.float64
    np.testing.assert_array_equal(block.samples, expected)
    spectra = spec.read_rows(iter(rows), channels)
    assert spectra.samples is None
    np.testing.assert_array_equal(spectra.coefficients, block.coefficients)


def test_sparse_calibration_before_mean_removal():
    data = np.arange(36, dtype=np.float32).reshape(12, 3)
    snd = ArraySound(
        data, channels=[Channel("x", -2, "Pa"), "y", Channel("z", 0.5, "V")]
    )
    spec = Spectrogram(snd, window_frames=8, hop_frames=2, remove_mean=True)
    block = spec.read_rows([2, 0], [2, 0], calibrated=True, return_samples=True)
    assert block.calibrated and block.units == ("V", "Pa")
    samples = data[:, [2, 0]] * [0.5, -2]
    np.testing.assert_array_equal(block.samples[0], samples[:8])
    assert np.isnan(block.samples[1, :4]).all()
    np.testing.assert_array_equal(block.samples[1, 4:], samples[:4])
    values = samples[:4, 1]
    expected = direct_dft(np.r_[np.zeros(4), values - values.mean()], 8)
    np.testing.assert_allclose(block.coefficients[1, :, 1], expected, atol=1e-13)
    with pytest.raises(ValueError, match="channel 1"):
        spec.read_rows([], calibrated=True)


def test_sparse_reads_skip_unrequested_audio_and_reuse_rows():
    reads = []

    class Probe(Silence):
        def _read(self, start, stop, channels):
            reads.append((start, stop))
            return super()._read(start, stop, channels)

    total = 10**12
    spec = Spectrogram(
        Probe(nframes=total, samplerate=48000), window_frames=8, hop_frames=2
    )
    last = total // 2 - 1
    with pytest.raises(ValueError, match="row"):
        spec.read_rows([0, last + 1])
    assert not reads
    block = spec.read_rows([last, 0, last], return_samples=True)
    assert sorted(reads) == [(0, 4), (total - 6, total)]
    assert block.starts.tolist() == [total - 6, -4, total - 6]
    assert np.isnan(block.samples[0, 6:]).all()
    assert (block.samples[0, :6] == 0).all()


def test_sparse_sequence_silence_and_recording_gap():
    for kind in ("recording", "sequence"):
        parts = [ArraySound(np.ones((4, 1))) for _ in range(2)]
        with SegmentedSound(parts, [0, 12], kind=kind) as snd:
            spec = Spectrogram(snd, window_frames=8, hop_frames=2)
            block = spec.read_rows([4], 0, return_samples=True)
            assert not block.partial[0]
            if kind == "sequence":
                assert block.valid[0] and (block.samples == 0).all()
                assert (block.power == 0).all()
            else:
                assert not block.valid[0] and np.isnan(block.samples).all()
                assert np.isnan(block.power).all()


def test_sparse_empty_and_invalid_rows():
    spec = Spectrogram(
        Silence(nframes=5, samplerate=48000), window_frames=5, hop_frames=2
    )
    block = spec.read_rows([], 0, return_samples=True)
    assert block.samples.shape == (0, 5) and block.coefficients.shape == (0, 3)
    assert spec.read_rows([2]).centres.tolist() == [4.5]
    for rows in (
        [True],
        [np.bool_(True)],
        [1.0],
        ["1"],
        "12",
        {1},
        {1: 2},
        1,
        np.empty((0, 2)),
    ):
        with pytest.raises(TypeError):
            spec.read_rows(rows)
    for rows in ([-1], [3], [2**80]):
        with pytest.raises(ValueError, match="row"):
            spec.read_rows(rows)
    with pytest.raises(TypeError):
        spec.read_rows([], return_samples=1)
    with pytest.raises(ValueError):
        spec.read_rows([], channels=1)


def test_sparse_nonfinite_only_in_requested_support():
    data = np.zeros((40, 2))
    data[12, 1] = np.nan
    spec = Spectrogram(ArraySound(data), window_frames=8, hop_frames=2)
    assert np.isfinite(spec.read_rows([0, 18]).power).all()
    assert np.isfinite(spec.read_rows([6], 0).power).all()
    with pytest.raises(ValueError, match="frame 12, channel 1, window starting at 8"):
        spec.read_rows([0, 6], [1, 0], return_samples=True)


@pytest.mark.parametrize("channels, axis", [(None, 2), ([0], 2), (0, None)])
def test_block_axes(channels, axis):
    spec = Spectrogram(ArraySound(np.ones((48, 2))), window_frames=16)
    block = spec.read_frames(channels=channels)
    assert (block.timeaxis, block.frequencyaxis, block.channelaxis) == (0, 1, axis)
    for array in (block.coefficients, block.power):
        assert array.shape[block.timeaxis] == len(block.centres)
        assert array.shape[block.frequencyaxis] == len(block.frequencies)
        if axis is None:
            assert array.ndim == 2
        else:
            assert array.shape[axis] == len(block.channels)
    with pytest.raises(AttributeError):
        block.timeaxis = 1
