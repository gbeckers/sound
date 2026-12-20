"""Writing a stretch of a :class:`~sound.Sound` to a new WAVE file.

:func:`write_wave` is what :meth:`Sound.write <sound.Sound.write>` calls. The
file gets a ``bext`` chunk, which makes it a Broadcast Wave Format file, a
``LIST-INFO`` chunk and an ``iXML`` chunk; one that would be larger than 4 GB
is written as RF64.

By default samples are copied in an exact shared source encoding, or as
floating values when no shared encoding can represent them. Explicit encoding
conversion authorizes quantization or precision reduction. PCM quantization
uses powers of two, rounding ties to even, no dither, and no clipping unless
explicitly enabled. Source meaningful bits are independent of container dtype.

What a WAVE file cannot say goes into a sidecar next to it. Which that is, is
not decided by rule but by looking: the new file is opened, and whatever it
then says differently from the Sound is written to the sidecar.
"""

from __future__ import annotations

import datetime as dt
import os
import struct
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final
from xml.sax.saxutils import escape

import numpy as np

from ._channels import ChannelSelector, normalize_channels
from ._datetimes import seconds_between
from ._indices import as_index
from ._persistence import check_pending_save, paired_save
from ._samples import SampleFormat, convert_samples, quantize_pcm
from ._sidecar import (
    _METADATA_TYPES,
    SIDECAR_SUFFIX,
    Segment,
    Sidecar,
    _sidecar_text,
)
from ._slice import SoundSlice
from ._sound import Channel, Sound, WriteResult, _check_fill
from .audiofile._audioreader import AudioFile

_SUFFIXES: Final = (".wav", ".wave", ".bwf")

# Encoding → (format tag, bits per sample).
_ENCODINGS: Final = {
    "PCM_U8": (1, 8),
    "PCM_16": (1, 16),
    "PCM_24": (1, 24),
    "PCM_32": (1, 32),
    "FLOAT": (3, 32),
    "DOUBLE": (3, 64),
}
# The encodings whose samples a dtype holds exactly, and the one that holds
# exactly what the dtype gives.
_EXACT: Final = {
    "float32": ("PCM_U8", "PCM_16", "PCM_24", "FLOAT"),
    "float64": tuple(_ENCODINGS),
}
_OWN: Final = {
    "float32": "FLOAT",
    "float64": "DOUBLE",
}

# Above this many bytes a file is RF64: sizes no longer fit in 32 bits.
#
# RF64 and not BW64, although the EBU has withdrawn RF64 (Tech 3306) in favour
# of BW64 (ITU-R BS.2088). For what is written here the two differ only in the
# first four bytes of the file, and those decide who can read it: libsndfile
# (1.2.2, tried in November 2026) reads RF64 and says "Format not recognised"
# to the same file marked BW64. Much other software reads through libsndfile.
# Both are read by this library.
_RIFF_LIMIT: Final = 0xFFFFFFFF
# The last 14 bytes of the GUIDs that say PCM or float in an extensible fmt.
_GUID_TAIL: Final = bytes.fromhex("000000001000800000aa00389b71")
# Bytes of samples that are read and written at a time.
_BLOCK_BYTES: Final = 8 << 20

type Progress = Callable[[int, int], object]


def _sources(sound: Sound) -> tuple[list[Sound], set[Path]]:
    """Collect leaves for encoding and all source paths protected from export."""
    leaves: list[Sound] = []
    paths: set[Path] = set()
    seen: set[int] = set()

    def visit(part: Sound) -> None:
        if id(part) in seen:
            return
        seen.add(id(part))
        if isinstance(part, SoundSlice):
            visit(part.source)
            return
        if part._absolute_source_path is not None:
            paths.add(part._absolute_source_path)
        if isinstance(part, AudioFile):
            paths.add(part._absolute_audio_path)
        children = getattr(part, "children", ())
        if not children:
            leaves.append(part)
        for child in children:
            visit(child)

    visit(sound)
    return leaves, {path.resolve() for path in paths}


