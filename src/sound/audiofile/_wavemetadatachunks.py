from __future__ import annotations

import datetime
import re
import struct
import uuid
from dataclasses import dataclass
from typing import Any, ClassVar
from xml.etree import ElementTree as ET

from ._waveformat import waveformatid

RIFF_HEADER_SIZE = 12
SUBCHUNK_HEADER_SIZE = 8


class MalformedChunkError(Exception):
    """
    Raised when a chunk's bytes don't match the spec.

    Identifies the chunk by `chunk_id` and `offset` (byte offset from chunk start).
    """

    def __init__(
        self, chunk_id: str, offset: int | None, message: str | None = None
    ) -> None:
        self.chunk_id = chunk_id
        self.offset = offset
        full = f"Malformed '{chunk_id}' chunk at offset {offset}"
        if message:
            full += f": {message}"
        super().__init__(full)


class WAVEMetaDataChunkRegistry:
    """
    Registry mapping metadata chunk IDs to handler classes.

    Class-level registrations (via ``@WAVEMetaDataChunkRegistry.register``) are shared
    across all instances as defaults. Each instance gets its own copy of the registry,
    so custom handlers can be added to one :class:`RIFFWAVE` object without affecting
    others.
    """

    _class_registry: ClassVar[dict[str, type[WAVEMetaDataChunk]]] = {}

    def __init__(self) -> None:
        self._registry = dict(self._class_registry)

    @classmethod
    def register(cls, chunkid: str):
        """Decorator that registers a handler class for the given chunk ID."""

        def decorator(chunk_class: type[WAVEMetaDataChunk]):
            cls._class_registry[chunkid.strip()] = chunk_class
            return chunk_class

        return decorator

    def get(self, chunkid: str) -> type[WAVEMetaDataChunk]:
        """Return the handler class for chunkid, or WAVEMetaDataChunk if unknown."""
        return self._registry.get(chunkid.strip(), WAVEMetaDataChunk)

    def add(self, chunkid: str, chunk_class: type[WAVEMetaDataChunk]) -> None:
        """Register a custom handler on this instance only."""
        self._registry[chunkid.strip()] = chunk_class


def _clean(s: str | None) -> str | None:
    """Strip whitespace + nulls; return None for empty strings."""
    if s is None:
        return None
    s = s.strip().rstrip("\x00").strip()
    return s or None


class WAVEMetaDataChunk:
    """
    A RIFF chunk that represents WAVE metadata, which are assumed to be small enough to
    completely represented as a bytes object in memory.

    This class can be subclassed to define specific chunk types, which can be registered
    with the :class:`WAVEMetaDataChunkRegistry`.
    """

    _fields: tuple[str, ...] = ()

    def __init__(self, chunkbytes: bytes) -> None:
        self._chunkbytes = chunkbytes
        self._chunksize = len(chunkbytes)
        chunkheader = chunkbytes[:SUBCHUNK_HEADER_SIZE]
        id_, self._bodysize = struct.unpack("<4sI", chunkheader)
        self._id = id_.decode("ascii")
        if self._bodysize == 0xFFFFFFFF:
            # RF64/BW64 sentinel: header size field is unreliable; the true
            # size has already been resolved (from ds64) by the caller and
            # passed in as `size`. Trust it.
            self._bodysize = self._chunksize - SUBCHUNK_HEADER_SIZE
        elif self._bodysize != self._chunksize - SUBCHUNK_HEADER_SIZE:
            raise ValueError(
                f"Chunk size ({self._chunksize}) does not equal "
                f"chunk header ({SUBCHUNK_HEADER_SIZE}) + body in chunk with "
                f"id '{self._id}'"
                f"({self._bodysize}) sizes"
            )

    @property
    def id(self) -> str:
        """The identifier of the RIFF chunk."""
        return self._id

    @property
    def chunksize(self) -> int:
        """
        The size of the RIFF chunk in bytes.

        Includes the header.
        """
        return self._chunksize

    @property
    def bodysize(self) -> int:
        """The size of the body data within the chunk."""
        return self._bodysize

    @property
    def body(self) -> bytes:
        """The raw byte data of the body of the chunk."""
        return self._chunkbytes[SUBCHUNK_HEADER_SIZE:]

    def read_bytes(self, start: int = 0, size: int | None = None):
        """
        Reads a specific number of bytes from the chunk body starting at a given
        position.

        Args:
            start (int): The starting position, relative to the beginning subchunk
            body, from which to begin reading. Defaults to 0.
            size (int | None): The number of bytes to read. If not provided, defaults
            to the body size of the subchunk.

        Returns:
            bytes: The bytes read from the source.
        """
        size = size or self._bodysize
        return self._chunkbytes[
            SUBCHUNK_HEADER_SIZE + start : SUBCHUNK_HEADER_SIZE + start + size
        ]

    def to_dict(self) -> dict:
        return dict((f, getattr(self, f)) for f in self._fields)

    def __repr__(self) -> str:
        return f"<RIFF chunk '{self.id}' (unknown type), body size: {self._bodysize} bytes>"

    def __str__(self) -> str:
        s = self.__repr__()
        for f in self._fields:
            s += f"\n\t{f}: {getattr(self, f)}"
        return s


