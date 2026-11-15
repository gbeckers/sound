"""Give an MP3 file the frame count that it does not store.

An MP3 file is a sequence of MPEG audio frames and has no header of its own.
Encoders usually put the number of frames in a "Xing" or "Info" tag inside a
silent first frame. Without that tag a decoder can only guess the length from
the file size and the bitrate of the first frame, and libsndfile does not let
anyone read beyond its guess: with a variable bitrate, part of the recording
can be out of reach.

The frames themselves are easy to count, as each starts with a four-byte
header that tells how long it is. :func:`scan` does that, and
:class:`SplicedFile` presents the file to libsndfile with a first frame added
that holds the count. Nothing is written to disk.

Only MPEG layer III is handled; nothing else carries such a tag.
"""

from __future__ import annotations

import io
import mmap
import struct
from pathlib import Path
from typing import NamedTuple

_V1, _V2, _V25 = 3, 2, 0  # the version bits of a frame header
_BITRATES = {  # kbit/s per bitrate index, layer III
    True: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    False: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_SAMPLERATES = {
    _V1: (44100, 48000, 32000),
    _V2: (22050, 24000, 16000),
    _V25: (11025, 12000, 8000),
}
_INFO_BITRATE_INDEX = 9  # 128 or 80 kbit/s: a frame with room for the tag
_SEARCH_LIMIT = 1 << 20  # how far past the tags the first frame may lie


class _Frame(NamedTuple):
    size: int  # bytes, header included
    stream: tuple[int, int]  # version bits and samplerate: fixed within a file
    tag_offset: int  # where a Xing/Info tag would start


def _frame(header: bytes) -> _Frame | None:
    """Decode a layer III frame header, or ``None`` if it is not one."""
    if len(header) < 4 or header[0] != 0xFF or header[1] & 0xE6 != 0xE2:
        return None  # no sync word, or not layer III
    version = (header[1] >> 3) & 3
    bitrate_index = header[2] >> 4
    samplerate_index = (header[2] >> 2) & 3
    if version == 1 or bitrate_index in (0, 15) or samplerate_index == 3:
        return None  # reserved values, or "free format" with unknown size
    v1 = version == _V1
    samplerate = _SAMPLERATES[version][samplerate_index]
    bitrate = _BITRATES[v1][bitrate_index] * 1000
    padding = (header[2] >> 1) & 1
    size = (144 if v1 else 72) * bitrate // samplerate + padding
    mono = header[3] >> 6 == 3
    side_info = (17 if mono else 32) if v1 else (9 if mono else 17)
    crc = 0 if header[1] & 1 else 2
    return _Frame(size, (version, samplerate), 4 + crc + side_info)


def _id3v2_end(data: mmap.mmap) -> int:
    """Offset just after the ID3v2 tags at the start of the file."""
    pos = 0
    while data[pos : pos + 3] == b"ID3" and len(data) >= pos + 10:
        size = 0
        for byte in data[pos + 6 : pos + 10]:  # 4 × 7 bits
            size = (size << 7) | (byte & 0x7F)
        footer = 10 if data[pos + 5] & 0x10 else 0
        pos += 10 + size + footer
    return pos


def _find_frames(data: mmap.mmap, start: int, stop: int) -> int:
    """Offset in ``[start, stop)`` where two frames follow each other, or -1.

    One header is only four bytes, so it turns up by chance in other data; two
    in a row that agree with each other do not.
    """
    pos = data.find(b"\xff", start, stop)
    while pos != -1:
        frame = _frame(data[pos : pos + 4])
        if frame is not None:
            following = _frame(data[pos + frame.size : pos + frame.size + 4])
            if following is not None and following.stream == frame.stream:
                return pos
        pos = data.find(b"\xff", pos + 1, stop)
    return -1


class Mp3Layout(NamedTuple):
    """Where the audio frames of an MP3 file are, and how many there are."""

    tags_end: int  # offset just after the leading ID3v2 tags
    first_frame: int  # offset of the first audio frame
    nframes: int  # MPEG frames, each 1152 or 576 audio frames long
    has_info_frame: bool  # the first frame is a Xing/Info tag already
    info_frame: bytes  # a first frame that says ``nframes``


def scan(path: str | Path) -> Mp3Layout | None:
    """Count the MPEG frames in an MP3 file.

    Only frame headers are read; nothing is decoded. Returns ``None`` if the
    file is not a plain run of layer III frames between tags, in which case
    counting them says little about what a decoder will make of it.
    """
    with open(path, "rb") as fh:
        try:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:  # empty file
            return None
        with data:
            return _scan(data)


def _scan(data: mmap.mmap) -> Mp3Layout | None:
    tags_end = _id3v2_end(data)
    first = _find_frames(data, tags_end, tags_end + _SEARCH_LIMIT)
    if first == -1:
        return None
    header = data[first : first + 4]
    first_frame = _frame(header)
    assert first_frame is not None
    # The tag follows the side information; whether a CRC counts as part of
    # that differs between encoders.
    start = first + first_frame.tag_offset
    tags = {data[start + skip : start + skip + 4] for skip in (0, -2, 2)}
    has_info_frame = not tags.isdisjoint((b"Xing", b"Info"))

    sizes: dict[bytes, int] = {}  # by the header bytes that determine it
    pos, nframes, end = first, 0, len(data)
    while pos + 4 <= end:
        key = data[pos : pos + 3]
        size = sizes.get(key)
        if size is None:
            frame = _frame(data[pos : pos + 4])
            if frame is None or frame.stream != first_frame.stream:
                break
            size = sizes[key] = frame.size
        if pos + size > end:
            break  # last frame is cut short
        nframes += 1
        pos += size
    if _find_frames(data, pos, end) != -1:
        return None  # frames, something else, and frames again

    # Same kind of frame as the others, without CRC or padding, and with a
    # bitrate that makes it large enough to hold the tag.
    info_header = bytes(
        [
            0xFF,
            header[1] | 1,
            (_INFO_BITRATE_INDEX << 4) | (header[2] & 0x0C),
            header[3],
        ]
    )
    info = _frame(info_header)
    assert info is not None
    body = bytearray(info.size)
    body[:4] = info_header
    # "Xing", a flag saying that a frame count follows, and the count
    body[info.tag_offset : info.tag_offset + 12] = struct.pack(
        ">4sII", b"Xing", 1, nframes
    )
    return Mp3Layout(tags_end, first, nframes, has_info_frame, bytes(body))


class SplicedFile:
    """Read-only file object that serves stretches of a file and literal bytes.

    ``parts`` are in the order in which they are served; each is either
    ``bytes`` or a ``(start, stop)`` range of the file at ``path``. Has what
    ``soundfile`` needs of a file object: ``readinto``, ``seek`` and ``tell``.

    The file is memory-mapped: a decoder asks for a few bytes at a time, many
    thousands of times, and this keeps each of those cheap.
    """

    def __init__(self, path: str | Path, parts: list[bytes | tuple[int, int]]) -> None:
        with open(path, "rb") as fh:
            self._map: mmap.mmap | None = mmap.mmap(
                fh.fileno(), 0, access=mmap.ACCESS_READ
            )
        self._parts: list[tuple[int, int, bytes | int]] = []  # start, stop, source
        pos = 0
        for part in parts:
            if isinstance(part, bytes):
                source: bytes | int = part
                length = len(part)
            else:
                source = part[0]
                length = part[1] - part[0]
            if length > 0:
                self._parts.append((pos, pos + length, source))
                pos += length
        self._size = pos
        self._pos = 0

    @classmethod
    def with_info_frame(cls, path: str | Path, layout: Mp3Layout) -> SplicedFile:
        """``path`` with ``layout.info_frame`` put in front of its audio.

        What lies between the leading tags and the first frame is left out:
        libsndfile does not recognise the file if that is another tag.
        """
        size = Path(path).stat().st_size
        return cls(
            path,
            [(0, layout.tags_end), layout.info_frame, (layout.first_frame, size)],
        )

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            offset += self._pos
        elif whence == io.SEEK_END:
            offset += self._size
        self._pos = max(0, offset)
        return self._pos

    def read(self, size: int = -1) -> bytes:
        if self._map is None:
            raise ValueError("read of closed file")
        stop = self._size if size < 0 else min(self._size, self._pos + size)
        out = []
        for part_start, part_stop, source in self._parts:
            lo, hi = max(self._pos, part_start), min(stop, part_stop)
            if lo >= hi:
                continue
            if isinstance(source, bytes):
                out.append(source[lo - part_start : hi - part_start])
            else:
                offset = source - part_start
                out.append(self._map[lo + offset : hi + offset])
        data = out[0] if len(out) == 1 else b"".join(out)
        self._pos += len(data)
        return data

    def readinto(self, buffer) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def close(self) -> None:
        if self._map is not None:
            self._map.close()
            self._map = None
