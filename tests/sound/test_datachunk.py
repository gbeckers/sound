"""Reading uncompressed WAVE af through AudioFile.

Ported from the tests for the former ``DataChunk`` class. Samples are read
with ``dtype="native"`` so values can be compared exactly. Where the old reader
silently clamped a request to what the file holds, a :class:`~sound.Sound` now
raises; those tests assert the new behaviour.
"""

import itertools
import struct
import uuid

import numpy as np
import pytest

from sound import AudioFile

_counter = itertools.count()


@pytest.fixture(autouse=True)
def _directory(tmp_path):
    """Give ``_open`` a per-test directory to write its WAVE files into."""
    _open.directory = tmp_path


# ---------------------------------------------------------------------------
# WAVE file builders
# ---------------------------------------------------------------------------


def _make_fmt_pcm(nchannels: int, samplerate: int, nbitspersample: int) -> bytes:
    """PCMWAVEFORMAT fmt chunk: body 16 bytes, total chunk 24 bytes."""
    bps = (nbitspersample + 7) // 8
    blocksize = nchannels * bps
    body = struct.pack(
        "<HHIIHH",
        1,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
    )
    return struct.pack("<4sI", b"fmt ", len(body)) + body


def _make_fmt_float(nchannels: int, samplerate: int, nbitspersample: int) -> bytes:
    """WAVEFORMATEX fmt chunk for IEEE float: body 18 bytes, total chunk 26 bytes."""
    bps = nbitspersample // 8
    blocksize = nchannels * bps
    body = struct.pack(
        "<HHIIHHH",
        3,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
        0,
    )
    return struct.pack("<4sI", b"fmt ", len(body)) + body


def _make_fmt_extensible_pcm(
    nchannels: int, samplerate: int, nbitspersample: int
) -> bytes:
    """WAVEFORMATEXTENSIBLE fmt chunk for PCM: body 40 bytes, total chunk 48 bytes."""
    bps = (nbitspersample + 7) // 8
    blocksize = nchannels * bps
    subformat = uuid.UUID("00000001-0000-0010-8000-00aa00389b71")
    body = struct.pack(
        "<HHIIHHHHI16s",
        0xFFFE,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        nbitspersample,
        22,  # cbSize
        nbitspersample,  # validbitspersample
        0,  # channelmask
        subformat.bytes_le,
    )
    return struct.pack("<4sI", b"fmt ", len(body)) + body


def _make_wave(fmt_chunk: bytes, data_body: bytes) -> bytes:
    data_chunk = struct.pack("<4sI", b"data", len(data_body)) + data_body
    body = fmt_chunk + data_chunk
    return struct.pack("<4sI4s", b"RIFF", len(body), b"WAVE") + body


def _open(wave_bytes: bytes) -> AudioFile:
    """Write WAVE bytes to a file and open it, returning samples as stored."""
    path = _open.directory / f"{next(_counter)}.wav"
    path.write_bytes(wave_bytes)
    return AudioFile(path, dtype="native")


def _pack_int24_le(values) -> bytes:
    """Pack a sequence of int32 values as 3-byte little-endian."""
    arr = np.asarray(values, dtype="<i4")
    return arr.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()


# ---------------------------------------------------------------------------
# read_frames — format coverage
# ---------------------------------------------------------------------------


