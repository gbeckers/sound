"""Shared helpers: build small WAVE files with known content."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest


def chunk(fourcc: bytes, body: bytes) -> bytes:
    data = struct.pack("<4sI", fourcc, len(body)) + body
    return data + b"\x00" if len(body) % 2 else data


def bext_chunk(date: str = "", time: str = "", timereference: int = 0) -> bytes:
    body = bytes(256 + 32 + 32)  # description, originator, originatorreference
    body += date.encode().ljust(10, b"\x00") + time.encode().ljust(8, b"\x00")
    body += struct.pack("<QH", timereference, 0) + bytes(254)
    return chunk(b"bext", body)


def wav_bytes(
    samples: np.ndarray,
    samplerate: int = 48000,
    *,
    bits: int = 16,
    floating: bool = False,
    extra: bytes = b"",
) -> bytes:
    """A WAVE file holding ``samples`` (frames × channels, already integer-valued
    for PCM), stored as ``bits``-bit PCM or IEEE float."""
    samples = np.atleast_2d(np.asarray(samples).T).T
    nchannels = samples.shape[1]
    if floating:
        body = samples.astype(f"<f{bits // 8}").tobytes()
    elif bits == 8:
        body = samples.astype("u1").tobytes()
    elif bits == 24:
        as32 = samples.astype("<i4").reshape(-1, 1).view("u1")
        body = as32[:, :3].tobytes()
    else:
        body = samples.astype(f"<i{bits // 8}").tobytes()
    blocksize = nchannels * bits // 8
    fmt = struct.pack(
        "<HHIIHH",
        3 if floating else 1,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        bits,
    )
    riff_body = b"WAVE" + chunk(b"fmt ", fmt) + extra + chunk(b"data", body)
    return struct.pack("<4sI", b"RIFF", len(riff_body)) + riff_body


@pytest.fixture
def make_wav(tmp_path: Path):
    """Write a WAVE file into the test's directory and return its path."""

    def _make(name: str, samples, samplerate: int = 48000, **kwargs) -> Path:
        path = tmp_path / name
        path.write_bytes(wav_bytes(samples, samplerate, **kwargs))
        return path

    return _make


def ramp(nframes: int, nchannels: int = 1, first: int = 0) -> np.ndarray:
    """int16 frames whose values identify frame and channel: 10*frame + channel."""
    frames = np.arange(first, first + nframes)[:, None] * 10
    return (frames + np.arange(nchannels)[None, :]).astype("int16")
