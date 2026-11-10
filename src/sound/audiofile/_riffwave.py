from __future__ import annotations

import contextlib
import struct
import warnings
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from ._bytesource import make_source
from ._wavemetadatachunks import FmtChunk, WAVEMetaDataChunk, WAVEMetaDataChunkRegistry

RIFF_HEADER_SIZE = 12
SUBCHUNK_HEADER_SIZE = 8
SUPPORTED_RIFF_FOURCCS = ("RIFF", "RF64", "BW64")
WAVE_FORMTYPE = "WAVE"


def check_riffwaveheader(header: bytes) -> tuple[str, int]:
    """
    Decode a RIFF/WAVE file header and extract relevant information.

    This function takes a bytes header of a RIFF/WAVE file and decodes the RIFF
    type, size, and form type. It validates the decoded information against
    supported types and formats. If decoding fails or the header is invalid,
    it raises a RIFFWAVEError.

    Parameters
    ----------
    header :
        A binary string representing the RIFF/WAVE file header.

    Returns
    -------
    A tuple containing:
        - rifftype (str): The RIFF type as an ASCII string (RIFF/BW64/RF64)
        - sizebytes (int): The size of the RIFF chunk in bytes.

    Raises
    ------
    RIFFWAVEError: If the header is invalid, it contains unsupported RIFF
        types or has unexpected form types.
    """
    try:
        rifftype, sizebytes, formtype = struct.unpack_from("<4sI4s", header)
        rifftype = rifftype.decode("ascii")
        formtype = formtype.decode("ascii")
    except Exception as e:
        raise RIFFWAVEError("Invalid RIFF/WAVE header") from e

    if rifftype not in SUPPORTED_RIFF_FOURCCS:
        raise RIFFWAVEError(
            "Unsupported RIFF type",
            "first 4 bytes should be one of"
            f" {SUPPORTED_RIFF_FOURCCS}; read  '{rifftype}'",
        )
    if formtype != WAVE_FORMTYPE:
        raise RIFFWAVEError(
            f"Unsupported RIFF form type: '{formtype}'; expected 'WAVE'"
        )
    return rifftype, sizebytes


def _decode_ds64(ds64body: bytes) -> dict[str, int]:
    """Decode the ds64 chunk and return a dictionary of actual chunk sizes.
    ds64body is the raw bytes of the ds64 chunk."""
    riffsize, datasize, samplecount, tablelength = struct.unpack(
        "<QQQI", ds64body[0 : 8 + 8 + 8 + 4]
    )
    ds64 = {"riffbodysize": riffsize, "data": datasize}
    if tablelength > 0:
        pos = 8 + 8 + 8 + 4
        for _ in range(tablelength):
            chunkid, chunksize = struct.unpack("<4sQ", ds64body[pos : pos + 12])
            ds64[chunkid.decode("ascii")] = chunksize
            pos += 12
    return ds64


class RIFFWAVEError(Exception):
    """Base class for RIFF errors."""

    def __init__(self, message, errors=None):
        super().__init__(message, errors)
        self.message = message


@dataclass(frozen=True)
class ChunkInfo:
    """
    Represents metadata for a single RIFF/WAVE chunk of data.

    This class is immutable and stores information on the position and size
    of the chunk.

    Attributes
    ----------
    id :
        A unique identifier for the data chunk.
    chunkoffset :
        The offset position of the chunk relative to the start of the dataset.
    chunksize :
        The size of the chunk in bytes.
    bodysize :
        The size of the actual data content within the chunk in bytes.
    """

    id: str
    chunkoffset: int
    bodyoffset: int
    chunksize: int
    bodysize: int


