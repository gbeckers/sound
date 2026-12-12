"""Conversion contracts checked against known codes, not a decoder oracle."""

import struct
import uuid
from contextlib import ExitStack

import numpy as np
import pytest
import soundfile as sf
from conftest import chunk, wav_bytes

from sound import (
    AudioFile,
    ChannelStackSound,
    SampleFormat,
    Segment,
    SegmentedSound,
    Sidecar,
    Sound,
    UnreadableAudioError,
    dump_sidecar,
    open_sound,
)
from sound._samples import quantize_pcm
from sound.audiofile._audioreaderlibsndfile import SoundFileReader
from sound.audiofile._pipeline import read_threads


@pytest.mark.parametrize("bits", [8, 16, 24, 32])
@pytest.mark.parametrize("dtype", ["auto", "float32", "float64", "native"])
def test_pcm_endpoints_and_codes_agree_in_both_readers(tmp_path, bits, dtype):
    full = 2 ** (bits - 1)
    signed = np.array([-full, -full + 1, -1, 0, 1, full // 2, full - 1])
    stored = signed + 128 if bits == 8 else signed
    path = tmp_path / "known.wav"
    path.write_bytes(wav_bytes(stored, bits=bits))
    expected_dtype = (
        SampleFormat("pcm", bits, bits == 8).dtype
        if dtype == "native"
        else np.dtype("float64" if bits == 32 else "float32")
        if dtype == "auto"
        else np.dtype(dtype)
    )
    expected = stored if dtype == "native" else signed.astype(expected_dtype) / full
    with (
        AudioFile(path, dtype=dtype) as native,
        SoundFileReader(path, dtype=dtype) as fallback,
    ):
        for reader in (native, fallback):
            actual = (
                reader.read_frames()
                if isinstance(reader, Sound)
                else reader.read(0, len(stored), None)
            )
            assert actual.dtype == expected_dtype
            np.testing.assert_array_equal(actual[:, 0], expected)
            if dtype in ("auto", "float64"):
                np.testing.assert_array_equal(
                    actual[:, 0].astype(np.float64) * full, signed
                )


@pytest.mark.parametrize("bits", [32, 64])
@pytest.mark.parametrize("dtype", ["auto", "float32", "float64", "native"])
def test_float_values_are_not_replaced_or_clipped(tmp_path, bits, dtype):
    values = np.array(
        [-np.inf, -2.0, -0.0, 0.0, 0.5, 1.5, np.inf, np.nan], dtype=f"float{bits}"
    )
    path = tmp_path / "float.wav"
    path.write_bytes(wav_bytes(values, bits=bits, floating=True))
    target = np.dtype(f"float{bits}" if dtype in ("auto", "native") else dtype)
    with (
        AudioFile(path, dtype=dtype) as native,
        SoundFileReader(path, dtype=dtype) as fallback,
    ):
        for actual in (
            native.read_frames()[:, 0],
            fallback.read(0, len(values), None)[:, 0],
        ):
            assert actual.dtype == target
            np.testing.assert_array_equal(actual, values)
            np.testing.assert_array_equal(
                np.signbit(actual[:7]), np.signbit(values[:7])
            )


def test_explicit_float32_can_round_overflow_and_underflow(make_wav):
    values = np.array([1 + 2.0**-40, np.finfo(np.float64).max, np.nextafter(0.0, 1.0)])
    path = make_wav("wide.wav", values, bits=64, floating=True)
    with AudioFile(path) as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], values)
        assert sound.dtype == np.dtype("float64")
    with (
        AudioFile(path, dtype="float32") as sound,
        pytest.warns(RuntimeWarning, match="overflow"),
    ):
        actual = sound.read_frames()[:, 0]
    assert actual[0] == 1 and np.isposinf(actual[1]) and actual[2] == 0