def _choose_encoding(sound: Sound, leaves: Sequence[Sound]) -> str:
    """Preserve a shared exact encoding, else write the returned representation."""
    fmt = sound.sample_format
    if fmt.kind == "pcm":
        return "PCM_U8" if fmt.bits == 8 else f"PCM_{fmt.bits}"
    name = sound.dtype.name
    if name not in _OWN:
        raise ValueError(f"cannot write samples of dtype {name} to a WAVE file")
    stored = {
        x.encoding.split("/")[-1] if isinstance(x, AudioFile) else None for x in leaves
    }
    encoding = stored.pop() if len(stored) == 1 else None
    return encoding if encoding in _EXACT[name] else _OWN[name]


def _encode(
    block: np.ndarray,
    encoding: str,
    sample_format: SampleFormat,
    *,
    clip: bool = False,
    exact: bool = False,
) -> bytes:
    """Encode amplitude or decoded PCM codes under the shared conversion rules."""
    amplitude = block
    if sample_format.kind == "pcm":
        amplitude = convert_samples(block, sample_format, np.dtype("float64"))
    if encoding == "FLOAT":
        return amplitude.astype("<f4", copy=False).tobytes()
    if encoding == "DOUBLE":
        return amplitude.astype("<f8", copy=False).tobytes()
    bits = _ENCODINGS[encoding][1]
    values = quantize_pcm(amplitude, bits, clip=clip)
    if exact and not np.array_equal(
        values.astype(np.float64) * 2.0 ** (1 - bits), amplitude
    ):
        raise ValueError(
            "samples cannot be copied exactly to the chosen PCM encoding; "
            "give encoding explicitly to authorize quantization"
        )
    if bits == 8:
        return (values + 128).astype("u1").tobytes()
    if bits == 16:
        return values.astype("<i2").tobytes()
    if bits == 24:
        as_bytes = np.ascontiguousarray(values, dtype="<i4").view("u1")
        return as_bytes.reshape(-1, 4)[:, :3].tobytes()
    return values.astype("<i4", copy=False).tobytes()


# ---------------------------------------------------------------------------
# Chunks
# ---------------------------------------------------------------------------


def _chunk(fourcc: bytes, body: bytes) -> bytes:
    """A chunk, with the byte that makes its length even."""
    data = struct.pack("<4sI", fourcc, len(body)) + body
    return data + b"\x00" if len(body) % 2 else data


def _fmt_chunk(encoding: str, nchannels: int, samplerate: int) -> bytes:
    tag, bits = _ENCODINGS[encoding]
    blocksize = nchannels * bits // 8
    extensible = nchannels > 2  # which channel is which speaker: none
    body = struct.pack(
        "<HHIIHH",
        0xFFFE if extensible else tag,
        nchannels,
        samplerate,
        samplerate * blocksize,
        blocksize,
        bits,
    )
    if extensible:
        body += struct.pack("<HHIH", 22, bits, 0, tag) + _GUID_TAIL
    elif tag != 1:
        body += struct.pack("<H", 0)
    return _chunk(b"fmt ", body)


def _ascii(text: str, size: int) -> bytes:
    """``text`` as it fits in a field of ``size`` bytes of ASCII."""
    return text.encode("ascii", errors="replace")[:size].ljust(size, b"\x00")


def _bext_chunk(
    *,
    description: str,
    originator: str,
    start: dt.datetime | None,
    samplerate: int,
    coding_history: str,
) -> bytes:
    """A ``bext`` chunk, version 1.

    Date and time are those on the clock where the recording was made, which
    is how ``start`` states them, and the time reference is the number of
    samples since midnight on that clock.
    """
    date = time = ""
    reference = 0
    if start is not None:
        local = start.replace(tzinfo=None)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        date, time = f"{local:%Y-%m-%d}", f"{local:%H:%M:%S}"
        reference = round((local - midnight).total_seconds() * samplerate)
    body = _ascii(description, 256) + _ascii(originator, 32) + bytes(32)
    body += _ascii(date, 10) + _ascii(time, 8)
    body += struct.pack("<QH", reference, 1) + bytes(254)
    body += coding_history.encode("ascii", errors="replace")
    # Of even length by itself: libsndfile does not step over the byte that
    # would otherwise follow the chunk when it reads RF64.
    return _chunk(b"bext", body + bytes(len(body) % 2))


