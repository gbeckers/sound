"""What is played of a sound; the audio device itself is not needed."""

import numpy as np
import pytest

pytest.importorskip("PySide6.QtMultimedia")

from sound import AudioFile, SegmentedSound
from soundexplorer._player import Feed, band_filter


def samples(data):
    return np.frombuffer(data, dtype="<i2")


def test_feed_gives_the_frames_asked_for_bit_by_bit(make_wav):
    ramp = np.arange(-500, 500)
    with AudioFile(make_wav("ramp.wav", np.stack([ramp, -ramp], axis=1))) as sound:
        feed = Feed(sound, 100, 400)
        assert feed.total == feed.length == 300
        assert (samples(feed.read(120)) == ramp[100:220]).all()
        assert feed.position == 120
        feed.channels = (1,)  # heard from here on
        assert (samples(feed.read(1000)) == -ramp[220:400]).all()
        assert feed.read(10) == b""
        assert feed.frame_at(0) == 100 and feed.frame_at(150) == 250
        assert feed.frame_at(1e9) == 400


def test_feed_gives_two_channels_for_stereo(make_wav):
    ramp = np.arange(-500, 500)
    data = np.stack([ramp, -ramp, ramp * 2], axis=1)
    with AudioFile(make_wav("ramp.wav", data)) as sound:
        feed = Feed(sound, 100, 400, (2, 1))
        feed.outputs = 2
        assert feed.length == 300
        heard = samples(feed.read(120)).reshape(-1, 2)  # left, right, left, ...
        assert (heard[:, 0] == 2 * ramp[100:220]).all()
        assert (heard[:, 1] == -ramp[100:220]).all()
        assert feed.position == 120 and feed.frame_at(120) == 220
        feed.channels = (0,)  # one channel is heard on both sides
        heard = samples(feed.read(80)).reshape(-1, 2)
        assert (heard[:, 0] == ramp[220:300]).all()
        assert (heard[:, 1] == ramp[220:300]).all()
        # A device with one channel gets the mean of the two.
        feed.channels, feed.outputs = (0, 2), 1
        assert (samples(feed.read(1000)) == np.rint(1.5 * ramp[300:400])).all()
        # Made for another rate, each channel by itself.
        feed = Feed(sound, 100, 200, (0, 1))
        feed.outputs, feed.ratio = 2, 0.5
        heard = samples(feed.read(1000)).reshape(-1, 2)
        assert len(heard) == 200
        assert heard[:4, 0].tolist() == [-400, -400, -399, -398]
        assert (heard[:, 1] == -heard[:, 0]).all()


def test_feed_filters_each_channel_by_itself(make_wav):
    soft, loud = tone(48000, 3000, 1000), tone(48000, 12000, 20000)
    data = np.round(np.stack([soft + loud, loud], axis=1))
    with AudioFile(make_wav("two.wav", data)) as sound:
        feed = Feed(sound, 12000, 36000, (0, 1), band=(2000, 4000))
        feed.outputs = 2
        heard = samples(b"".join(feed.read(n) for n in (5000, 99999)))
        heard = heard.reshape(-1, 2)
        assert len(heard) == 24000
        assert np.abs(heard[:, 0] - soft[12000:36000]).max() <= 3
        assert np.abs(heard[:, 1]).max() <= 8


def test_feed_leaves_gaps_out(make_wav):
    a = AudioFile(make_wav("a.wav", np.full(1000, 7)))
    b = AudioFile(make_wav("b.wav", np.full(1000, 9)))
    with SegmentedSound([a, b], [0, 5000]) as sound:
        feed = Feed(sound, 900, 5200)
        assert feed.pieces == [(900, 1000), (5000, 5200)]
        assert feed.total == 300
        heard = samples(feed.read(150) + feed.read(150))
        assert (heard == [7] * 100 + [9] * 200).all()
        assert feed.frame_at(99) == 999 and feed.frame_at(100) == 5000
        assert Feed(sound, 2000, 3000).total == 0


def test_feed_brings_other_sample_types_to_16_bits(make_wav):
    wave = np.array([0.0, 0.5, -1.0, 1.0, 3.0], dtype=np.float32)
    with AudioFile(make_wav("float.wav", wave, bits=32, floating=True)) as sound:
        heard = samples(Feed(sound, 0, 5).read(5))
    assert heard.tolist() == [0, 16384, -32768, 32767, 32767]


def tone(nframes, frequency, amplitude):
    return amplitude * np.sin(2 * np.pi * frequency * np.arange(nframes) / 48000)


def test_feed_keeps_only_a_band_and_does_not_shift_it(make_wav):
    soft, loud = tone(48000, 3000, 1000), tone(48000, 12000, 20000)
    with AudioFile(make_wav("two.wav", np.round(soft + loud))) as sound:
        feed = Feed(sound, 12000, 36000, band=(2000, 4000))
        assert len(band_filter(48000, 2000, 4000)) == 2201
        # In bits, as it is played: every bit has what is around it.
        heard = samples(b"".join(feed.read(n) for n in (5000, 1, 7000, 99999)))
        assert len(heard) == 12000 + 1 + 11999
        assert np.abs(heard - soft[12000:36000]).max() <= 3  # of 1000
        # The band begins and ends within some 120 Hz.
        feed = Feed(sound, 12000, 36000, band=(3200, 11800))
        assert np.abs(samples(feed.read(24000))).max() <= 8
        # Changed on the way, and with all frequencies again.
        feed.band = (11000, 24000)
        feed.position = 0
        assert np.abs(samples(feed.read(24000)) - loud[12000:36000]).max() <= 30
        feed.band = None
        feed.position = 0
        assert (samples(feed.read(24000)) == np.round(soft + loud)[12000:36000]).all()


def test_feed_filters_up_to_the_edges_of_what_was_recorded(make_wav):
    a = AudioFile(make_wav("a.wav", np.round(tone(4000, 3000, 1000))))
    b = AudioFile(make_wav("b.wav", np.round(tone(4000, 3000, 1000))))
    with SegmentedSound([a, b], [0, 9000]) as sound:
        feed = Feed(sound, 0, 13000, band=(2000, 4000))
        heard = samples(feed.read(99999))
    assert len(heard) == 8000
    assert np.abs(heard).max() < 1200  # no bang where the gap was
    assert np.abs(heard[2000:2500] - tone(4000, 3000, 1000)[2000:2500]).max() <= 3


def test_feed_gain_and_what_it_cuts_off(make_wav):
    with AudioFile(make_wav("ramp.wav", np.arange(-500, 500) * 20)) as sound:
        feed = Feed(sound, 0, 1000, gain=20)
        loud = samples(feed.read(500))
        assert loud[0] == -32768 and loud[-1] == -200
        feed.gain = -20
        assert samples(feed.read(500)).tolist()[:3] == [0, 2, 4]


def test_feed_makes_samples_for_another_rate(make_wav):
    with AudioFile(make_wav("ramp.wav", np.arange(0, 1000) * 10)) as sound:
        feed = Feed(sound, 100, 200)
        feed.ratio = 0.25  # four samples from each frame
        assert feed.length == 400
        heard = samples(feed.read(150) + feed.read(1000))
        assert len(heard) == 400
        assert heard[:6].tolist() == [1000, 1002, 1005, 1008, 1010, 1012]
        assert feed.frame_at(200) == 150
        feed = Feed(sound, 100, 200)
        feed.ratio = 2.5
        assert samples(feed.read(1000)).tolist()[:4] == [1000, 1025, 1050, 1075]
        assert feed.length == 40
