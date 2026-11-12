"""The progressive spectrogram behind the browser; needs no Qt."""

import numpy as np
import pytest

from sound import AudioFile, SegmentedSound
from soundgui._scan import Scan, _spread


def tone(nframes, frequency, samplerate=48000, amplitude=0.5):
    t = np.arange(nframes) / samplerate
    return np.round(amplitude * 32768 * np.sin(2 * np.pi * frequency * t))


def test_spread_visits_everything_and_starts_in_the_middle():
    for n in (1, 2, 5, 8, 32, 37):
        order = _spread(n)
        assert sorted(order) == list(range(n))
        assert order[0] == n // 2
    # Every beginning is spread out: the first four of 32 are 8 apart.
    assert sorted(_spread(32)[:4]) == [0, 8, 16, 24]


def test_zoomed_in_it_is_an_exact_spectrogram(make_wav):
    with AudioFile(make_wav("tone.wav", tone(96000, 3000))) as sound:
        scan = Scan(sound, 0, sound.nframes, 100)
        assert scan.exact
        assert scan.nwindows == 2  # 960 frames per column, hop 512
        assert scan.run()
        snap = scan.snapshot()
    assert snap.done and snap.progress == 1.0
    assert (snap.count == 2).all() and snap.visited.all()
    bin_hz = 48000 / 1024
    assert np.allclose(snap.mean.argmax(axis=1) * bin_hz, 3000, atol=bin_hz)
    # A sine of amplitude 0.5 has power 0.25, spread over the bins near it.
    inner = slice(2, -2)  # windows at the ends are padded with silence
    assert np.allclose(snap.mean[inner].sum(axis=1), 0.25 * 1.5, rtol=0.02)
    assert np.allclose(snap.high[inner], 0.5, atol=0.01)
    assert np.allclose(snap.low[inner], -0.5, atol=0.01)


def test_zero_padding_adds_bins_and_keeps_levels(make_wav):
    with AudioFile(make_wav("tone.wav", tone(96000, 3000))) as sound:
        plain = Scan(sound, 0, sound.nframes, 100)
        padded = Scan(sound, 0, sound.nframes, 100, padding=4)
        assert plain.run() and padded.run()
        plain, padded = plain.snapshot(), padded.snapshot()
    assert padded.mean.shape == (100, 2049)
    bin_hz = 48000 / 4096
    assert np.allclose(padded.mean.argmax(axis=1) * bin_hz, 3000, atol=bin_hz)
    # The peak is as high or a little higher, being drawn more finely.
    ratio = padded.mean[2:-2].max(axis=1) / plain.mean[2:-2].max(axis=1)
    assert ((ratio >= 0.999) & (ratio < 1.5)).all()


def test_zoomed_out_it_samples(make_wav):
    samples = np.concatenate([np.zeros(100_000), tone(100_000, 6000)])
    with AudioFile(make_wav("late.wav", samples)) as sound:
        scan = Scan(sound, 0, sound.nframes, 50, nfft=64, max_windows=4)
        assert not scan.exact
        assert scan.nwindows == 4
        assert scan.run()
        snap = scan.snapshot()
        again = Scan(sound, 0, sound.nframes, 50, nfft=64, max_windows=4)
        again.run()
    assert (snap.count == 4).all()
    quiet, loud = snap.mean[:24].sum(axis=1), snap.mean[26:].sum(axis=1)
    assert quiet.max() < 1e-9 < 0.2 < loud.min()
    assert (snap.peak >= snap.mean).all()
    assert np.array_equal(again.snapshot().mean, snap.mean)  # same seed, same jitter


def test_first_round_gives_every_column_one_window(make_wav):
    with AudioFile(make_wav("tone.wav", tone(200_000, 1000))) as sound:
        scan = Scan(sound, 0, sound.nframes, 40, nfft=64, max_windows=4)
        calls = iter(range(10**6))
        # 40 columns are one chunk: stop when asked the second time.
        assert not scan.run(lambda: next(calls) >= 1)
        snap = scan.snapshot()
    assert scan.first_round_done and not snap.done
    assert (snap.count == 1).all()
    assert snap.progress == 0.25


def test_stopping_at_once_reads_nothing(make_wav):
    with AudioFile(make_wav("tone.wav", tone(20_000, 1000))) as sound:
        scan = Scan(sound, 0, sound.nframes, 40)
        assert not scan.run(lambda: True)
        assert not scan.snapshot().visited.any()


def test_gaps_hold_no_data(make_wav):
    a = AudioFile(make_wav("a.wav", tone(48000, 1000)))
    b = AudioFile(make_wav("b.wav", tone(48000, 1000)))
    with SegmentedSound([a, b], [0, 96000]) as sound:
        scan = Scan(sound, 0, sound.nframes, 30)
        assert scan.run()
        snap = scan.snapshot()
    assert snap.visited.all()
    assert (snap.count[:10] > 0).all() and (snap.count[20:] > 0).all()
    assert (snap.count[11:19] == 0).all()
    assert (snap.mean[11:19] == 0).all()


def test_a_part_of_one_channel(make_wav):
    left, right = tone(48000, 2000), tone(48000, 9000)
    path = make_wav("stereo.wav", np.stack([left, right], axis=1))
    with AudioFile(path) as sound:
        scan = Scan(sound, 12000.5, 24000.25, 16, channel=1, nfft=256)
        scan.run()
        snap = scan.snapshot()
    assert np.allclose(snap.mean.argmax(axis=1) * 48000 / 256, 9000, atol=200)


def test_a_view_outside_the_sound_is_refused(make_wav):
    with AudioFile(make_wav("tone.wav", tone(1000, 100))) as sound:
        with pytest.raises(ValueError):
            Scan(sound, 0, 2000, 10)
        with pytest.raises(ValueError):
            Scan(sound, 500, 500, 10)