def _info_chunk(entries: Mapping[str, str]) -> bytes:
    """A ``LIST`` chunk of type ``INFO``; texts are Latin-1, as they are read."""
    body = b"INFO"
    for key, text in entries.items():
        value = text.encode("latin-1", errors="replace") + b"\x00"
        body += _chunk(key.encode("ascii"), value)
    return _chunk(b"LIST", body)


def _ixml_chunk(channels: Sequence[Channel], note: str, location: Any) -> bytes:
    """An ``iXML`` chunk that names the tracks and says where and what.

    Its texts are UTF-8, so they hold what the other chunks cannot.
    """

    def element(tag: str, value: object, indent: int = 1) -> str:
        return f"{'  ' * indent}<{tag}>{escape(str(value))}</{tag}>"

    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<BWFXML>"]
    # Tags as in revision 3.01 of the specification (gallery.co.uk/ixml).
    lines.append(element("IXML_VERSION", "3.01"))
    if note:
        lines.append(element("NOTE", note))
    lines += ["  <TRACK_LIST>", element("TRACK_COUNT", len(channels), 2)]
    for number, channel in enumerate(channels, start=1):
        lines += [
            "    <TRACK>",
            element("CHANNEL_INDEX", number, 3),
            element("INTERLEAVE_INDEX", number, 3),
            element("NAME", channel.name, 3),
            "    </TRACK>",
        ]
    lines.append("  </TRACK_LIST>")
    if isinstance(location, Mapping):
        place = []
        if isinstance(location.get("description"), str):
            place.append(element("LOCATION_NAME", location["description"], 2))
        latitude, longitude = location.get("latitude"), location.get("longitude")
        if latitude is not None and longitude is not None:
            where = f"{float(latitude)!r}, {float(longitude)!r}"
            place.append(element("LOCATION_GPS", where, 2))
        if location.get("elevation") is not None:
            height = repr(float(location["elevation"]))
            place.append(element("LOCATION_ALTITUDE", height, 2))
        if place:
            lines += ["  <LOCATION>", *place, "  </LOCATION>"]
    lines.append("</BWFXML>")
    body = ("\n".join(lines) + "\n").encode("utf-8")
    return _chunk(b"iXML", body + b" " * (len(body) % 2))


def _coding_history(
    sound: Sound,
    leaves: Sequence[Sound],
    start: int,
    stop: int,
    encoding: str,
    nchannels: int,
    samplerate: int,
) -> str:
    """What was done to the audio, with a line added for this writing of it."""
    from . import __version__

    if isinstance(sound, SoundSlice):
        start += sound.start_frame
        stop += sound.start_frame
    lines: list[str] = []
    first = leaves[0]
    if isinstance(first, AudioFile) and first.embedded_metadata.coding_history:
        lines += first.embedded_metadata.coding_history.splitlines()
    names = [x.path.name for x in leaves if isinstance(x, AudioFile)]
    if len(names) == 1:
        source = f" of {names[0]}"
    elif names:
        source = f" of {names[0]} ... {names[-1]} ({len(names)} files)"
    else:
        source = ""
    line = f"A=PCM,F={samplerate},W={_ENCODINGS[encoding][1]}"
    if nchannels <= 2:
        line += f",M={'mono' if nchannels == 1 else 'stereo'}"
    text = f"sound {__version__}; frames {start}-{stop}{source}"
    lines.append(f"{line},T={text.replace(',', ' ')}")
    return "".join(f"{line}\r\n" for line in lines if line.strip())