class FmtChunkWAVEFORMAT(WAVEMetaDataChunk):
    """
    Represents the 'fmt ' chunk in a RIFFWAVE audio file format.

    This class provides properties to extract and interpret various audio format
    attributes from the oldest version of 'fmt ' chunk of a WAVE file (WAVEFORMAT),
    which is 14 bytes long and contains five fields: formattag, nchannels,
    samplerate, avgbyterate, and blocksize.

    This is the simplest WAVE format. Its is considered obsolete but may still be
    found in the wild. Newer formats are extensions of this format, so this class
    is also used as a base class for superseding formats (WAVEFORMATPCM,
    WAVEFORMATEX, WAVEFORMATEXTENSIBLE).
    """

    # https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/ns-mmeapi-waveformat
    _fmtversion = "WAVEFORMAT"
    _fields = WAVEMetaDataChunk._fields + (
        "formattag",
        "nchannels",
        "samplerate",
        "avgbyterate",
        "blocksize",
        "nbitspersample",
    )

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        (
            self._formattag,
            self._nchannels,
            self._samplerate,
            self._avgbyterate,
            self._blocksize,
        ) = struct.unpack("<HHIIH", self.read_bytes(0, 14))

    @property
    def formattag(self) -> int:
        """
        A number indicating the WAVE format category of the file.

        Typical values are 1, signifying uncompressed Pulse Code Modulation (PCM), or 3,
        signifying IEEE float (FLOAT/DOUBLE).
        """
        return self._formattag

    @property
    def nchannels(self) -> int:
        """The number of channels represented in the waveform data, such as 1 or mono or
        2 for stereo.
        """
        return self._nchannels

    @property
    def samplerate(self) -> int:
        """The sample rate in samples per second."""
        return self._samplerate

    @property
    def avgbyterate(self) -> int:
        """The average number of bytes per second at which the waveform data should be
        transferred.
        """
        return self._avgbyterate

    @property
    def blocksize(self) -> int:
        """
        The block (align) size of waveform data, which is the total size, in bytes, of a
        single sample frame of audio.

        It represents the smallest indivisible chunk of data required to play one point
        in time across all channels
        """
        return self._blocksize

    @property
    def nbitspersample(self) -> int:
        """
        Number of bits per sample, derived from blocksize and nchannels.

        WAVEFORMAT (14-byte fmt) has no explicit wBitsPerSample field. Because this
        format was only ever used for PCM, blocksize equals nchannels × (nbitspersample
        / 8), so the value is recoverable. Returns 0 when nchannels is 0 to avoid
        division by zero.
        """
        if self._nchannels == 0:
            return 0
        return (self._blocksize // self._nchannels) * 8

    def __repr__(self) -> str:
        return f"<RIFF/WAVE chunk 'fmt' ({self._fmtversion})>"

    def __str__(self) -> str:
        s = self.__repr__()
        s += f"\n\tformattag: 0x{self.formattag:04x}"
        s += f"\n\tnchannels: {self.nchannels}"
        s += f"\n\tsamplerate: {self.samplerate}"
        s += f"\n\tavgbyterate: {self.avgbyterate}"
        s += f"\n\tblocksize: {self.blocksize}"
        s += f"\n\tnbitspersample: {self.nbitspersample}"
        return s


class FmtChunkPCMWAVEFORMAT(FmtChunkWAVEFORMAT):
    """
    Represents the 'fmt ' chunk in a WAVE audio file format.

    This class provides properties to extract and interpret various audio format
    attributes from the PCMWAVEFORMAT version of the 'fmt ' chunk of a WAVE
    file (superseding WAVEFORMAT), which is 16 bytes long and contains six
    fields: formattag, nchannels, samplerate, avgbyterate, blocksize, and
    nbitspersample.

    This is a legacy WAVE format, but it is still used for uncompressed PCM
    data. Newer formats are extensions of this format, so this class is also
    used as a base class for superseding formats (WAVEFORMATEX,
    WAVEFORMATEXTENSIBLE).

    The `nbitspersample` field indicates the number of bits of storage per
    sample. Some compression schemes cannot define a value for nbitspersample
    (wBitsPerSample), so this member can be 0. Note that this is not the same
    as the number of bits resolution per sample in the waveform data, which
    is provided by the `validbitspersample` field in WAVEFORMATEXTENSIBLE `fmt`
    chunks.
    """

    # https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/ns-mmeapi-pcmwaveformat
    _fmtversion = "PCMWAVEFORMAT"

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        # nbitspersample attribute is inferred in parent class
        # here it is explicitly specified in fmt chunk
        self._nbitspersample = struct.unpack("<H", self.read_bytes(14, 2))[0]

    @property
    def nbitspersample(self) -> int:
        """
        The `nbitspersample` (wBitsPerSample) field indicates the number of bits of
        storage per sample.

        Some compression schemes cannot define a value for nbitspersample , so this
        member can be 0. Note that this is not the same as the number of bits resolution
        per sample in the waveform data, which is provided by the `validbitspersample`
        field in WAVEFORMATEXTENSIBLE `fmt` chunks.
        """
        return self._nbitspersample


class FmtChunkWAVEFORMATEX(FmtChunkPCMWAVEFORMAT):
    """
    Represents the 'fmt ' chunk in a WAVE audio file format.

    This class provides properties to extract and interpret various audio format
    attributes from the WAVEFORMATEX version of the 'fmt ' chunk of a WAVE
    file (superseding PCMWAVEFORMAT), which is at least 18 bytes long and
    contains seven fields: formattag, nchannels, samplerate, avgbyterate,
    blocksize, nbitspersample and extensionsize.

    This is a legacy WAVE format superseded by WAVEFORMATEXTENSIBLE.
    This class is also used as a base class for WAVEFORMATEXTENSIBLE.

    Supports floating point formats.
    """

    # https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/ns-mmeapi-waveformatex
    _fmtversion = "WAVEFORMATEX"
    _fields = FmtChunkPCMWAVEFORMAT._fields + ("extensionsize",)

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        self._extensionsize = struct.unpack("<H", self.read_bytes(16, 2))[0]

    @property
    def extensionsize(self) -> int:
        """Number of extra format bytes to follow in the format chunk."""
        return self._extensionsize

    def __str__(self) -> str:
        s = self.__repr__()
        s += f"\n\tformattag: 0x{self.formattag:04x}"
        s += f"\n\tnchannels: {self.nchannels}"
        s += f"\n\tsamplerate: {self.samplerate}"
        s += f"\n\tavgbyterate: {self.avgbyterate}"
        s += f"\n\tblocksize: {self.blocksize}"
        s += f"\n\tnbitspersample: {self.nbitspersample}"
        s += f"\n\textensionsize: {self.extensionsize}"
        return s


class FmtChunkWAVEFORMATEXTENSIBLE(FmtChunkWAVEFORMATEX):
    """
    Represents the 'fmt ' chunk in a WAVE audio file format.

    This class provides properties to extract and interpret various audio format
    attributes from the WAVEFORMATEXTENSIBLE version of the 'fmt ' chunk of a
    WAVE file (superseding WAVEFORMATEX), which is 22 bytes long and
    contains 10 fields: formattag, nchannels, samplerate, avgbyterate,
    blocksize, nbitspersample, extensionsize, validbitspersample,
    channelmask, and subformat.

    In WAVE_FORMAT_PCM encoding, the `nbitspersample` value can be any integer
    multiple of 8 and represents the container size, not necessarily the
    sample size; for example, a 20-bit sample size is in a 24-bit container. The
    `validbitspersample` value indicates the precision of bits per sample. For
    example, if the format uses 20-bit samples, wBitsPerSample must be at least
    24, but wValidBitsPerSample is 20.
    """

    # https://learn.microsoft.com/en-us/windows/win32/api/mmreg/ns-mmreg-waveformatextensible
    _fmtversion = "WAVEFORMATEXTENSIBLE"
    _fields = FmtChunkWAVEFORMATEX._fields + (
        "validbitspersample",
        "channelmask",
        "subformat",
    )

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        (self._validbitspersample, self._channelmask, uuidbytes) = struct.unpack(
            "<HI16s", self.read_bytes(18, 22)
        )
        self._subformat = uuid.UUID(bytes_le=uuidbytes)

    @property
    def validbitspersample(self) -> int:
        """
        Valid number of bits per sample.

        Defines the sample resolution of the file.
        """
        return self._validbitspersample

    @property
    def channelmask(self) -> int:
        """Channel mask. Defines which channels are present in the file.
        0x00000000 = all channels present, 0xFFFFFFFF = all channels absent."""
        return self._channelmask

    @property
    def subformat(self) -> uuid.UUID:
        """
        Subformat GUID.

        Defines the specific format of the file. See
        https://www.microsoft.com/en-us/download/confirmation.aspx?id=22730
        """
        return self._subformat

    def __str__(self) -> str:
        s = self.__repr__()
        s += f"\n\tformattag: {self.formattag:#06x}"
        s += f"\n\tnchannels: {self.nchannels}"
        s += f"\n\tsamplerate: {self.samplerate}"
        s += f"\n\tavgbyterate: {self.avgbyterate}"
        s += f"\n\tblocksize: {self.blocksize}"
        s += f"\n\tnbitspersample: {self.nbitspersample}"
        s += f"\n\textensionsize: {self.extensionsize}"
        s += f"\n\tvalidbitspersample: {self.validbitspersample}"
        s += f"\n\tchannelmask: {self.channelmask:#010x}"
        s += f"\n\tsubformat: {self.subformat}"
        return s


type FmtChunk = (
    FmtChunkWAVEFORMAT
    | FmtChunkPCMWAVEFORMAT
    | FmtChunkWAVEFORMATEX
    | FmtChunkWAVEFORMATEXTENSIBLE
)


@WAVEMetaDataChunkRegistry.register("fmt")
def FmtChunkDispatcher(chunkbytes: bytes) -> FmtChunk:
    """
    Dispatches to the appropriate FmtChunk subclass based on the fmt chunk length and
    formattag.

    This is to accommodate for the different WAVE formats that have been defined over
    the years.
    """
    if len(chunkbytes) == 22:
        return FmtChunkWAVEFORMAT(chunkbytes=chunkbytes)
    elif len(chunkbytes) == 24:
        return FmtChunkPCMWAVEFORMAT(chunkbytes=chunkbytes)
    elif (
        struct.unpack(
            "<H", chunkbytes[SUBCHUNK_HEADER_SIZE : SUBCHUNK_HEADER_SIZE + 2]
        )[0]
        == waveformatid["WAVE_FORMAT_EXTENSIBLE"]
    ):
        return FmtChunkWAVEFORMATEXTENSIBLE(chunkbytes=chunkbytes)
    else:
        return FmtChunkWAVEFORMATEX(chunkbytes=chunkbytes)


@WAVEMetaDataChunkRegistry.register("ds64")
class Ds64Chunk(WAVEMetaDataChunk):
    _fields = WAVEMetaDataChunk._fields + (
        "riffbodysize",
        "datachunkbodysize",
        "samplecount",
        "tablelength",
        "table",
    )

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        (
            self._riffbodysize,
            self._datachunkbodysize,
            self._samplecount,
            self._tablelength,
        ) = struct.unpack("<QQQI", self.read_bytes(0, 28))

        self._table: dict[str, int] = {}
        table = self._table
        if self._tablelength > 0:
            pos = 28
            for _ in range(self._tablelength):
                entryid, entrysize = struct.unpack("<4sQ", self.read_bytes(pos, 12))
                table[entryid.decode("ascii")] = entrysize
                pos += 12

    @property
    def riffbodysize(self) -> int:
        """
        True size of the entire file minus 8 bytes.

        Replaces the RIFF chunk size field (which is set to 0xFFFFFFFF)
        """
        return self._riffbodysize

    @property
    def datachunkbodysize(self) -> int:
        """
        True size of the data chunk.

        Replaces the 32-bit size in the data chunk header
        """
        return self._datachunkbodysize

    @property
    def samplecount(self) -> int:
        """
        Sample count of `fact`.

        0 if not present (BW64 files).
        """
        return self._samplecount

    @property
    def tablelength(self) -> int:
        """
        Number of extra entries.

        If 0, only the main fields are used
        """
        return self._tablelength

    @property
    def table(self) -> dict:
        """Dictionary of extra entries."""
        return self._table

    @classmethod
    def from_parameters(
        cls,
        riffbodysize: int,
        datachunkbodysize: int,
        samplecount: int = 0,
        chunks: dict[str, int] | None = None,
    ) -> Ds64Chunk:
        tablesize = 0 if chunks is None else len(chunks)
        b = struct.pack(
            "<QQQI", riffbodysize, datachunkbodysize, samplecount, tablesize
        )
        if chunks is not None:
            for chunkid, size in chunks.items():
                b += struct.pack("<4sQ", chunkid.encode("ascii"), size)
        chunksize = len(b)
        b = struct.pack("<4sI", b"ds64", chunksize) + b
        return cls(chunkbytes=b)

    def __repr__(self) -> str:
        return "<RIFF/WAVE chunk 'ds64'>"


# YYYY<sep>MM<same sep>DD
_DATE_RE = re.compile(
    r"""
    ^
    (\d{4})          # year
    (\D)             # separator (any non-digit)
    (\d{1,2})        # month
    \2               # same separator again
    (\d{1,2})        # day
    $
    """,
    re.VERBOSE,
)


def parse_bext_origination_date(value: str) -> datetime.date | None:
    """
    Parse a BEXT origination date field into a datetime.date.

    According to version 1 of BWF specification:

    "Ten ASCII characters containing the date of creation of the audio sequence.
    The format is “yyyy-mm-dd” (year-month-day).
    Year is defined from 0000 to 9999
    Month is define from 1 to 12
    Day is defined from 1 to 28,29,30 or 31
    The separator between the items can be anything but it is recommended that one of the
    following characters is used: ‘-‘ hyphen Tech 3285 ‘_’ underscore ‘:’ colon ‘ ’ space ‘.’ stop"

    Version 2 of the same specification adds:

    "The format shall be « ‘,year’,-,’month,’-‘,day,’» *with 4 characters for
    the year and 2 characters per other item*.

    Returns:
        datetime.date on success
        None on failure

    """

    if not value:
        return None

    value = value.strip()

    m = _DATE_RE.fullmatch(value)
    if not m:
        return None

    year, _sep, month, day = m.groups()

    try:
        return datetime.date(int(year), int(month), int(day))
    except ValueError:
        return None


# H(H)<sep>M(M)<same sep>S(S)
_TIME_RE = re.compile(
    r"""
    ^
    (\d{1,2})          # year
    (\D)             # separator (any non-digit)
    (\d{1,2})        # month
    \2               # same separator again
    (\d{1,2})        # day
    $
    """,
    re.VERBOSE,
)


def parse_bext_origination_time(value: str) -> datetime.time | None:
    """
    Parse a BEXT origination time field into a datetime.date.

    According to version 1 of BWF specification:

    "Eight ASCII characters containing the time of creation of the audio sequence.
    The format is “hh-mm-ss” (hours-minutes-seconds).
    Hour is defined from 0 to 23.
    Minute and second are defined from 0 to 59.
    The separator between the items can be anything but it is recommended that one of the
    following characters is used: ‘-‘ hyphen ‘_’ underscore ‘:’ colon ‘ ’ space ‘.’ stop"

    Version 2 of the same specification adds:

    "The format shall be « ‘hour’-‘minute’-‘second’» with 2 characters per item"

    Returns:
        datetime.date on success
        None on failure

    """
    if not value:
        return None

    value = value.strip()

    m = _TIME_RE.fullmatch(value)
    if not m:
        return None

    hour, _sep, minute, second = m.groups()

    try:
        return datetime.time(int(hour), int(minute), int(second))
    except ValueError:
        return None


class BextChunkV0(WAVEMetaDataChunk):
    """BWF Broadcast Audio Extension Chunk, version 0

    see: https://tech.ebu.ch/docs/tech/tech3285.pdf
    see: https://www.digitizationguidelines.gov/guidelines/digitize-embedding.html

    bext chunk contains metadata on recording.
    """

    _fields = WAVEMetaDataChunk._fields + (
        "description",
        "originator",
        "originatorreference",
        "originationdate",
        "originationtime",
        "timereference",
        "version",
        "reserved",
        "codinghistory",
    )

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        codinghistorysize = self._bodysize - (256 + 32 + 32 + 10 + 8 + 8 + 2 + 254)
        body = self.read_bytes(0, self._bodysize)
        (
            self._description,
            self._originator,
            self._originatorreference,
            self._originationdate,
            self._originationtime,
            self._timereference,
            self._version,
            self._reserved,
            self._codinghistory,
        ) = struct.unpack(f"<256s32s32s10s8sQH254s{codinghistorysize}s", body)

    @property
    def description(self) -> str:
        """ASCII string (maximum 256 characters) containing a free description
        of the sequence. To help applications that only display a short
        description, it is recommended that a résumé of the description is
        contained in the first 64 characters (padded with Nulls), and the last
        192 characters are used for details.

        """
        return self._description.rstrip(b"\x00").decode("ascii", errors="replace")

    @property
    def originator(self) -> str:
        """ASCII string (maximum 32 characters) containing the name of the
        originator/producer of the audio file."""
        return self._originator.rstrip(b"\x00").decode("ascii", errors="replace")

    @property
    def originatorreference(self) -> str:
        """ASCII string (maximum 32 characters) containing a non-ambiguous
        reference allocated by the originating organization."""
        return self._originatorreference.rstrip(b"\x00").decode(
            "ascii", errors="replace"
        )

    @property
    def originationdate(self) -> datetime.date | None:
        """Date of creation of the audio sequence. This is understood to mean
        the local date in the timezone for the archival entity."""
        d = _clean(self._originationdate.decode("ascii", errors="replace"))
        if d:
            return parse_bext_origination_date(d)
        else:
            return None

    @property
    def originationtime(self) -> datetime.time | None:
        """Time of creation of the audio sequence. This is understood to mean
        the local time in the timezone for the archival entity."""
        t = _clean(self._originationtime.decode("ascii", errors="replace"))
        if t:
            return parse_bext_origination_time(t)
        else:
            return None

    @property
    def timereference(self) -> int:
        """Timecode of the sequence. It is a 64-bit value which contains the
        first sample count since midnight. The number of samples per second
        depends on the sample frequency."""
        return self._timereference

    @property
    def version(self) -> int:
        """An unsigned binary number giving the version of the BWF. The number
        is particularly relevant for the carriage of the UMID and loudness
        information"""
        return self._version

    @property
    def reserved(self) -> bytes:
        """254 bytes reserved for extensions."""
        return self._reserved

    @property
    def codinghistory(self) -> str | None:
        """Non-restricted ASCII characters, containing a collection of strings
        terminated by CR/LF. Each string contains a description of a coding
        process applied to the audio data. Each new coding application is
        required to add a new string with the appropriate information. This
        information must contain the type of sound (PCM or MPEG) with its
        specific parameters: PCM: mode (mono, stereo), size of the sample
        (8, 16 bits) and sample frequency: MPEG : sample frequency, bit-rate,
        layer (I or II) and the mode (mono, stereo, joint stereo or dual
        channel). It is recommended that the manufacturers of the coders
        provide an ASCII string for use in the coding history."""
        return _clean(self._codinghistory.decode("ascii"))

    def __repr__(self) -> str:
        return f"<RIFF/WAVE chunk 'bext' (v{self._version})>"

    def __str__(self):
        s = f"{self.__repr__()}\n"
        regex = re.compile("\r\n")
        repl = "\n    "
        for field in self._fields:
            val = getattr(self, field)
            if isinstance(val, str):
                val = regex.sub(repl, val)
                val = f"{repl}'{val}" if "\n" in val else f"'{val}"
                s = f"{s}  {field}: " + val.rstrip(repl) + "'\n"
            else:
                s = f"{s}  {field}: {val}\n"
        return s


class BextChunkV1(BextChunkV0):
    """BWF Broadcast Audio Extension Chunk, version 1

    see: https://tech.ebu.ch/docs/tech/tech3285.pdf
    see: https://www.digitizationguidelines.gov/guidelines/digitize-embedding.html

    bext chunk contains metadata on recording. It is relatively well-supported,
    and used by at least some field recorders (e.g. Sound Devices 7-series
    recorders).

    Version 1 differs from Version 0 only in that 64 of the 254 Reserved bytes
    in Version 0 are used to contain a SMPTE UMID.

    """

    _fields = BextChunkV0._fields + ("umid",)

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        # the first 64 bytes in the reserved field are now used for the UMID
        umidoffset = 256 + 32 + 32 + 10 + 8 + 8 + 2
        self._umid = self.read_bytes(umidoffset, 64).hex()
        self._reserved = self.read_bytes(umidoffset + 64, 254 - 64)

    @property
    def umid(self) -> str:
        """64-byte unique identifier for the audio sequence. This is a UUID
        (Universally Unique Identifier) as defined in RFC 4122. The UMID is
        intended to be used to uniquely identify the audio sequence."""
        return self._umid


class BextChunkV2(BextChunkV1):
    _fields = BextChunkV1._fields + (
        "loudnessvalue",
        "loudnessrange",
        "maxtruepeaklevel",
        "maxmomentaryloudness",
        "maxshorttermloudness",
    )

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        loudnessoffset = 256 + 32 + 32 + 10 + 8 + 8 + 2 + 64
        (
            self._loudnessvalue,
            self._loudnessrange,
            self._maxtruepeaklevel,
            self._maxmomentaryloudness,
            self._maxshorttermloudness,
        ) = struct.unpack("<hhhhh", self.read_bytes(loudnessoffset, 10))
        self._reserved = self.read_bytes(loudnessoffset + 10, 254 - 64 - 10)

    @property
    def loudnessvalue(self) -> int:
        """A 16-bit signed integer, equal to round (100x the Inegrated Loudness
        Value of the file in LUFS). (Established in version 2.)"""
        return self._loudnessvalue

    @property
    def loudnessrange(self) -> int:
        """A 16-bit signed integer, equal to round (100x the Integrated
        Loudness Range of the file in LU). (Established in version 2.)"""
        return self._loudnessrange

    @property
    def maxtruepeaklevel(self) -> int:
        """A 16-bit signed integer, equal to round (100x the Maximum True Peak
        Value of the file in dBTP). (Established in version 2.)"""
        return self._maxtruepeaklevel

    @property
    def maxmomentaryloudness(self) -> int:
        """A 16-bit signed integer, equal to round (100x the highest value of
        the Momentary Loudness Level of the file in LUFS). (Established in
        version 2.)"""
        return self._maxmomentaryloudness

    @property
    def maxshorttermloudness(self) -> int:
        """A 16-bit signed integer, equal to round (100x the highest value of
        the Short-term Loudness Level of the file in LUFS). (Established in
        version 2.)"""
        return self._maxshorttermloudness


type BextChunk = BextChunkV0 | BextChunkV1 | BextChunkV2

BEXT_VERSION_OFFSET = 346


@WAVEMetaDataChunkRegistry.register("bext")
def BextChunkDispatcher(chunkbytes: bytes) -> BextChunk:
    """
    Dispatches to the appropriate bext chunk subclass based on version field.
    """
    verpos = SUBCHUNK_HEADER_SIZE + BEXT_VERSION_OFFSET
    version = struct.unpack("<H", chunkbytes[verpos : verpos + 2])[0]
    match version:
        case 0:
            return BextChunkV0(chunkbytes=chunkbytes)
        case 1:
            return BextChunkV1(chunkbytes=chunkbytes)
        case 2:
            return BextChunkV2(chunkbytes=chunkbytes)
        case _:
            raise MalformedChunkError(
                "bext", verpos, f"unknown bext version: {version}"
            )


@WAVEMetaDataChunkRegistry.register("fact")
class FactChunk(WAVEMetaDataChunk):
    """WAVE fact chunk: stores the number of sample frames.

    Required for all non-PCM formats (e.g. IEEE float). For 64-bit WAVE files
    the true sample count comes from the ds64 chunk instead.
    """

    _fields = WAVEMetaDataChunk._fields + ("samplecount",)

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        self._samplecount = struct.unpack("<I", self.read_bytes(0, 4))[0]

    @property
    def samplecount(self) -> int:
        """Number of sample frames in the file."""
        return self._samplecount

    def __repr__(self) -> str:
        return f"<RIFF/WAVE chunk 'fact', {self._samplecount} samples>"


@WAVEMetaDataChunkRegistry.register("LIST-INFO")
class ListInfoChunk(WAVEMetaDataChunk):
    """WAVE LIST-INFO chunk: key/value metadata sub-chunks.

    Common INFO IDs:

    IARL 	The location where the subject of the file is archived
    INAM 	Title of the subject of the file (name)
    ICMT 	General comments about the file or its subject
    ICRD 	The date the subject of the file was created (creation date) (e.g., "2022-12-31")
    ICOP 	Copyright information about the file (e.g., "Copyright Some Company 2011")

    Less common INFO IDs:

    IART 	The artist of the original subject of the file
    ICMS 	The name of the person or organization that commissioned the original subject of the file
    IENG 	The name of the engineer who worked on the file
    IGNR 	The genre of the subject
    IKEY 	A list of keywords for the file or its subject
    IMED 	Medium for the original subject of the file
    IPRD 	Name of the title the subject was originally intended for
    ISBJ 	Description of the contents of the file (subject)
    ISFT 	Name of the software package used to create the file
    ISRC 	The name of the person or organization that supplied the original subject of the file
    ISRF 	The original form of the material that was digitized (source form)
    ITCH 	The name of the technician who digitized the subject file
    ICRD 	Date created
    ICMT 	Comment

    The full set is defined in the RIFF specification.
    """

    _fields = WAVEMetaDataChunk._fields + ("info",)

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        self._info = self._parse_info()

    def _parse_info(self) -> dict[str, str]:
        info = {}
        pos = 4  # skip the 4-byte "INFO" list type that opens the body
        while pos + SUBCHUNK_HEADER_SIZE <= self._bodysize:
            subid, subsize = struct.unpack(
                "<4sI", self.read_bytes(pos, SUBCHUNK_HEADER_SIZE)
            )
            subid = subid.decode("ascii").rstrip()
            pos += SUBCHUNK_HEADER_SIZE
            if subsize > 0:
                raw = self.read_bytes(pos, subsize)
                info[subid] = raw.rstrip(b"\x00").decode("latin-1")
            pos += subsize + (subsize % 2)  # body + optional pad to even boundary
        return info

    @property
    def info(self) -> dict[str, str]:
        """Mapping of INFO sub-chunk IDs to their string values."""
        return self._info

    def __repr__(self) -> str:
        return f"<RIFF/WAVE chunk 'LIST-INFO', {len(self._info)} entries>"

    def __str__(self) -> str:
        s = self.__repr__() + "\n"
        for key, value in self._info.items():
            s += f"  {key}: {value!r}\n"
        return s


@WAVEMetaDataChunkRegistry.register("olym")
class OlymChunk(WAVEMetaDataChunk):
    """Olympus PCM recorder metadata from a RIFF ``olym`` chunk.

    Field offsets follow https://exiftool.org/TagNames/Olympus.html#WAV.
    Recorder timestamps have no time zone. Split files can share the same
    start and end timestamps while reporting individual file durations.
    """

    # Observed on an LS-5, including both sample widths at each rate.
    # Do not extrapolate to other recorders or override the WAVE fmt chunk.
    _LS5_FORMATS: ClassVar[dict[int, tuple[int, int]]] = {
        0x31: (44100, 16),
        0x33: (48000, 16),
        0x35: (96000, 16),
        0xB1: (44100, 24),
        0xB3: (48000, 24),
        0xB5: (96000, 24),
    }

    _fields = WAVEMetaDataChunk._fields + (
        "model",
        "filenumber",
        "datetimeoriginal",
        "datetimeend",
        "recordingtime",
        "duration",
        "index_marks_ms",
        "format_code",
        "ls5_format",
    )

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        self._model = self.read_bytes(12, 16)
        self._filenumber = struct.unpack("<I", self.read_bytes(28, 4))[0]
        self._datetimeoriginal = struct.unpack("<12s", self.read_bytes(38, 12))[0]
        self._datetimeend = struct.unpack("<12s", self.read_bytes(50, 12))[0]
        self._recordingtime = struct.unpack("<6s", self.read_bytes(62, 6))[0]
        self._duration = struct.unpack("<I", self.read_bytes(512, 4))[0]

    @property
    def model(self) -> str | None:
        return _clean(self._model.decode("ascii", errors="replace"))

    @property
    def filenumber(self) -> int:
        return int(self._filenumber)

    @staticmethod
    def _timestamp(raw: bytes) -> datetime.datetime | None:
        """Read YYMMDDhhmmss using the existing 2000–2099 convention."""
        if len(raw) != 12 or not raw.isdigit():
            return None
        try:
            return datetime.datetime(
                2000 + int(raw[:2]),
                int(raw[2:4]),
                int(raw[4:6]),
                int(raw[6:8]),
                int(raw[8:10]),
                int(raw[10:12]),
            )
        except ValueError:
            return None

    @property
    def datetimeoriginal(self) -> datetime.datetime | None:
        """Recorder start time to the second, if valid."""
        return self._timestamp(self._datetimeoriginal)

    @property
    def datetimeend(self) -> datetime.datetime | None:
        """Recorder end time to the second, if valid."""
        return self._timestamp(self._datetimeend)

    @property
    def format_code(self) -> int | None:
        """Raw byte at payload offset 676, if present."""
        return int(self.read_bytes(676, 1)[0]) if self.bodysize > 676 else None

    @property
    def ls5_format(self) -> tuple[int, int] | None:
        """Observed LS-5 format (Hz, bits per sample), if recognised."""
        code = self.format_code
        if self.model not in ("LS_5", "LS-5") or code is None:
            return None
        return self._LS5_FORMATS.get(code)

    @property
    def index_marks_ms(self) -> dict[int, int]:
        """Recorded positions in milliseconds keyed by one-based index slot.

        Skip unused slots and any fields absent from a short chunk. A mark
        at zero milliseconds is valid.
        """
        marks = {}
        for slot in range(1, 17):
            offset = 522 + (slot - 1) * 10
            if offset + 4 > self.bodysize:
                break
            position = struct.unpack("<I", self.read_bytes(offset, 4))[0]
            if position != 0xFFFFFFFF:
                marks[slot] = position
        return marks

    @property
    def recordingtime(self) -> str:
        """recording duration string like '011658', second-level precision,
        %H%M%S format"""
        return self._recordingtime.decode("ascii", errors="replace")

    @property
    def duration(self) -> int:
        """recording duration in milliseconds."""
        return int(self._duration)

    def __repr__(self) -> str:
        return f"<RIFF/WAVE chunk 'olym', {self._bodysize} bytes>"


@WAVEMetaDataChunkRegistry.register("PEAK")
class PEAKChunk(WAVEMetaDataChunk):
    """RIFF PEAK subchunk

    https://web.archive.org/web/20081201144551/http://music.calarts.edu/~tre/PeakChunk.htm

    """

    _fields = WAVEMetaDataChunk._fields + ("version", "timestamp", "positionpeak")

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        (self._version, self._timestamp) = struct.unpack("<II", self.read_bytes(0, 8))
        peakpositionlen = self._bodysize - 8
        nchannels = peakpositionlen // 8
        self._positionpeak = struct.unpack(
            "<" + "fI" * nchannels, self.read_bytes(8, peakpositionlen)
        )

    @property
    def version(self) -> int:
        """The version of the PEAK chunk."""
        return self._version

    @property
    def timestamp(self) -> int:
        """This is used to see if the date of the peak data matches the
        modification date of the file. If not, the file should be rescanned for
        new peak data. In number of seconds since 1/1/1970."""
        return self._timestamp

    @property
    def positionpeak(self) -> tuple[tuple[float, int], ...]:
        """A sequence of positionpeak tuples (value, frameno) for every channel.
        These are in the same channel order as the samples are interleaved."""
        peakdata = self._positionpeak
        return tuple((peakdata[i], peakdata[i + 1]) for i in range(0, len(peakdata), 2))


@dataclass(frozen=True)
class CuePoint:
    """One entry from a RIFF cue chunk.

    Attributes:
        id:            Unique label for this cue point (dwName).
        position:      Sample position in the play order (dwPosition).
        chunk_id:      FourCC of the data chunk this point refers to,
                       normally ``"data"``.
        chunk_start:   Byte offset of the start of that data chunk (dwChunkStart).
        block_start:   Byte offset of the block containing this point (dwBlockStart).
        sample_offset: Sample offset from block_start (dwSampleOffset).
    """

    id: int
    position: int
    chunk_id: str
    chunk_start: int
    block_start: int
    sample_offset: int


@WAVEMetaDataChunkRegistry.register("cue")
class CueChunk(WAVEMetaDataChunk):
    """RIFF cue chunk — ordered list of labeled cue points.

    Each :class:`CuePoint` identifies a position in the audio by sample
    frame.  For plain PCM ``"data"`` chunks ``position`` and
    ``sample_offset`` are equal and ``chunk_start`` / ``block_start`` are
    both zero.
    """

    _fields = WAVEMetaDataChunk._fields + ("cuepoints",)

    _POINT_FMT = "<II4sIII"  # dwName, dwPosition, fccChunk, dwChunkStart, dwBlockStart, dwSampleOffset
    _POINT_SIZE = struct.calcsize(_POINT_FMT)

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        ncue = struct.unpack("<I", self.read_bytes(0, 4))[0]
        points = []
        for i in range(ncue):
            pos = 4 + i * self._POINT_SIZE
            raw = self.read_bytes(pos, self._POINT_SIZE)
            name, position, fcc, chunk_start, block_start, sample_offset = (
                struct.unpack(self._POINT_FMT, raw)
            )
            points.append(
                CuePoint(
                    id=name,
                    position=position,
                    chunk_id=fcc.rstrip(b"\x00").decode("ascii", errors="replace"),
                    chunk_start=chunk_start,
                    block_start=block_start,
                    sample_offset=sample_offset,
                )
            )
        self._cuepoints: tuple[CuePoint, ...] = tuple(points)

    @property
    def cuepoints(self) -> tuple[CuePoint, ...]:
        """Ordered tuple of :class:`CuePoint` records."""
        return self._cuepoints

    def __repr__(self) -> str:
        return f"<RIFF/WAVE chunk 'cue', {len(self._cuepoints)} cue points>"

    def __str__(self) -> str:
        lines = [self.__repr__()]
        for cp in self._cuepoints:
            lines.append(
                f"\t  id={cp.id}  position={cp.position}  "
                f"chunk='{cp.chunk_id}'  sample_offset={cp.sample_offset}"
            )
        return "\n".join(lines)


def _element_to_dict(el: ET.Element) -> dict[str, Any]:
    """Recursively convert an XML element to a nested dict."""
    result: dict[str, Any] = {}
    for child in el:
        tag = child.tag
        value = _element_to_dict(child) if len(child) else (child.text or "")
        if tag in result:
            # handle repeated tags — promote to list
            existing = result[tag]
            if isinstance(existing, list):
                existing.append(value)
            else:
                result[tag] = [existing, value]
        else:
            result[tag] = value
    return result


@WAVEMetaDataChunkRegistry.register("iXML")
class iXMLChunk(WAVEMetaDataChunk):
    """RIFF iXML subchunk

    https://www.w3.org/TR/2011/WD-iXML-20110321/

    """

    def __init__(self, chunkbytes: bytes) -> None:
        super().__init__(chunkbytes=chunkbytes)
        try:
            self._xmlstr = self.read_bytes().decode("utf-8").rstrip("\x00").strip()
            self._encoding = "utf-8"
        except UnicodeDecodeError:
            self._xmlstr = self.read_bytes().decode("latin1").rstrip("\x00").strip()
            self._encoding = "latin1"
        if not self._xmlstr:
            raise MalformedChunkError(self._id, None, "iXML chunk is empty")
        try:
            self._xmlroot = ET.fromstring(self._xmlstr)
        except ET.ParseError as e:
            raise MalformedChunkError(
                self._id, None, f"iXML chunk contains invalid XML: {e}"
            ) from e

    @property
    def xmlstr(self):
        """The complete iXML text, including xml version and encoding tags."""
        return self._xmlstr

    @property
    def xmlroot(self):
        return self._xmlroot

    def get(self, path: str, default=None) -> str | None:
        """XPath lookup, returning text content of the first match."""
        el = self._xmlroot.find(path)
        return el.text if el is not None else default

    def to_dict(self) -> dict:
        return _element_to_dict(self._xmlroot)

    def __repr__(self) -> str:
        return "<RIFF/WAVE chunk 'iXML'>"