class TestReadFramesFormats:
    def test_pcm16_mono(self):
        samples = np.arange(8, dtype="<i2")
        wave = _make_wave(_make_fmt_pcm(1, 44100, 16), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        assert result.shape == (8, 1)
        assert result.dtype == np.dtype("<i2")
        np.testing.assert_array_equal(result[:, 0], samples)

    def test_pcm16_stereo(self):
        # interleaved: [L0,R0, L1,R1, ...]
        samples = np.arange(16, dtype="<i2")
        wave = _make_wave(_make_fmt_pcm(2, 44100, 16), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        assert result.shape == (8, 2)
        np.testing.assert_array_equal(result[:, 0], samples[0::2])  # left
        np.testing.assert_array_equal(result[:, 1], samples[1::2])  # right

    def test_pcm8(self):
        samples = np.arange(8, dtype=np.uint8)
        wave = _make_wave(_make_fmt_pcm(1, 44100, 8), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        assert result.dtype == np.dtype("<u1")
        np.testing.assert_array_equal(result[:, 0], samples)

    def test_pcm32(self):
        samples = np.arange(-4, 4, dtype="<i4")
        wave = _make_wave(_make_fmt_pcm(1, 44100, 32), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        assert result.dtype == np.dtype("<i4")
        np.testing.assert_array_equal(result[:, 0], samples)

    def test_pcm24_positive(self):
        values = [0, 1, 127, 256, 8388607]  # 8388607 = 2^23 - 1 (max)
        wave = _make_wave(_make_fmt_pcm(1, 44100, 24), _pack_int24_le(values))
        af = _open(wave)
        result = af.read_frames(0, len(values))
        assert result.dtype == np.dtype("<i4")
        np.testing.assert_array_equal(result[:, 0], values)

    def test_pcm24_negative(self):
        values = [-1, -128, -8388608]  # -8388608 = -2^23 (min)
        wave = _make_wave(_make_fmt_pcm(1, 44100, 24), _pack_int24_le(values))
        af = _open(wave)
        result = af.read_frames(0, len(values))
        np.testing.assert_array_equal(result[:, 0], values)

    def test_float32(self):
        samples = np.linspace(-1.0, 1.0, 8, dtype="<f4")
        wave = _make_wave(_make_fmt_float(1, 44100, 32), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        assert result.dtype == np.dtype("<f4")
        np.testing.assert_array_equal(result[:, 0], samples)

    def test_float64(self):
        samples = np.linspace(-1.0, 1.0, 8, dtype="<f8")
        wave = _make_wave(_make_fmt_float(1, 44100, 64), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        assert result.dtype == np.dtype("<f8")
        np.testing.assert_array_equal(result[:, 0], samples)

    def test_extensible_pcm16(self):
        samples = np.arange(8, dtype="<i2")
        wave = _make_wave(_make_fmt_extensible_pcm(1, 44100, 16), samples.tobytes())
        af = _open(wave)
        result = af.read_frames(0, 8)
        np.testing.assert_array_equal(result[:, 0], samples)


# ---------------------------------------------------------------------------
# read_frames — behaviour
# ---------------------------------------------------------------------------


class TestReadFramesBehaviour:
    def _pcm16_mono(self, n=16):
        samples = np.arange(n, dtype="<i2")
        wave = _make_wave(_make_fmt_pcm(1, 44100, 16), samples.tobytes())
        af = _open(wave)
        return samples, af

    def test_nframes(self):
        samples, af = self._pcm16_mono(20)
        assert af.nframes == 20

    def test_partial_read(self):
        samples, af = self._pcm16_mono(16)
        result = af.read_frames(4, 4)
        assert result.shape == (4, 1)
        np.testing.assert_array_equal(result[:, 0], samples[4:8])

    def test_count_past_the_end_raises(self):
        samples, af = self._pcm16_mono(8)
        with pytest.raises(ValueError, match="outside"):
            af.read_frames(6, 100)

    def test_count_defaults_to_the_rest(self):
        samples, af = self._pcm16_mono(8)
        result = af.read_frames(6)
        assert result.shape == (2, 1)
        np.testing.assert_array_equal(result[:, 0], samples[6:8])

    def test_start_at_last_frame(self):
        samples, af = self._pcm16_mono(8)
        result = af.read_frames(7, 1)
        assert result.shape == (1, 1)
        np.testing.assert_array_equal(result[:, 0], samples[7:8])

    def test_start_out_of_range_raises(self):
        _, af = self._pcm16_mono(8)
        with pytest.raises(ValueError):
            af.read_frames(8, 1)

    def test_negative_start_raises(self):
        _, af = self._pcm16_mono(8)
        with pytest.raises(ValueError):
            af.read_frames(-1, 1)


# ---------------------------------------------------------------------------
# read_strided_frames
# ---------------------------------------------------------------------------


class TestReadStridedFrames:
    def _make(self, n=20, nchannels=1, dtype="<i2", fmt_fn=None):
        """Return (samples_2d, af) for a simple PCM16 file."""
        samples_flat = np.arange(n * nchannels, dtype=dtype)
        if fmt_fn is None:
            wave = _make_wave(
                _make_fmt_pcm(nchannels, 44100, 16), samples_flat.tobytes()
            )
        else:
            wave = _make_wave(fmt_fn(nchannels, 44100, 16), samples_flat.tobytes())
        af = _open(wave)
        return samples_flat.reshape(n, nchannels), af

    def _naive_strided(self, frames, start, window, hop, n_windows):
        """Reference implementation: build expected output frame by frame."""
        return np.array(
            [
                frames[start + i * hop : start + i * hop + window]
                for i in range(n_windows)
            ]
        )

    # --- overlapping (hop < window) ---

    def test_overlapping_shape(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(0, 6, 2)
        # n_windows = (20 - 6) // 2 + 1 = 8
        assert result.shape == (8, 6, 1)

    def test_overlapping_values(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(0, 6, 2, 8)
        expected = self._naive_strided(frames, 0, 6, 2, 8)
        np.testing.assert_array_equal(result, expected)

    def test_overlapping_with_start_offset(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(4, 4, 2, 5)
        expected = self._naive_strided(frames, 4, 4, 2, 5)
        np.testing.assert_array_equal(result, expected)

    # --- sparse (hop >= window) ---

    def test_sparse_shape(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(0, 3, 5)
        # n_windows = (20 - 3) // 5 + 1 = 4
        assert result.shape == (4, 3, 1)

    def test_sparse_values(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(0, 3, 5, 4)
        expected = self._naive_strided(frames, 0, 3, 5, 4)
        np.testing.assert_array_equal(result, expected)

    def test_sparse_with_start_offset(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(2, 3, 5, 3)
        expected = self._naive_strided(frames, 2, 3, 5, 3)
        np.testing.assert_array_equal(result, expected)

    # --- hop == window boundary (sparse path, contiguous non-overlapping) ---

    def test_hop_equals_window(self):
        frames, af = self._make(20)
        result = af.read_strided_frames(0, 4, 4, 5)
        expected = self._naive_strided(frames, 0, 4, 4, 5)
        np.testing.assert_array_equal(result, expected)

    # --- n_windows ---

    def test_n_windows_defaults_to_what_fits(self):
        frames, af = self._make(10)
        result = af.read_strided_frames(0, 4, 2)
        # (10 - 4) // 2 + 1 = 4
        assert result.shape[0] == 4

    def test_too_many_windows_raises(self):
        frames, af = self._make(10)
        with pytest.raises(ValueError, match="outside"):
            af.read_strided_frames(0, 4, 2, 5)

    def test_not_enough_frames_for_one_window(self):
        frames, af = self._make(5)
        result = af.read_strided_frames(3, 4, 1)
        assert result.shape == (0, 4, 1)

    # --- stereo ---

    def test_stereo_shape_and_values(self):
        frames, af = self._make(12, nchannels=2)
        result = af.read_strided_frames(0, 4, 2, 5)
        expected = self._naive_strided(frames, 0, 4, 2, 5)
        assert result.shape == (5, 4, 2)
        np.testing.assert_array_equal(result, expected)

    # --- int24 ---

    def test_pcm24_strided(self):
        values = list(range(-5, 15))  # includes negatives
        wave = _make_wave(_make_fmt_pcm(1, 44100, 24), _pack_int24_le(values))
        af = _open(wave)
        frames = np.array(values, dtype="<i4").reshape(-1, 1)
        result = af.read_strided_frames(0, 4, 2)
        expected = self._naive_strided(frames, 0, 4, 2, result.shape[0])
        np.testing.assert_array_equal(result, expected)

    # --- error conditions ---

    def test_hop_zero_raises(self):
        _, af = self._make()
        with pytest.raises(ValueError):
            af.read_strided_frames(0, 4, 0, 5)

    def test_negative_hop_raises(self):
        _, af = self._make()
        with pytest.raises(ValueError):
            af.read_strided_frames(0, 4, -1, 5)

    def test_start_out_of_range_raises(self):
        _, af = self._make(10)
        with pytest.raises(ValueError):
            af.read_strided_frames(10, 4, 1, 5)

    def test_negative_start_raises(self):
        _, af = self._make(10)
        with pytest.raises(ValueError):
            af.read_strided_frames(-1, 4, 1, 5)


# ---------------------------------------------------------------------------
# Channel selection
# ---------------------------------------------------------------------------


class TestChannelSelection:
    """``channels=`` parameter on read_frames and read_strided_frames."""

    @staticmethod
    def _stereo_pcm16(n_frames):
        # interleaved L, R: L_i = i, R_i = -i
        L = np.arange(n_frames, dtype="<i2")
        R = -L
        interleaved = np.empty(n_frames * 2, dtype="<i2")
        interleaved[0::2] = L
        interleaved[1::2] = R
        wave = _make_wave(_make_fmt_pcm(2, 44100, 16), interleaved.tobytes())
        af = _open(wave)
        return af, L, R

    @staticmethod
    def _quad_pcm24(n_frames):
        # 4 channels of 24-bit PCM, channel k carries values k*10 + i
        nch = 4
        all_vals = np.empty(n_frames * nch, dtype="<i4")
        for k in range(nch):
            all_vals[k::nch] = k * 10 + np.arange(n_frames)
        wave = _make_wave(_make_fmt_pcm(nch, 44100, 24), _pack_int24_le(all_vals))
        af = _open(wave)
        # Return a (n_frames, nch) reference array.
        ref = all_vals.reshape(n_frames, nch)
        return af, ref

    # --- read_frames ---

    def test_channels_none_is_default(self):
        af, L, R = self._stereo_pcm16(8)
        default = af.read_frames(0, 8)
        explicit = af.read_frames(0, 8, channels=None)
        np.testing.assert_array_equal(default, explicit)
        assert default.shape == (8, 2)

    def test_channels_int_drops_dim(self):
        af, L, R = self._stereo_pcm16(8)
        only_R = af.read_frames(0, 8, channels=1)
        assert only_R.shape == (8,)
        np.testing.assert_array_equal(only_R, R)

    def test_channels_list_keeps_dim(self):
        af, L, R = self._stereo_pcm16(8)
        both = af.read_frames(0, 8, channels=[1, 0])
        assert both.shape == (8, 2)
        np.testing.assert_array_equal(both[:, 0], R)
        np.testing.assert_array_equal(both[:, 1], L)

    def test_channels_tuple_accepted(self):
        af, L, R = self._stereo_pcm16(8)
        got = af.read_frames(0, 8, channels=(0,))
        assert got.shape == (8, 1)
        np.testing.assert_array_equal(got[:, 0], L)

    def test_channels_duplicates_allowed(self):
        af, L, R = self._stereo_pcm16(8)
        got = af.read_frames(0, 8, channels=[0, 0, 1])
        assert got.shape == (8, 3)
        np.testing.assert_array_equal(got[:, 0], L)
        np.testing.assert_array_equal(got[:, 1], L)
        np.testing.assert_array_equal(got[:, 2], R)

    def test_int24_channel_selection(self):
        af, ref = self._quad_pcm24(6)
        # Single channel as int → 1D
        only_2 = af.read_frames(0, 6, channels=2)
        assert only_2.shape == (6,)
        assert only_2.dtype == np.dtype("<i4")
        np.testing.assert_array_equal(only_2, ref[:, 2])
        # Subset as list → 2D
        subset = af.read_frames(0, 6, channels=[3, 1])
        assert subset.shape == (6, 2)
        np.testing.assert_array_equal(subset[:, 0], ref[:, 3])
        np.testing.assert_array_equal(subset[:, 1], ref[:, 1])

    def test_channel_out_of_range_raises(self):
        af, *_ = self._stereo_pcm16(8)
        with pytest.raises(ValueError, match="out of range"):
            af.read_frames(0, 8, channels=2)
        with pytest.raises(ValueError, match="out of range"):
            af.read_frames(0, 8, channels=[0, 2])
        with pytest.raises(ValueError, match="out of range"):
            af.read_frames(0, 8, channels=-1)

    def test_bool_channel_rejected(self):
        af, *_ = self._stereo_pcm16(8)
        with pytest.raises(TypeError, match="bool"):
            af.read_frames(0, 8, channels=True)

    def test_string_channel_rejected(self):
        af, *_ = self._stereo_pcm16(8)
        with pytest.raises(TypeError):
            af.read_frames(0, 8, channels="left")

    # --- read_strided_frames ---

    def test_strided_channels_none(self):
        af, L, R = self._stereo_pcm16(20)
        windows = af.read_strided_frames(0, 4, 2, 5, channels=None)
        assert windows.shape == (5, 4, 2)

    def test_strided_channels_int_drops_dim_overlapping(self):
        af, L, R = self._stereo_pcm16(20)
        windows = af.read_strided_frames(0, 4, 2, 5, channels=1)
        assert windows.shape == (5, 4)  # channel dim dropped
        for i in range(5):
            np.testing.assert_array_equal(windows[i], R[i * 2 : i * 2 + 4])

    def test_strided_channels_list_overlapping(self):
        af, L, R = self._stereo_pcm16(20)
        windows = af.read_strided_frames(0, 4, 2, 5, channels=[1, 0])
        assert windows.shape == (5, 4, 2)
        for i in range(5):
            np.testing.assert_array_equal(windows[i, :, 0], R[i * 2 : i * 2 + 4])
            np.testing.assert_array_equal(windows[i, :, 1], L[i * 2 : i * 2 + 4])

    def test_strided_channels_int_drops_dim_sparse(self):
        af, L, R = self._stereo_pcm16(40)
        # hop > window → sparse path
        windows = af.read_strided_frames(0, 3, 5, 4, channels=0)
        assert windows.shape == (4, 3)
        for i in range(4):
            np.testing.assert_array_equal(windows[i], L[i * 5 : i * 5 + 3])

    def test_strided_channels_list_sparse(self):
        af, L, R = self._stereo_pcm16(40)
        windows = af.read_strided_frames(0, 3, 5, 4, channels=[0])
        assert windows.shape == (4, 3, 1)
        for i in range(4):
            np.testing.assert_array_equal(windows[i, :, 0], L[i * 5 : i * 5 + 3])

    def test_strided_int24_channel_selection(self):
        af, ref = self._quad_pcm24(20)
        # overlapping
        windows = af.read_strided_frames(0, 4, 2, 5, channels=2)
        assert windows.shape == (5, 4)
        assert windows.dtype == np.dtype("<i4")
        for i in range(5):
            np.testing.assert_array_equal(windows[i], ref[i * 2 : i * 2 + 4, 2])
        # sparse
        sparse = af.read_strided_frames(0, 3, 5, 3, channels=[0, 3])
        assert sparse.shape == (3, 3, 2)
        for i in range(3):
            np.testing.assert_array_equal(sparse[i, :, 0], ref[i * 5 : i * 5 + 3, 0])
            np.testing.assert_array_equal(sparse[i, :, 1], ref[i * 5 : i * 5 + 3, 3])

    def test_strided_empty_result_shape_respects_channels(self):
        af, *_ = self._stereo_pcm16(5)
        # window_size > available → empty
        none = af.read_strided_frames(0, 10, 1, channels=None)
        assert none.shape == (0, 10, 2)
        scalar = af.read_strided_frames(0, 10, 1, channels=0)
        assert scalar.shape == (0, 10)
        listed = af.read_strided_frames(0, 10, 1, channels=[1])
        assert listed.shape == (0, 10, 1)