def _header(
    encoding: str,
    nchannels: int,
    samplerate: int,
    nframes: int,
    chunks: bytes,
    riff_limit: int,
) -> bytes:
    """Everything that comes before the samples."""
    tag, bits = _ENCODINGS[encoding]
    datasize = nframes * nchannels * bits // 8
    fmt = _fmt_chunk(encoding, nchannels, samplerate)

    def body(samplecount: int, ds64: bytes = b"") -> bytes:
        fact = _chunk(b"fact", struct.pack("<I", samplecount)) if tag != 1 else b""
        return b"WAVE" + ds64 + fmt + fact + chunks

    riffsize = len(body(0)) + 8 + datasize + datasize % 2
    if riffsize <= riff_limit:
        head = body(nframes)
        return (
            struct.pack("<4sI", b"RIFF", riffsize)
            + head
            + struct.pack("<4sI", b"data", datasize)
        )
    riffsize += 8 + 28  # the ds64 chunk, which holds the sizes instead
    ds64 = _chunk(b"ds64", struct.pack("<QQQI", riffsize, datasize, nframes, 0))
    head = body(0xFFFFFFFF, ds64)
    return (
        struct.pack("<4sI", b"RF64", 0xFFFFFFFF)
        + head
        + struct.pack("<4sI", b"data", 0xFFFFFFFF)
    )


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _pieces(sound: Sound, start: int, stop: int) -> list[tuple[int, int, bool]]:
    """``[start, stop)`` as stretches (first, end, whether recorded), in order."""
    pieces: list[tuple[int, int, bool]] = []
    at = start
    for extent in sound.coverage:
        lo, hi = max(extent.start, start), min(extent.stop, stop)
        if hi <= lo:
            continue
        if lo > at:
            pieces.append((at, lo, False))
        pieces.append((lo, hi, True))
        at = hi
    if at < stop:
        pieces.append((at, stop, False))
    return pieces