class RIFFWAVEMetaData:
    """
    A class for reading RIFF/WAVE metadata.

    It analyzes the structure of a RIFF WAVE file, and provides access to metadata
    chunks like 'fmt', 'bext' and 'INFO' that hold information on the audio codec
    and format, recording date, etc. This class can be used to collect information on
    the location and size of 'data' chunks, but it does not read audio data itself,
    which is implemented by SampleReader subclasses.

    Attributes
    ----------
    rifftype :
        The type of the RIFF container (e.g., "RIFF", "RF64", or "BW64").
    chunkindex :
        A dictionary with chunk IDs as keys and lists of ChunkInfo
        objects as values, representing all chunks in the RIFF file.
    chunkpositions :
        A tuple of tuples where each nested tuple contains the chunk ID,
        offset, and size, sorted by offset.
    """

    def __init__(
        self,
        bytesource: str | Path | bytes,
        chunkregistry: WAVEMetaDataChunkRegistry | None = None,
    ) -> None:
        """
        Initializes a RIFFWAVE file parser object to read RIFF WAVE files and retrieve
        metadata and chunk information.

        Parameters
        ----------
        bytesource :
            Source of the RIFF WAVE file. It can be a file path, a `Path` object,
            or raw bytes data of the file content.
        chunkregistry :
            A registry object for managing and accessing metadata chunks. If not provided,
            a default `WAVEMetaDataChunkRegistry` instance is used.

        Raises
        ------
        RIFFWAVEError
            If the RIFF WAVE header is invalid or if required chunks like 'ds64' or 'fmt'
            are missing or cannot be parsed.
        """
        self._bytesource = bytesource
        self._chunkregistry = (
            chunkregistry if chunkregistry else WAVEMetaDataChunkRegistry()
        )
        with make_source(bytesource) as riffsource:
            riffview = riffsource.view()
            header = bytes(riffview[:RIFF_HEADER_SIZE])
            self._rifftype, self._riffbodysize = check_riffwaveheader(header)
            self._ds64: dict[str, int] | None = None
            # check if we have a 64bit WAVE file, which is required to have "RF64"
            # or "BW64" as fourcc, not "RIFF" (EBU Tech 3306; ITU-R BS.2088).
            if self._rifftype in ("RF64", "BW64"):
                # if so, 'ds64' has to be first chunk after RIFF header
                try:
                    pos = RIFF_HEADER_SIZE
                    ds64header = bytes(riffview[pos : pos + SUBCHUNK_HEADER_SIZE])
                    chunkid, ds64size = struct.unpack("<4sI", ds64header)
                    if not chunkid == b"ds64":
                        raise RIFFWAVEError(
                            f"{self._rifftype} source missing ds64 chunk at position {RIFF_HEADER_SIZE}"
                        )
                    pos += SUBCHUNK_HEADER_SIZE
                    ds64body = bytes(riffview[pos : pos + ds64size])
                    self._ds64 = _decode_ds64(ds64body)
                except Exception as e:
                    raise RIFFWAVEError("Could not parse 'ds64' chunk") from e
            self._chunkindex = self._build_chunkindex(riffview)
            try:
                self._fmt = cast(FmtChunk, self.get_metadatachunk("fmt"))
            except Exception as e:
                raise RIFFWAVEError("Could not parse 'fmt' chunk") from e

    @property
    def rifftype(self) -> str:
        """The type of the RIFF container (e.g., "RIFF", "RF64", or "BW64")."""
        return self._rifftype

    @property
    def chunkindex(self) -> dict[str, list[ChunkInfo]]:
        """A dictionary with chunk IDs as keys and lists of ChunkInfo objects as values,
        representing all chunks in the RIFF file."""
        return self._chunkindex

    @property
    def chunkpositions(self) -> tuple[tuple[str, int, int], ...]:
        """A tuple of tuples where each nested tuple contains the chunk ID, offset,
        and size, sorted by offset."""
        return tuple(
            sorted(
                [
                    (ci.id, ci.chunkoffset, ci.chunksize)
                    for k, v in self._chunkindex.items()
                    for ci in v
                ],
                key=lambda ci: ci[1],
            )
        )

    @property
    def metadatachunks(self) -> set[str]:
        """Set of chunks ids, excluding 'data' chunk(s)"""
        return set(self._chunkindex.keys()) - {"data"}

    @property
    def fmt(self) -> FmtChunk:
        """Fmt chunk holds information on how audio frames are encoded in a 'data'
        chunk.
        """
        return self._fmt

    def __repr__(self) -> str:
        return f"<{self._rifftype}/WAVE: body size {self._riffbodysize:,} bytes>"

    def _resolve_size(self, chunkid: str, size: int) -> int:
        """
        Resolve the size of a chunk given the chunk id and its size.

        This is needed for 64-bit RIFF type BW64 and RF64, in which the size of a chunk
        as specified in its header should be ignored. Instead, sizes as specified in the
        ds64 chunk should be used.
        """
        # if chunk size is specified in ds64, the size in the RIFF subchunk
        # header is 0xFFFFFFFF
        if size != 0xFFFFFFFF:
            return size
        if not self._ds64:
            return size
        if chunkid in ("RF64", "BW64"):
            return self._ds64["riffbodysize"]
        if chunkid in self._ds64:
            return self._ds64[chunkid]
        return size

    def _build_chunkindex(self, riffview: memoryview) -> dict[str, list[ChunkInfo]]:
        """
        Build a dictionary of ChunkInfo objects from a memoryview of the RIFF body.

        The dictionary is structured with chunk IDs as keys and lists of ChunkInfo objects
        as values. A list is used for the values because a RIFF file can contain multiple
        chunks with the same ID. Typically, each list will contain only one ChunkInfo object.

        Parameters
        ----------
        riffview :
            A memoryview object representing the RIFF body. This is used to parse and
            construct the ChunkInfo objects.

        Returns
        -------
        A dictionary where each key is a chunk ID (str), and the value is a list
        containing one or more ChunkInfo objects corresponding to that chunk ID.
        """

        chunkindex = defaultdict(list)
        available = len(riffview)
        end = self._riffbodysize + 8
        if self._ds64:
            end = self._ds64["riffbodysize"] + 8
        # A recorder that lost power, or a file that was cut short, leaves a
        # RIFF size that is zero, a placeholder, or larger than the file. Walk
        # what is actually there.
        if end <= RIFF_HEADER_SIZE or end > available:
            end = available
        pos = RIFF_HEADER_SIZE
        while pos + SUBCHUNK_HEADER_SIZE <= end:
            b = riffview[pos : pos + SUBCHUNK_HEADER_SIZE]
            chunkid, bodysize = struct.unpack_from("<4sI", b)
            chunkid = chunkid.decode("ascii", errors="replace").strip()
            bodysize = self._resolve_size(chunkid, bodysize)
            if pos + SUBCHUNK_HEADER_SIZE + bodysize > available:
                # Truncated chunk: keep the part that exists.
                bodysize = available - pos - SUBCHUNK_HEADER_SIZE
                warnings.warn(
                    f"'{chunkid}' chunk extends past the end of the file; "
                    f"using the {bodysize:,} bytes that are present",
                    stacklevel=4,
                )
            chunksize = SUBCHUNK_HEADER_SIZE + bodysize
            # LIST fix
            if chunkid == "LIST" and bodysize >= 4:
                b = riffview[pos + 8 : pos + 8 + 4]
                listtype = struct.unpack_from("<4s", b)[0].decode("ascii").strip()
                chunkid = f"LIST-{listtype}"
            ci = ChunkInfo(
                id=chunkid,
                chunkoffset=pos,
                bodyoffset=pos + SUBCHUNK_HEADER_SIZE,
                chunksize=chunksize,
                bodysize=bodysize,
            )
            chunkindex[chunkid].append(ci)
            npad = bodysize % 2  # pad body to even boundary
            pos += SUBCHUNK_HEADER_SIZE + bodysize + npad
        return dict(chunkindex)

    def get_metadatachunk(self, chunkid: str, index: int = 0) -> WAVEMetaDataChunk:
        """
        Retrieves a metadata chunk from the RIFF source.

        This method allows for accessing specific metadata chunks identified by a
        chunk ID (`chunkid`) and an optional index (`index`) when there are
        multiple entries with the same chunk ID.

        Parameters
        ----------
        chunkid :
            The identifier of the metadata chunk to retrieve.
        index :
            The index of the chunk to retrieve when multiple chunks have the same
            chunk ID. Defaults to 0.

        Returns
        -------
        WAVEMetaDataChunk
            The metadata chunk corresponding to the provided chunk ID and index.

        Raises
        ------
        RIFFWAVEError
            If the provided `chunkid` is not present in the metadata chunks.
        """
        if chunkid not in self.metadatachunks:
            raise RIFFWAVEError(f"'{chunkid}' is not a metadata chunk in RIFF source")
        ci = self._chunkindex[chunkid][index]
        with make_source(self._bytesource) as riffsource:
            riffview = riffsource.view()
            chunkbytes = bytes(riffview[ci.chunkoffset : ci.chunkoffset + ci.chunksize])
        return self._chunkregistry.get(ci.id)(chunkbytes)

    def read_bytes(self, start: int, size: int) -> bytes:
        """
        Read bytes from the source.

        Parameters
        ----------
        start :
            Starting byte position.

        size :
            Number of bytes to read.

        Returns
        -------
        bytes
            Data read from the source.
        """
        with make_source(self._bytesource) as riffsource:
            b = riffsource.read(start, size)
        return b

    @contextlib.contextmanager
    def view_databody(self, datachunkindex: int = 0):
        dci = self.chunkindex["data"][datachunkindex]
        with make_source(self._bytesource) as riffsource:
            body = riffsource.view()[dci.bodyoffset : dci.bodyoffset + dci.bodysize]
            try:
                yield body
            finally:
                # The source cannot close while a view on it is still exported.
                body.release()
