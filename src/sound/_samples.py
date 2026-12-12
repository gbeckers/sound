"""Backend-independent sample representations and PCM quantization.

Integer PCM codes are right aligned. Their full-scale-relative amplitude is
``(code - zero) / 2**(bits - 1)``. Floating samples are never level-adjusted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from ._indices import as_index

VALID_DTYPES = ("auto", "float32", "float64", "native")


class UnsupportedRepresentationError(ValueError):
    """The audio is readable, but not in the requested sample representation."""


def validate_dtype(dtype: str) -> None:
    if dtype not in VALID_DTYPES:
        raise ValueError(f"dtype must be one of {VALID_DTYPES}, got {dtype!r}")


@dataclass(frozen=True)
class SampleFormat:
    """Meaning of decoded samples, independent of their container dtype.

    ``pcm`` holds integer codes with ``bits`` meaningful bits, optionally
    unsigned (8-bit only). ``float`` holds IEEE floating-point values.
    ``decoded`` describes floating decoder output for other codecs; its bit
    depth is the decoder output precision, not the original signal precision.
    """

    kind: Literal["pcm", "float", "decoded"]
    bits: int
    unsigned: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "bits", as_index(self.bits, "bits"))
        allowed = (8, 16, 24, 32) if self.kind == "pcm" else (32, 64)
        if self.kind not in ("pcm", "float", "decoded") or self.bits not in allowed:
            raise ValueError(f"unsupported sample format: {self}")
        if self.unsigned and (self.kind != "pcm" or self.bits != 8):
            raise ValueError("only 8-bit PCM may be unsigned")

    @property
    def dtype(self) -> np.dtype:
        """Container for decoded values; PCM24 uses the low bits of int32."""
        if self.kind != "pcm":
            return np.dtype(f"float{self.bits}")
        if self.unsigned:
            return np.dtype("uint8")
        return np.dtype(f"int{32 if self.bits == 24 else self.bits}")

    def output_dtype(self, requested: str) -> np.dtype:
        validate_dtype(requested)
        if requested == "native":
            if self.kind == "decoded":
                raise UnsupportedRepresentationError(
                    "native sample codes are unavailable for this codec"
                )
            return self.dtype
        if requested == "auto":
            wide = self.bits > (24 if self.kind == "pcm" else 32)
            return np.dtype("float64" if wide else "float32")
        return np.dtype(requested)


def format_for_dtype(dtype: np.dtype | str) -> SampleFormat:
    """Default interpretation for a custom Sound's arrays."""
    dtype = np.dtype(dtype)
    if dtype.kind == "f":
        return SampleFormat("float", dtype.itemsize * 8)
    if dtype.kind in "iu":
        return SampleFormat("pcm", dtype.itemsize * 8, dtype.kind == "u")
    raise ValueError(f"unsupported sample dtype: {dtype}")


def convert_samples(
    values: np.ndarray, source: SampleFormat, target: np.dtype
) -> np.ndarray:
    """Express decoded codes as amplitude, or retain their native values.

    An explicitly requested float32 conversion may round, underflow or
    overflow. NumPy's conversion warnings are retained; samples are not clipped.
    """
    target = np.dtype(target)
    if target.kind != "f":
        if target != source.dtype:
            raise ValueError("integer output must retain the decoded sample format")
        return values.astype(target, copy=False)
    result = values.astype(target, copy=False)
    if source.kind == "pcm":
        if source.unsigned:
            result = result - target.type(128)
        result = result * target.type(2.0 ** (1 - source.bits))
    return result


def composite_format(
    formats: Sequence[SampleFormat], dtypes: Sequence[np.dtype]
) -> tuple[SampleFormat, np.dtype]:
    """Promote amplitude floats; require identical integer-code conventions."""
    if all(dtype.kind == "f" for dtype in dtypes):
        dtype = np.result_type(*dtypes)
        return format_for_dtype(dtype), dtype
    if any(dtype.kind == "f" for dtype in dtypes) or any(
        fmt != formats[0] or dtype != dtypes[0]
        for fmt, dtype in zip(formats, dtypes, strict=True)
    ):
        raise ValueError("sample representation mismatch: decoded PCM codes must agree")
    return formats[0], dtypes[0]


def quantize_pcm(values: np.ndarray, bits: int, *, clip: bool = False) -> np.ndarray:
    """Quantize amplitude to signed PCM codes, ties to even, without dither.

    Non-finite inputs always raise. Out-of-range rounded codes raise unless
    clipping is explicitly enabled. The writer adds the bias for unsigned PCM8.
    """
    bits = as_index(bits, "bits")
    if bits not in (8, 16, 24, 32):
        raise ValueError(f"unsupported PCM bit depth: {bits}")
    if not np.isfinite(values).all():
        raise ValueError("non-finite samples cannot be written as integer PCM")
    full = 1 << (bits - 1)
    # Clipping amplitude first prevents overflow when scaling huge finite values.
    amplitude = values.astype(np.float64)
    if clip:
        amplitude = np.clip(amplitude, -1.0, 1.0)
    elif np.any((amplitude < -2.0) | (amplitude > 2.0)):
        raise ValueError("samples exceed the PCM range; pass clip=True to saturate")
    rounded = np.rint(amplitude * full)
    if not clip and np.any((rounded < -full) | (rounded > full - 1)):
        raise ValueError("samples exceed the PCM range; pass clip=True to saturate")
    return np.clip(rounded, -full, full - 1).astype(np.int32)