def _what_is_lost(
    written: Sound,
    samplerate: float,
    start: dt.datetime | None,
    channels: Sequence[Any],
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    """What ``written``, the new file, does not say as the Sound did.

    As the fields of a sidecar that says it.
    """
    lost: dict[str, Any] = {}
    if written.samplerate != samplerate:
        lost["samplerate"] = samplerate
    if start is not None:
        got = written.start_datetime
        same = (
            got is not None
            and got.utcoffset() == start.utcoffset()
            and abs(seconds_between(start, got)) <= 1 / written.samplerate
        )
        if not same:
            lost["start"] = start
    if tuple(written.channels) != tuple(channels):
        lost["channels"] = tuple(channels)
    known = {key: metadata[key] for key in _METADATA_TYPES if key in metadata}
    if any(written.metadata.get(key) != value for key, value in known.items()):
        lost["metadata"] = known  # all of it: a sidecar is also read by people
    if metadata.get("usermetadata"):
        lost["usermetadata"] = dict(metadata["usermetadata"])
    return lost


def write_wave(
    sound: Sound,
    path: str | Path,
    start: int = 0,
    stop: int | None = None,
    channels: ChannelSelector = None,
    *,
    fill: float | None = None,
    encoding: str | None = None,
    clip: bool = False,
    overwrite: bool = False,
    sidecar: bool | None = None,
    progress: Progress | None = None,
    _riff_limit: int = _RIFF_LIMIT,
) -> WriteResult:
    """Write frames ``[start, stop)`` of ``sound`` to a new WAVE file.

    See :meth:`Sound.write <sound.Sound.write>`, which is this function.
    """
    path = Path(path)
    if path.suffix.lower() not in _SUFFIXES:
        raise ValueError(
            f"only WAVE files can be written; give {path.name} one of the "
            f"extensions {', '.join(_SUFFIXES)}"
        )
    start = as_index(start, "start")
    stop = sound.nframes if stop is None else as_index(stop, "stop")
    if not 0 <= start < stop <= sound.nframes:
        raise ValueError(
            f"frames [{start}, {stop}) are not a stretch of [0, {sound.nframes})"
        )
    selected = normalize_channels(channels, sound.nchannels)
    if isinstance(selected, int):
        selected = [selected]
    which = list(range(sound.nchannels)) if selected is None else selected
    if not which:
        raise ValueError("no channels to write")

    # Never over a file that is being read, whatever is said of overwriting.
    leaves, sources = _sources(sound)
    if path.resolve() in sources:
        raise ValueError(f"{path} is a file of the recording itself; choose another")
    sidecar_path = path.with_name(path.stem + SIDECAR_SUFFIX)
    if sidecar_path.resolve() in sources:
        raise ValueError(
            f"{sidecar_path} is a source sidecar; choose another output name"
        )
    check_pending_save(path)
    for existing in (path, sidecar_path):
        if existing.exists() and not overwrite:
            raise FileExistsError(
                f"{existing} already exists; pass overwrite=True to replace it"
            )

    explicit_encoding = encoding is not None
    if encoding is None:
        encoding = _choose_encoding(sound, leaves)
    elif encoding not in _ENCODINGS:
        raise ValueError(
            f"encoding must be one of {tuple(_ENCODINGS)}; got {encoding!r}"
        )
    if clip and (not explicit_encoding or not encoding.startswith("PCM_")):
        raise ValueError("clip=True requires an explicit integer PCM encoding")

    def encode(block: np.ndarray) -> bytes:
        return _encode(
            block, encoding, sound.sample_format, clip=clip, exact=not explicit_encoding
        )

    pieces = _pieces(sound, start, stop)
    silence = b""
    if not all(recorded for _, _, recorded in pieces):
        if fill is None:
            fill = sound.fill
        if fill is None:
            gap = next(p for p in pieces if not p[2])
            raise ValueError(
                f"frames [{start}, {stop}) include unrecorded frames "
                f"[{gap[0]}, {gap[1]}); pass fill= to write a value there"
            )
        _check_fill(fill, sound.dtype)
        one = np.full((1, len(which)), fill, dtype=sound.dtype)
        silence = encode(one)

    samplerate = max(1, round(sound.samplerate))
    nframes = stop - start
    began = None if sound.start_datetime is None else sound.datetime_at(start)
    # A channel without a name of its own is as nameless in its new place.
    described = tuple(
        Channel(f"ch{new}")
        if sound.channels[i] == Channel(f"ch{i}")
        else sound.channels[i]
        for new, i in enumerate(which)
    )
    metadata = dict(sound.metadata)

    def text(key: str) -> str:
        value = metadata.get(key)
        return value if isinstance(value, str) else ""

    from . import __version__

    info = {"IART": text("recordist"), "ICMT": text("notes"), "ICOP": text("copyright")}
    if began is not None:
        info["ICRD"] = f"{began:%Y-%m-%d}"
    info["ISFT"] = f"sound {__version__}"
    recordist = text("recordist")
    chunks = _bext_chunk(
        description=text("description"),
        originator=recordist if recordist.isascii() and len(recordist) <= 32 else "",
        start=began,
        samplerate=samplerate,
        coding_history=_coding_history(
            sound, leaves, start, stop, encoding, len(which), samplerate
        )
        + (
            f"T=explicit encoding {encoding}; clip={clip}"
            + ("; PCM rounding ties-to-even" if encoding.startswith("PCM_") else "")
            + "\r\n"
            if explicit_encoding
            else ""
        ),
    )
    chunks += _info_chunk({key: value for key, value in info.items() if value})
    chunks += _ixml_chunk(described, text("notes"), metadata.get("location"))
    header = _header(encoding, len(which), samplerate, nframes, chunks, _riff_limit)

    framesize = len(which) * _ENCODINGS[encoding][1] // 8
    blockframes = max(1, _BLOCK_BYTES // framesize)
    with paired_save(path, overwrite=overwrite) as transaction:
        new = transaction.stage(path)
        done = 0
        with new.open("xb") as f:
            f.write(header)
            for first, end, recorded in pieces:
                for at in range(first, end, blockframes):
                    count = min(blockframes, end - at)
                    if recorded:
                        block = sound.read_frames(at, count, selected)
                        f.write(encode(block))
                    else:
                        f.write(silence * count)
                    done += count
                    if progress is not None:
                        progress(done, nframes)
            if (nframes * framesize) % 2:
                f.write(b"\x00")
            f.flush()
            os.fsync(f.fileno())

        # What the file says for itself, and so what a sidecar has to add.
        with AudioFile(new) as written:
            if written.nframes != nframes or written.nchannels != len(which):
                raise RuntimeError(f"what was written to {new} is not what was meant")
            lost = _what_is_lost(written, sound.samplerate, began, described, metadata)
        wanted = bool(lost) if sidecar is None else sidecar
        new_sidecar = None
        if wanted:
            try:
                description = Sidecar(segments=(Segment((path.name,)),), **lost)
            except ValueError as e:
                raise ValueError(
                    f"the sidecar that {path.name} needs cannot be written: {e}"
                ) from e
            new_sidecar = transaction.stage(sidecar_path)
            with new_sidecar.open("x", encoding="utf-8", newline="") as stream:
                stream.write(_sidecar_text(description))
                stream.flush()
                os.fsync(stream.fileno())
        transaction.commit(sidecar=new_sidecar is not None)
        return WriteResult(path, sidecar_path if new_sidecar is not None else None)
