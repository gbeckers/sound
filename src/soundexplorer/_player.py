"""Playing a stretch of a Sound through the default audio output.

:class:`Feed` turns frames of one channel, or of two for stereo, into the
16-bit samples that are played, reading no more than is asked for, so that a
stretch of hours starts as quickly as one of seconds. On the way it can keep only a band of
frequencies, make them louder, and stretch them in time. :class:`Player`
hands the samples to the audio device bit by bit and knows which frame is
being heard.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence

import numpy as np
from PySide6.QtCore import QIODevice, QObject, QTimer, Signal
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices

from sound import Sound

# Hz over which the filter goes from passing to stopping, where the length
# that this takes is not more than _MOST_TAPS.
_TRANSITION = 120.0
_MOST_TAPS = 16383


def band_filter(samplerate: float, low: float, high: float) -> np.ndarray:
    """A filter that passes ``low`` to ``high`` Hz, to convolve a sound with.

    It is symmetric and of odd length, so it delays by half its length less a
    half; what it stops is some 70 dB down.
    """
    ntaps = min(_MOST_TAPS, math.ceil(5.5 * samplerate / _TRANSITION)) | 1
    n = np.arange(ntaps) - ntaps // 2
    fl = min(max(low / samplerate, 0.0), 0.5)
    fh = min(max(high / samplerate, 0.0), 0.5)
    taps = 2 * fh * np.sinc(2 * fh * n) - 2 * fl * np.sinc(2 * fl * n)
    return taps * np.blackman(ntaps)


def _filtered(samples: np.ndarray, taps: np.ndarray) -> np.ndarray:
    """``samples`` through ``taps``, less the ends that lack what is around.

    The samples are frames by channels; each channel is filtered by itself.
    """
    size = 1 << (len(samples) - 1).bit_length()
    spectrum = np.fft.rfft(samples, size, axis=0)
    spectrum *= np.fft.rfft(taps, size)[:, np.newaxis]
    return np.fft.irfft(spectrum, size, axis=0)[len(taps) - 1 : len(samples)]


class Feed:
    """Frames ``[start, stop)`` of ``sound`` as 16-bit samples.

    ``channels`` is the channel that is heard, or two of them for stereo: the
    left one and the right one.

    Gaps in the recording are left out: what comes after a gap follows
    directly on what came before it.

    Attributes that may be changed while reading, for what is read from then:

    channels :
        The channels that are heard, as a tuple of one or of two.
    band :
        ``(low, high)`` in Hz to hear only those frequencies, or ``None``.
    gain :
        Decibels by which it is made louder. What then exceeds the full
        scale is cut off.

    :attr:`ratio`, to be set before reading, is the number of frames that go
    into one sample: 1 plays the frames as they are, and another number has
    them made by drawing lines between frames, which is rough but enough to
    play at a rate that the device does not have. :attr:`outputs`, also to
    be set before reading, is the number of channels of the device, 1 or 2,
    and so the number of samples that are given for each moment. One channel
    on a device with two is heard on both sides, and two channels on a device
    with one are heard as their mean.
    """

    def __init__(
        self,
        sound: Sound,
        start: int,
        stop: int,
        channels: int | Sequence[int] = 0,
        *,
        band: tuple[float, float] | None = None,
        gain: float = 0.0,
    ) -> None:
        self.sound = sound
        self.channels = (channels,) if isinstance(channels, int) else tuple(channels)
        self.gain = gain
        self.ratio = 1.0
        self.outputs = 1
        #: The recorded stretches that are played, as (first frame, end).
        self.pieces: list[tuple[int, int]] = []
        # The recorded stretch that each piece is part of.
        self._around: list[tuple[int, int]] = []
        for extent in sound.coverage:
            a, b = max(extent.start, start), min(extent.stop, stop)
            if b > a:
                self.pieces.append((a, b))
                self._around.append((extent.start, extent.stop))
        #: Frames to play in all.
        self.total = sum(b - a for a, b in self.pieces)
        #: Samples given so far.
        self.position = 0
        # Samples come as fractions of the full scale, or as integers.
        if sound.dtype.kind in "iu":
            self._unit = 1.0 / (np.iinfo(sound.dtype).max + 1.0)
        else:
            self._unit = 1.0
        self._band: tuple[float, float] | None = None
        self._taps: np.ndarray | None = None
        self.band = band

    @property
    def band(self) -> tuple[float, float] | None:
        return self._band

    @band.setter
    def band(self, band: tuple[float, float] | None) -> None:
        self._band = band
        self._taps = None
        if band is not None:
            self._taps = band_filter(self.sound.samplerate, *band)

    @property
    def length(self) -> int:
        """Samples to give in all, for each channel of the device."""
        return math.floor(self.total / self.ratio)

    def frame_at(self, played: float) -> float:
        """The frame of the sound that is heard after ``played`` samples."""
        played = max(played, 0.0) * self.ratio
        for a, b in self.pieces:
            if played < b - a:
                return a + played
            played -= b - a
        return float(self.pieces[-1][1]) if self.pieces else 0.0

    def _frames(self, first: int, last: int) -> np.ndarray:
        """Played frames ``[first, last)``, counted without the gaps, filtered.

        They are frames by the channels that are heard.
        """
        taps = self._taps
        half = 0 if taps is None else len(taps) // 2
        blocks = []
        for (a, b), (begin, end) in zip(self.pieces, self._around, strict=True):
            lo, hi = a + max(first, 0), min(a + last, b)
            first, last = first - (b - a), last - (b - a)
            if hi <= lo:
                continue
            # With what is around it, as far as that was recorded.
            read_lo, read_hi = max(lo - half, begin), min(hi + half, end)
            block = self.sound.read_frames(
                read_lo, read_hi - read_lo, list(self.channels)
            )
            block = block.astype(np.float64) * self._unit
            if taps is not None:
                missing = (read_lo - (lo - half), hi + half - read_hi)
                block = _filtered(np.pad(block, (missing, (0, 0))), taps)
            blocks.append(block)
        if not blocks:
            return np.zeros((0, len(self.channels)))
        return np.concatenate(blocks)

    def read(self, count: int) -> bytes:
        """The next ``count`` samples, or as many as are left.

        With two :attr:`outputs` there are two for each: left, then right.
        """
        count = min(count, self.length - self.position)
        if count <= 0:
            return b""
        at = (self.position + np.arange(count)) * self.ratio
        first = math.floor(at[0])
        last = min(math.floor(at[-1]) + 2, self.total)
        frames = self._frames(first, last)
        if self.ratio != 1.0:
            known = np.arange(len(frames))
            frames = np.stack(
                [np.interp(at - first, known, one) for one in frames.T], axis=1
            )
        self.position += count
        frames = frames[:count]
        if frames.shape[1] != self.outputs:
            together = frames.mean(axis=1, keepdims=True)
            frames = np.repeat(together, self.outputs, axis=1)
        samples = np.rint(frames * (32768.0 * 10.0 ** (self.gain / 20.0)))
        return np.clip(samples, -32768, 32767).astype("<i2").tobytes()


class Player(QObject):
    """Plays a :class:`Feed`; one at a time.

    :attr:`changed` is emitted when playing starts, pauses, goes on or ends,
    and :attr:`moved` many times a second while something is heard.
    """

    changed = Signal()
    moved = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        #: Loudness from 0 to 1 of what is played next.
        self.volume = 1.0
        #: Why playing did not start or stopped, if it went wrong.
        self.error = ""
        self.feed: Feed | None = None
        self.paused = False
        self._sink: QAudioSink | None = None
        self._device: QIODevice | None = None  # takes the samples for the sink
        self._rate = 1
        self._pending = b""
        self._fed_at: float | None = None  # when the last samples were handed over
        self._timer = QTimer(self)
        self._timer.setInterval(20)
        self._timer.timeout.connect(self._tick)

    @property
    def active(self) -> bool:
        """Whether something is playing or paused."""
        return self.feed is not None

    @property
    def frame(self) -> float | None:
        """The frame of the sound that is heard now; ``None`` if none is."""
        if self.feed is None or self._sink is None:
            return None
        played = self._sink.processedUSecs() * self._rate / 1e6
        return self.feed.frame_at(min(played, self.feed.length))

    def play(self, feed: Feed, speed: float = 1.0) -> bool:
        """Play ``feed`` from its beginning; returns whether that started.

        ``speed`` is how many times as fast as it was recorded: half the
        speed takes twice as long and sounds an octave lower.
        """
        self.stop()
        self.error = ""

        output = QMediaDevices.defaultAudioOutput()

        def at(rate: int) -> QAudioFormat | None:
            # With two channels if the device has them, so that what is
            # played can go from one channel to two and back on the way.
            for outputs in (2, 1):
                wanted = QAudioFormat()
                wanted.setSampleRate(rate)
                wanted.setChannelCount(outputs)
                wanted.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                if output.isFormatSupported(wanted):
                    return wanted
            return None

        # At the rate that gives the speed if the device has it, and else at
        # a rate that it has, with samples made for it.
        rate = round(feed.sound.samplerate * speed)
        feed.ratio = 1.0
        if not output.isNull() and at(rate) is None:
            rate = output.preferredFormat().sampleRate() or 48000
            feed.ratio = feed.sound.samplerate * speed / rate
        wanted = None if output.isNull() else at(rate)
        if output.isNull():
            self.error = "There is no audio output to play on."
        elif wanted is None:
            self.error = (
                f"The audio output, {output.description()}, cannot play at "
                f"{rate} samples per second."
            )
        elif feed.length == 0:
            self.error = "Nothing was recorded in what is to be played."
        if self.error or wanted is None:
            self.changed.emit()
            return False
        feed.outputs = wanted.channelCount()
        self._sink = QAudioSink(output, wanted, self)
        self._sink.setVolume(self.volume)
        self._device = self._sink.start()
        self._rate = rate
        self.feed = feed
        self.paused = False
        self._pending = b""
        self._fed_at = None
        self._timer.start()
        self._tick()
        self.changed.emit()
        return True

    def pause(self) -> None:
        if self.active and not self.paused and self._sink is not None:
            self._sink.suspend()
            self._timer.stop()
            self.paused = True
            self.changed.emit()

    def resume(self) -> None:
        if self.active and self.paused and self._sink is not None:
            self._sink.resume()
            self._timer.start()
            self.paused = False
            self.changed.emit()

    def stop(self) -> None:
        if self._sink is None:
            return
        self._timer.stop()
        self._sink.stop()
        self._sink.deleteLater()
        self._sink = self._device = self.feed = None
        self.paused = False
        self.changed.emit()

    def _tick(self) -> None:
        feed, sink, device = self.feed, self._sink, self._device
        if feed is None or sink is None or device is None:
            return
        try:
            if not self._pending and feed.position < feed.length:
                self._pending = feed.read(sink.bytesFree() // (2 * feed.outputs))
        except Exception as e:  # anything a broken file can throw
            self.stop()
            self.error = str(e)
            self.changed.emit()
            return
        if self._pending:
            written = device.write(self._pending)
            self._pending = self._pending[max(written, 0) :]
        if not self._pending and feed.position >= feed.length:
            # All is handed over: it ends when all of it has been heard, or,
            # should the device not tell, a little after it must have been.
            now = time.monotonic()
            if self._fed_at is None:
                self._fed_at = now
            heard = sink.processedUSecs() * self._rate / 1e6 >= feed.length
            idle = sink.state() == QAudio.State.IdleState
            if heard or idle or now - self._fed_at > 2.0:
                self.stop()
                return
        self.moved.emit()