@pytest.mark.parametrize("bits", [8, 16, 24, 32])
def test_auto_pcm_roundtrip_is_exact(make_wav, tmp_path, bits):
    full = 2 ** (bits - 1)
    rng = np.random.default_rng(bits)
    signed = np.concatenate(
        ([-full, full - 1, -1, 0, 1], rng.integers(-full, full, 1000))
    )
    codes = signed + 128 if bits == 8 else signed
    source = make_wav("source.wav", codes, bits=bits)
    with AudioFile(source) as sound:
        output = sound.write(tmp_path / "copy.wav").audio_path
    with AudioFile(output, dtype="native") as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], codes)
        assert sound.sample_format == SampleFormat("pcm", bits, bits == 8)


@pytest.mark.parametrize("bits", [8, 16, 24, 32])
@pytest.mark.parametrize("container", ["AIFF", "FLAC"])
def test_other_containers_have_the_same_pcm_amplitude_and_native_codes(
    tmp_path, bits, container
):
    subtype = f"PCM_{bits}" if bits != 8 else "PCM_S8"
    if not sf.check_format(container, subtype):
        pytest.skip(f"{container}/{subtype} is not supported by this libsndfile")
    full = 2 ** (bits - 1)
    codes = np.array([-full, -1, 0, 1, 2, full - 1], dtype=np.int32)
    path = tmp_path / f"codes.{container.lower()}"
    # libsndfile's encoder expects left-aligned int32; expectations below
    # come from the original known codes, not another decoder's output.
    sf.write(path, codes << (32 - bits), 48000, format=container, subtype=subtype)
    with AudioFile(path) as sound:
        assert sound.dtype == np.dtype("float64" if bits == 32 else "float32")
        np.testing.assert_array_equal(sound.read_frames()[:, 0], codes / full)
    with AudioFile(path, dtype="native") as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], codes)
        assert sound.sample_format == SampleFormat("pcm", bits)
        output = sound.write(tmp_path / "copy.wav").audio_path
    with AudioFile(output, dtype="float64") as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], codes / full)


@pytest.mark.parametrize("bits", [32, 64])
def test_float_aiff_preserves_amplitude_instead_of_quantizing(tmp_path, bits):
    values = np.array([0.5, -0.5, 2.0, 1 + 2.0**-40], dtype=f"float{bits}")
    path = tmp_path / "float.aiff"
    sf.write(
        path, values, 48000, format="AIFF", subtype="FLOAT" if bits == 32 else "DOUBLE"
    )
    with AudioFile(path) as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], values)
        assert sound.dtype == np.dtype(f"float{bits}")


def test_other_codec_policy_is_explicit(make_wav):
    path = make_wav("known.wav", np.array([-16384, 0, 16384]))
    # ALAW has decoded amplitudes, not a native PCM representation.
    sf.write(path, np.array([-0.5, 0.0, 0.5]), 48000, subtype="ALAW")
    with AudioFile(path) as sound:
        assert sound.source_format == SampleFormat("decoded", 64)
        assert sound.dtype == np.dtype("float64")
        assert sound.read_frames().shape == (3, 1)
    with pytest.raises(
        ValueError, match="native sample codes are unavailable"
    ) as error:
        AudioFile(path, dtype="native")
    assert not isinstance(error.value, UnreadableAudioError)


@pytest.mark.parametrize("kind", ["segments", "stack", "nested", "sidecar"])
def test_composites_promote_once_and_keep_dtype_for_every_read(
    make_wav, tmp_path, kind
):
    small = make_wav("small.wav", np.array([1, 2, 3]), bits=24)
    large = make_wav("large.wav", np.array([2**31 - 1, 1, -1]), bits=32)
    with ExitStack() as context:
        a = context.enter_context(AudioFile(small))
        b = context.enter_context(AudioFile(large))
        if kind == "segments":
            sound = SegmentedSound([a, b])
        elif kind == "stack":
            sound = ChannelStackSound([a, b])
        elif kind == "nested":
            sound = SegmentedSound([ChannelStackSound([a]), ChannelStackSound([b])])
        else:
            sidecar = tmp_path / "recording.sound.yaml"
            dump_sidecar(
                Sidecar(segments=(Segment((small.name,)), Segment((large.name,)))),
                sidecar,
            )
            sound = context.enter_context(open_sound(sidecar))
        assert sound.dtype == np.dtype("float64")
        assert sound.sample_format == SampleFormat("float", 64)
        for start, count, channels in [
            (0, 1, None),
            (0, 0, None),
            (0, 1, []),
            (0, 1, [0]),
            (0, 1, 0),
        ]:
            assert sound.read_frames(start, count, channels).dtype == sound.dtype
        expected_first = a.read_frames(0, 1).astype(np.float64)
        np.testing.assert_array_equal(sound.read_frames(0, 1, [0]), expected_first)
        if kind != "stack":
            np.testing.assert_array_equal(sound.read_frames(3, 3), b.read_frames())
        else:
            np.testing.assert_array_equal(
                sound.read_frames(channels=1), b.read_frames()[:, 0]
            )


def test_composites_reject_incomparable_integer_code_scales(make_wav):
    a = make_wav("a.wav", np.zeros(3), bits=24)
    b = make_wav("b.wav", np.zeros(3), bits=32)
    with (
        AudioFile(a, dtype="native") as narrow,
        AudioFile(b, dtype="native") as wide,
        AudioFile(a) as amplitude,
    ):
        assert narrow.dtype == wide.dtype
        for cls in (SegmentedSound, ChannelStackSound):
            with pytest.raises(ValueError, match="sample representation mismatch"):
                cls([narrow, wide])
            with pytest.raises(ValueError, match="sample representation mismatch"):
                cls([narrow, amplitude])


@pytest.mark.parametrize("bits", [8, 16, 24, 32])
def test_pcm_quantization_ties_and_range(bits):
    full = 2 ** (bits - 1)
    values = np.array([-full, -1.5, -0.5, 0.5, 1.5, 2.5, full - 1]) / full
    np.testing.assert_array_equal(
        quantize_pcm(values, bits), [-full, -2, 0, 0, 2, 2, full - 1]
    )
    with pytest.raises(ValueError, match="clip=True"):
        quantize_pcm(np.array([1.0]), bits)
    np.testing.assert_array_equal(
        quantize_pcm(np.array([-2.0, 1.0, 2.0, np.finfo(float).max]), bits, clip=True),
        [-full, full - 1, full - 1, full - 1],
    )
    for bad in [np.nan, np.inf, -np.inf]:
        with pytest.raises(ValueError, match="non-finite"):
            quantize_pcm(np.array([bad]), bits, clip=True)


def test_explicit_write_quantizes_and_clips_only_when_requested(make_wav, tmp_path):
    source = make_wav(
        "float.wav", np.array([-2.0, -0.5, 0.5, 1.0, 2.0]), bits=32, floating=True
    )
    with AudioFile(source) as sound:
        with pytest.raises(ValueError, match="clip=True"):
            sound.write(tmp_path / "strict.wav", encoding="PCM_16")
        assert not (tmp_path / "strict.wav").exists()
        clipped = sound.write(
            tmp_path / "clipped.wav", encoding="PCM_16", clip=True
        ).audio_path
        with pytest.raises(ValueError, match="explicit integer PCM"):
            sound.write(tmp_path / "implicit.wav", clip=True)
    with AudioFile(clipped, dtype="native") as sound:
        np.testing.assert_array_equal(
            sound.read_frames()[:, 0], [-32768, -16384, 16384, 32767, 32767]
        )


def test_native_integer_to_float_write_scales_using_meaningful_bits(make_wav, tmp_path):
    source = make_wav("codes.wav", np.array([-(2**23), -1, 0, 1, 2**23 - 1]), bits=24)
    with AudioFile(source, dtype="native") as sound:
        output = sound.write(tmp_path / "float.wav", encoding="FLOAT").audio_path
    with AudioFile(output) as sound:
        np.testing.assert_array_equal(
            sound.read_frames()[:, 0], np.array([-(2**23), -1, 0, 1, 2**23 - 1]) / 2**23
        )


def test_default_pcm_copy_rejects_fill_off_the_original_sample_grid(make_wav, tmp_path):
    source = make_wav("pcm.wav", np.zeros(2))
    with AudioFile(source) as part, SegmentedSound([part, part], [0, 4]) as sound:
        with pytest.raises(ValueError, match="give encoding explicitly"):
            sound.write(tmp_path / "implicit.wav", fill=0.1)
        output = sound.write(
            tmp_path / "explicit.wav", fill=0.1, encoding="PCM_16"
        ).audio_path
    with AudioFile(output, dtype="native") as sound:
        np.testing.assert_array_equal(
            sound.read_frames()[:, 0], [0, 0, 3277, 3277, 0, 0]
        )


def test_explicit_pcm_write_uses_rounding_instead_of_arithmetic_shift(
    make_wav, tmp_path
):
    # Halfway values distinguish ties-to-even from truncation and signed shifts.
    codes = np.array([-640, -384, -128, 128, 384, 640])
    source = make_wav("pcm24.wav", codes, bits=24)
    with AudioFile(source, dtype="native") as sound:
        output = sound.write(tmp_path / "pcm16.wav", encoding="PCM_16").audio_path
    with AudioFile(output, dtype="native") as sound:
        np.testing.assert_array_equal(sound.read_frames()[:, 0], [-2, -2, 0, 0, 2, 2])


def test_nan_float_recording_can_be_copied_but_not_quantized(make_wav, tmp_path):
    values = np.array([np.nan, np.inf, -np.inf, -0.0, 1.5], dtype=np.float32)
    source = make_wav("float.wav", values, bits=32, floating=True)
    with AudioFile(source) as sound:
        copy = sound.write(tmp_path / "copy.wav").audio_path
        with pytest.raises(ValueError, match="non-finite"):
            sound.write(tmp_path / "pcm.wav", encoding="PCM_24", clip=True)
    with AudioFile(copy) as sound:
        actual = sound.read_frames()[:, 0]
        np.testing.assert_array_equal(actual, values)
        assert np.signbit(actual[3])


def test_extensible_valid_bits_are_not_silently_reinterpreted(tmp_path):
    fmt = struct.pack(
        "<HHIIHHHHI16s",
        0xFFFE,
        1,
        48000,
        192000,
        4,
        32,
        22,
        24,
        0,
        uuid.UUID("00000001-0000-0010-8000-00aa00389b71").bytes_le,
    )
    body = b"WAVE" + chunk(b"fmt ", fmt) + chunk(b"data", bytes(12))
    path = tmp_path / "padded.wav"
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    with pytest.raises(ValueError, match="valid bits differing from container width"):
        AudioFile(path)


@pytest.mark.parametrize(
    ("tag", "bits", "label"), [(1, 64, "PCM"), (3, 16, "IEEE float")]
)
def test_unsupported_uncompressed_width_does_not_fall_back(tmp_path, tag, bits, label):
    width = bits // 8
    fmt = struct.pack("<HHIIHHH", tag, 1, 48000, 48000 * width, width, bits, 0)
    body = b"WAVE" + chunk(b"fmt ", fmt) + chunk(b"data", bytes(width))
    path = tmp_path / "unsupported.wav"
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    with pytest.raises(ValueError, match=f"Unsupported {label} bit depth: {bits}"):
        AudioFile(path)


def test_pipeline_preserves_float_special_values(make_wav):
    values = np.tile([np.nan, np.inf, -np.inf, -0.0, 0.0, 2.0], 100)
    source = make_wav("float.wav", values, bits=64, floating=True)
    with AudioFile(source, dtype="float32") as sound:
        with read_threads(1):
            serial = sound.read_frames()
        with read_threads(2, chunk_bytes=64):
            parallel = sound.read_frames()
        np.testing.assert_array_equal(parallel, serial)
        np.testing.assert_array_equal(np.signbit(parallel), np.signbit(serial))
